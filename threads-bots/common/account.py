"""Акаунт бота: назва, папка з його файлами, мови й межі. Усе своє лежить у threads-bots/<ключ>/, код спільний."""
import json
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

COMMON = Path(__file__).resolve().parent
BASE = COMMON.parent
ROBOT = BASE.parent / "threads-robot"
KEYS = ("tima", "urban")


@dataclass
class Account:
    key: str
    folder: Path
    name: str                       # назва акаунта в threads-robot/config.json
    me: str                         # нік у Threads
    theme: str                      # tattoo або cars: які розділи бази шукати
    langs: list                     # мови відповідей
    fallback: str = "uk"            # цією мовою відповідаємо, якщо мову людини вимкнено
    about: str = ""                 # хто пише, для генерації через Claude
    auto_run: int = 10              # автовідповідей за один захід і за добу
    auto_day: int = 40
    follow_run: int = 5             # підписок за один захід і за добу
    follow_day: int = 20
    ai_day: int = 40                # звернень до Claude за добу
    model: str = "claude-haiku-5-5"
    minute: int = 0                 # зсув щогодинної перевірки, щоб боти не заважали один одному
    old: str = ""                   # папка попередньої версії
    own: list = field(default_factory=list)     # усі наші акаунти: їхні коментарі не чіпаємо

    def file(self, name):
        return self.folder / name

    def log(self, msg):
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
        if sys.stdout:
            print(line)
        with open(self.file("log.txt"), "a", encoding="utf-8") as f:
            f.write(line + "\n")


def load(key, base=BASE):
    if key not in KEYS:
        raise SystemExit(f"Невідомий акаунт «{key}». Є: {', '.join(KEYS)}")
    every = {k: json.loads((base / k / "account.json").read_text(encoding="utf-8")) for k in KEYS}
    known = set(Account.__dataclass_fields__)
    d = {k: v for k, v in every[key].items() if k in known}
    return Account(key=key, folder=base / key, own=[x["me"].lower() for x in every.values()], **d)


def bring_old(acc, names):
    """Перший запуск: копіює файли попередньої версії бота. Старі файли лишаються на місці."""
    done = []
    if acc.old:
        src = (acc.folder / acc.old).resolve()
        for n in names:
            if (src / n).exists() and not acc.file(n).exists():
                shutil.copy2(src / n, acc.file(n))
                done.append(n)
    return done
