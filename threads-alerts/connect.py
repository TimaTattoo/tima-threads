"""Одноразове підключення: ключ бота -> telegram.json, перевірка тестовим повідомленням."""
import json
import re
import secrets
import sys
import time
import webbrowser

import telegram as tg


def find_chat(updates, code):
    """Чат людини, яка відкрила саме наше посилання (стороння людина коду не знає)."""
    for u in updates:
        m = u.get("message") or {}
        if m.get("text", "").strip() == f"/start {code}" and m["chat"]["type"] == "private":
            return m["chat"]["id"]
    return None


def main():
    print("Встав ключ, який дав @BotFather (права кнопка миші), і натисни Enter.")
    token = input("Ключ: ").strip()
    if not re.fullmatch(r"\d+:[\w-]{30,}", token):
        print("Це не схоже на ключ бота. Він виглядає так: 1234567890:AA...")
        return 1
    bot = tg.call(token, "getMe")["username"]
    code = secrets.token_hex(8)
    link = f"https://t.me/{bot}?start={code}"
    print(f"\nВідкриваю бота @{bot}. Натисни там START.\nЯкщо не відкрилося: {link}\n")
    webbrowser.open(link)
    offset, end = 0, time.time() + 300
    while time.time() < end:
        updates = tg.call(token, "getUpdates", offset=offset, timeout=20)
        chat = find_chat(updates, code)
        if chat:
            cfg = {"token": token, "chat_id": chat}
            tg.FILE.write_text(json.dumps(cfg), encoding="utf-8")
            tg.send_text(cfg, "Готово. Сюди приходитимуть цікаві коментарі з Threads.")
            print("Підключено, перевір повідомлення в Telegram.")
            return 0
        if updates:
            offset = updates[-1]["update_id"] + 1
    print("Не дочекався START. Запусти ще раз.")
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except tg.TelegramError as e:
        print("Помилка:", e)
        sys.exit(1)
