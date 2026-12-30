"""Надсилання в Telegram через офіційний Bot API. Ключ бота лежить лише у файлі telegram.json на цьому ноуті."""
import html
import json
import urllib.error
import urllib.request
from pathlib import Path

FILE = Path(__file__).resolve().parent / "telegram.json"


class TelegramError(RuntimeError):
    pass


def call(token, method, **params):
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}",
                                 data=json.dumps(params).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            why = json.load(e).get("description", "")
        except Exception:
            why = ""
        raise TelegramError(f"Telegram відповів {e.code}: {why}") from None
    except (OSError, ValueError) as e:
        why = str(getattr(e, "reason", None) or e).replace(token, "***")[:200]
        raise TelegramError(f"немає зв'язку з Telegram ({type(e).__name__}: {why})") from None
    if not body.get("ok"):
        raise TelegramError(body.get("description", "невідома помилка"))
    return body["result"]


def settings():
    if not FILE.exists():
        raise TelegramError("Telegram ще не підключено: запусти «1. Підключити Telegram.bat»")
    return json.loads(FILE.read_text(encoding="utf-8"))


def short(text, n):
    text = (text or "").strip()
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def message(row, category):
    """Готовий текст і кнопка для одного коментаря. Чужий текст екранується."""
    parts = [f"<b>{html.escape(category)}</b>", f"@{html.escape(row['user'])}:",
             f"<blockquote>{html.escape(short(row['comment'], 900))}</blockquote>"]
    if row.get("parent"):
        parts.append(f"<i>До: {html.escape(short(' '.join(row['parent'].split()), 220))}</i>")
    return "\n".join(parts), {"inline_keyboard": [[{"text": "Відкрити в Threads", "url": row["url"]}]]}


def send_row(cfg, row, category):
    text, markup = message(row, category)
    call(cfg["token"], "sendMessage", chat_id=cfg["chat_id"], text=text, parse_mode="HTML",
         reply_markup=markup, link_preview_options={"is_disabled": True})


def send_text(cfg, text):
    call(cfg["token"], "sendMessage", chat_id=cfg["chat_id"], text=text)


def post(cfg, text, buttons=None, **kw):
    """Надсилає повідомлення (HTML) і повертає його номер. buttons: ряди з кнопками."""
    if buttons is not None:
        kw["reply_markup"] = {"inline_keyboard": buttons}
    return call(cfg["token"], "sendMessage", chat_id=cfg["chat_id"], text=text, parse_mode="HTML",
                link_preview_options={"is_disabled": True}, **kw)["message_id"]


def edit(cfg, msg_id, text, buttons=None):
    try:
        call(cfg["token"], "editMessageText", chat_id=cfg["chat_id"], message_id=msg_id, text=text, parse_mode="HTML",
             link_preview_options={"is_disabled": True}, reply_markup={"inline_keyboard": buttons or []})
    except TelegramError as e:
        if "not modified" not in str(e):
            raise
