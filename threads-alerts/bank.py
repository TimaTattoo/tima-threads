"""Читає «БАЗА ВІДПОВІДЕЙ.txt» і вибирає варіант, який давно не використовувався. Токенів і інтернету не потребує."""
import random
import re
from pathlib import Path

FILE = Path(__file__).resolve().parent / "БАЗА ВІДПОВІДЕЙ.txt"
LANGS = {"УКР": "uk", "ПОЛ": "pl", "РОС": "ru"}
MAX_LEN = 500


class BankError(RuntimeError):
    pass


def parse(text):
    """-> {розділ: {"auto": bool, "uk": [...], "pl": [...], "ru": [...]}}"""
    out, sec, lang = {}, None, None
    for n, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        line = raw.strip()
        m = re.fullmatch(r"##\s*(.+?)\s*\[(авто|чернетка)\]", line)
        if m:
            name = m[1].lower()
            if name in out:
                raise BankError(f"рядок {n}: розділ «{name}» є двічі")
            sec, lang = out.setdefault(name, {"auto": m[2] == "авто", "uk": [], "pl": [], "ru": []}), None
        elif line.startswith("##"):
            raise BankError(f"рядок {n}: у назві розділу має бути [авто] або [чернетка]")
        elif line.startswith("==="):
            sec = lang = None
        elif line.rstrip(":") in LANGS:
            lang = LANGS[line.rstrip(":")]
        elif line.startswith("- ") and sec is not None:
            if lang is None:
                raise BankError(f"рядок {n}: над відповіддю немає УКР, ПОЛ або РОС")
            reply = line[2:].strip()
            if len(reply) > MAX_LEN:
                raise BankError(f"рядок {n}: відповідь довша за {MAX_LEN} символів")
            if reply:
                sec[lang].append(reply)
    if not out:
        raise BankError("у базі немає жодного розділу")
    return out


class Bank:
    """Сам підхоплює зміни у файлі. Якщо у файлі помилка, лишається попередня справна версія."""

    def __init__(self, path=FILE):
        self.path, self.mtime, self.data, self.error = Path(path), None, {}, ""
        self.refresh()

    def refresh(self):
        try:
            m = self.path.stat().st_mtime
            if m == self.mtime:
                return
            self.mtime = m
            self.data, self.error = parse(self.path.read_text(encoding="utf-8")), ""
        except (OSError, UnicodeDecodeError, BankError) as e:
            self.error = str(e)

    def variants(self, section, lang):
        return list(self.data.get(section, {}).get(lang, []))

    def is_auto(self, section):
        return bool(self.data.get(section, {}).get("auto"))

    def pick(self, section, lang, used, avoid=(), fresh_after=None):
        """Найдавніше використаний варіант. used: {текст: час}. avoid: ці тексти не давати.
        fresh_after: якщо варіант уживали пізніше за цей час, його теж не давати."""
        pool = [t for t in self.variants(section, lang) if t not in avoid
                and not (fresh_after and used.get(t, "") > fresh_after)]
        if not pool:
            return None
        oldest = min(used.get(t, "") for t in pool)
        return random.choice([t for t in pool if used.get(t, "") == oldest])
