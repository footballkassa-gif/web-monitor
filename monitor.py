import os
import json
import requests
import hashlib
from datetime import datetime

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]

SEEN_FILE = "seen_lots.json"

def load_seen():
    try:
        with open(SEEN_FILE, "r") as f:
            return set(json.load(f))
    except:
        return set()

def save_seen(seen):
    with open(SEEN_FILE, "w") as f:
        json.dump(list(seen), f)

def lot_id(lot):
    key = f"{lot.get('platform','')}-{lot.get('url','')}-{lot.get('title','')}"
    return hashlib.md5(key.encode()).hexdigest()


def search_lots_via_claude():
    """Используем Claude с веб-поиском для поиска свежих лотов"""
    prompt = """Найди 10 свежих предложений о продаже сайтов или приложений.
Ищи на: telderi.ru, flippa.com, empire-flippers.com, brokers.ru

Ответь ТОЛЬКО в формате JSON (без markdown):
{
  "lots": [
    {
      "platform": "название площадки",
      "title": "название сайта/приложения",
      "price": "цена",
      "monthly_revenue": "доход в месяц",
      "type": "тип (сайт/приложение/магазин)",
      "url": "ссылка на лот"
    }
  ]
}"""

    try:
        response = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": ANTHROPIC_API_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json"
            },
            json={
                "model": "claude-sonnet-4-20250514",
                "max_tokens": 2000,
                "tools": [{"type": "web_search_20250305", "name": "web_search"}],
                "messages": [{"role": "user", "content": prompt}]
            },
            timeout=60
        )
        data = response.json()
        # Собираем текст из всех блоков
        text = ""
        for block in data.get("content", []):
            if block.get("type") == "text":
                text += block.get("text", "")

        # Парсим JSON
        import re
        json_match = re.search(r'\{.*\}', text, re.DOTALL)
        if json_match:
            result = json.loads(json_match.group())
            return result.get("lots", [])
        return []
    except Exception as e:
        print(f"Ошибка поиска: {e}")
        return []


def evaluate_lot(lot):
    prompt = f"""Ты эксперт по покупке сайтов и приложений.
Оцени этот лот:
{json.dumps(lot, ensure_ascii=False, indent=2)}

Ответь ТОЛЬКО в формате JSON (без markdown):
{{
  "score": <число от 1 до 10>,
  "verdict": "хорошая сделка" | "средний вариант" | "не интересно",
  "why": "<2-3 предложения почему>",
  "risks": "<главные риски>",
  "payback_months": <окупаемость в месяцах или null>
}}"""
    try:
        response = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": ANTHROPIC_API_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json"
            },
            json={
                "model": "claude-sonnet-4-20250514",
                "max_tokens": 400,
                "messages": [{"role": "user", "content": prompt}]
            },
            timeout=30
        )
        text = response.json()["content"][0]["text"]
        import re
        json_match = re.search(r'\{.*\}', text, re.DOTALL)
        if json_match:
            result = json.loads(json_match.group())
            return result.get("score", 0) >= 7, result
        return False, {}
    except Exception as e:
        print(f"Claude ошибка: {e}")
        return False, {}


def send_alert(lot, analysis):
    score = analysis.get("score", "?")
    verdict = analysis.get("verdict", "—")
    why = analysis.get("why", "—")
    risks = analysis.get("risks", "—")
    payback = analysis.get("payback_months")
    payback_str = f"{payback} мес." if payback else "неизвестно"
    stars = "⭐" * min(int(score), 10) if isinstance(score, int) else "⭐"

    text = f"""🔥 *Горячий лот!* {stars}

📌 *{lot.get('title', '—')}*
🏪 Площадка: {lot.get('platform', '—')}
💰 Цена: {lot.get('price', '—')}
📈 Доход/мес: {lot.get('monthly_revenue', '—')}
📦 Тип: {lot.get('type', '—')}

✅ *Почему интересно:*
{why}

⚠️ *Риски:* {risks}
⏱ *Окупаемость:* {payback_str}
🏆 *Оценка:* {score}/10 — {verdict}

🔗 {lot.get('url', '—')}"""

    requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
        json={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "Markdown"},
        timeout=15
    )


def send_message(text):
    requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
        json={"chat_id": TELEGRAM_CHAT_ID, "text": text},
        timeout=15
    )


def main():
    print(f"[{datetime.now().strftime('%H:%M')}] Запуск мониторинга...")
    seen = load_seen()

    print("Ищу свежие лоты через веб-поиск...")
    lots = search_lots_via_claude()
    print(f"Найдено лотов: {len(lots)}")

    new_lots = [l for l in lots if lot_id(l) not in seen]
    print(f"Новых лотов: {len(new_lots)}")

    good_count = 0
    for lot in new_lots:
        seen.add(lot_id(lot))
        is_good, analysis = evaluate_lot(lot)
        if is_good:
            print(f"🔥 {lot.get('title', '—')} | score={analysis.get('score')}")
            send_alert(lot, analysis)
            good_count += 1
        else:
            print(f"   Пропускаю: {lot.get('title', '—')} | score={analysis.get('score', '?')}")

    if good_count == 0:
        print("Хороших лотов не найдено в этом обходе")

    save_seen(seen)
    print(f"✅ Готово! Отправлено: {good_count}")


if __name__ == "__main__":
    main()
