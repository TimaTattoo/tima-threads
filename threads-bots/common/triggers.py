"""Слова-тригери з файлу «ТРИГЕРИ.txt» у папці акаунта.

тату            ловить слово, що так починається: тату, татуювання, татух
=ціна           лише це слово, без закінчень
збираю гроші    фраза
!хочу спати     цю фразу не рахувати
# пояснення
"""
import re
from pathlib import Path

NAME = "ТРИГЕРИ.txt"


def norm(t):
    t = (t or "").lower()
    for a in "ʼ’`‘´":
        t = t.replace(a, "'")
    return re.sub(r"\s+", " ", t).strip()


def parse(text):
    yes, no = [], []
    for raw in text.lstrip("\ufeff").splitlines():
        line = norm(raw)
        if not line or line.startswith("#"):
            continue
        bad, line = line.startswith("!"), line.lstrip("!").strip()
        exact, line = line.startswith("="), line.lstrip("=").strip()
        if line:
            rx = re.compile(r"(?<![\w'])" + re.escape(line).replace(r"\ ", r"\s+") + (r"(?![\w'])" if exact else ""))
            (no if bad else yes).append((line, rx))
    return yes, no


class Triggers:
    """Сам підхоплює зміни у файлі."""

    def __init__(self, path):
        self.path, self.mtime, self.yes, self.no, self.error = Path(path), None, [], [], ""
        self.refresh()

    def refresh(self):
        try:
            m = self.path.stat().st_mtime
            if m != self.mtime:
                self.mtime = m
                self.yes, self.no = parse(self.path.read_text(encoding="utf-8"))
                self.error = "" if self.yes else "у файлі тригерів немає жодного слова"
        except (OSError, UnicodeDecodeError) as e:
            self.error = str(e)

    def find(self, comment):
        """-> список різних тригерів, які є в коментарі (одне слово в тексті рахується раз)"""
        t = norm(comment)
        for _, rx in self.no:
            t = rx.sub(lambda m: "·" * len(m[0]), t)
        spans, out = [], []
        for name, rx in sorted(self.yes, key=lambda x: -len(x[0])):
            for m in rx.finditer(t):
                if not any(a < m.end() and m.start() < b for a, b in spans):
                    spans.append(m.span())
                    if name not in out:
                        out.append(name)
        return out
