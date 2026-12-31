"""Одноразове підключення: ключ бота -> telegram.json у папці акаунта, перевірка тестовим повідомленням.
py connect.py tima | urban"""
import json
import re
import secrets
import sys
import time
import webbrowser

import account
import telegram as tg


def find_chat(updates, code):
    """Чат людини, яка відкрила саме наше посилання (стороння людина коду не знає)."""
    for u in updates:
        m = u.get("message") or {}
        if m.get("text", "").strip() == f"/start {code}" and m["chat"]["type"] == "private":
            return m["chat"]["id"]
    return None


def taken_by(token, acc, base=account.BASE):
    """Інший наш бот із тим самим ключем: два боти на одному ключі забирали б натискання один в одного."""
    for k in account.KEYS:
        f = base / k / "telegram.json"
        if k != acc.key and f.exists() and json.loads(f.read_text(encoding="utf-8")).get("token") == token:
            return k
    return None


def main(key):
    acc = account.load(key)
    if acc.file("telegram.json").exists() or account.bring_old(acc, ["telegram.json"]):
        if input(f"Telegram для «{acc.name}» уже підключено. Підключити інший бот? (так/ні): ").strip().lower() not in ("так", "yes", "y", "да"):
            return 0
    print(f"Бот для {acc.name}. Встав ключ, який дав @BotFather (права кнопка миші), і натисни Enter.")
    token = input("Ключ: ").strip()
    if not re.fullmatch(r"\d+:[\w-]{30,}", token):
        print("Це не схоже на ключ бота. Він виглядає так: 1234567890:AA...")
        return 1
    other = taken_by(token, acc)
    if other:
        print(f"Цей ключ уже використовує бот «{other}». Для {acc.name} створи в @BotFather окремого бота.")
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
            acc.file("telegram.json").write_text(json.dumps({"token": token, "chat_id": chat}), encoding="utf-8")
            tg.post({"token": token, "chat_id": chat}, f"Готово. Тут буде бот для {acc.name}.")
            print("Підключено, перевір повідомлення в Telegram.")
            return 0
        if updates:
            offset = updates[-1]["update_id"] + 1
    print("Не дочекався START. Запусти ще раз.")
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main(sys.argv[1]))
    except tg.TelegramError as e:
        print("Помилка:", e)
        sys.exit(1)
