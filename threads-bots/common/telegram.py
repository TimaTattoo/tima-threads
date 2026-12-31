"""Надсилання в Telegram через офіційний Bot API. Ключ бота лежить лише у telegram.json у папці акаунта."""
import json
import time
import urllib.error
import urllib.request

PAUSES = (1.5, 4)              # звʼязок часто рветься: пробуємо ще двічі


class TelegramError(RuntimeError):
    pass


class NoNetwork(TelegramError):
    pass


def _once(token, method, params):
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", data=json.dumps(params).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            info = json.load(e)
        except Exception:
            info = {}
        err = TelegramError(f"Telegram відповів {e.code}: {info.get('description', '')}")
        err.wait = (info.get("parameters") or {}).get("retry_after", 0)
        raise err from None
    except (OSError, ValueError) as e:
        why = str(getattr(e, "reason", None) or e).replace(token, "***")[:120]
        raise NoNetwork(f"немає зв'язку з Telegram ({type(e).__name__}: {why})") from None
    if not body.get("ok"):
        raise TelegramError(body.get("description", "невідома помилка"))
    return body["result"]


def call(token, method, **params):
    tries = () if method == "getUpdates" else PAUSES
    for pause in (*tries, None):
        try:
            return _once(token, method, params)
        except NoNetwork:
            if pause is None:
                raise
            time.sleep(pause)
        except TelegramError as e:
            wait = getattr(e, "wait", 0)
            if pause is None or not 0 < wait <= 60:
                raise
            time.sleep(wait)


def settings(acc):
    f = acc.file("telegram.json")
    if not f.exists():
        raise TelegramError(f"Telegram для «{acc.name}» ще не підключено: запусти «1. Підключити Telegram.bat» у папці {acc.key}")
    return json.loads(f.read_text(encoding="utf-8"))


def short(text, n):
    text = (text or "").strip()
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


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
