"""Збірки тредів: номер, перевірка файлу та імпорт у bank.csv (без браузера).

Файл збірки: <ПРОЄКТ>_zbirka_<NNN>_<дати>.csv, напр. TIMA_zbirka_004_28.12-03.01.csv
"""
import csv
import io
import re
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from .planner import SKIP, parse_when

NAME_RX = re.compile(r"^(?P<prefix>[A-Za-z]+)_zbirka_(?P<num>\d{3,})_", re.I)
ALIASES = {
    "id": ["id"], "text": ["текст", "text"], "theme": ["категорія", "theme", "rubric"],
    "lang": ["мова", "lang"], "date": ["дата", "date"], "time": ["час", "time"],
    "topic": ["тема_в_Threads", "topic"], "photo": ["яке_фото", "photo"], "status": ["статус", "status"],
}
LANGS = {"ua": "українська", "uk": "українська", "ru": "російська", "pl": "польська"}
READY = {"", "готово", "ready", "new"}
LIMIT = 500
NEAR = 0.88


class BatchError(RuntimeError):
    pass


def norm(t):
    return re.sub(r"[\W_]+", " ", (t or "").lower()).strip()


def similar(a, b):
    if a == b:
        return True
    s = SequenceMatcher(None, a, b, autojunk=False)
    return s.real_quick_ratio() >= NEAR and s.quick_ratio() >= NEAR and s.ratio() >= NEAR


def prefix_of(acc):
    return (acc.batch_prefix or "".join(c for c in acc.name if c.isalnum())).upper()


def read_batch(path):
    """(рядки з ключами id/text/theme/..., бракує колонок)."""
    try:
        raw = Path(path).read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise BatchError("файл не в кодуванні UTF-8")
    rd = csv.DictReader(io.StringIO(raw, newline=""))
    low = {(c or "").strip().lower(): c for c in rd.fieldnames or []}
    cols = {k: next((low[a.lower()] for a in names if a.lower() in low), None) for k, names in ALIASES.items()}
    rows = [{k: (r.get(c) or "").strip() if c else "" for k, c in cols.items()} for r in rd]
    return rows, [k for k in ("id", "text") if not cols[k]]


def when_of(row):
    """Дата+час рядка; None — рядок без дати; ValueError — дата крива або неповна."""
    if not row["date"] and not row["time"]:
        return None
    return parse_when(f"{row['date']}T{row['time']}")


def check(rows, missing, bank, taken=(), now=None, lead=20):
    """(помилки, попередження). З помилками імпорт неможливий."""
    err, warn = [], []
    if missing:
        return [f"немає колонок: {', '.join(missing)}"], warn
    if not rows:
        return ["файл порожній"], warn
    seen, slots, in_bank = set(), {}, {r["id"] for r in bank}
    texts = [(r["id"], norm(r.get("text"))) for r in bank]
    for n, r in enumerate(rows, 2):
        i = r["id"] or f"рядок {n}"
        if not r["id"]:
            err.append(f"{i}: немає id")
        elif r["id"] in seen:
            err.append(f"{i}: id повторюється у файлі")
        elif r["id"] in in_bank:
            err.append(f"{i}: id уже є в базі")
        seen.add(r["id"])
        if not r["text"]:
            err.append(f"{i}: порожній текст")
        elif len(r["text"]) > LIMIT:
            err.append(f"{i}: {len(r['text'])} символів (ліміт {LIMIT})")
        if "\ufffd" in r["text"] or re.search(r"\?{4,}|Ð|Ñ[\x80-\xbf]|Р°|С‚", r["text"]):
            err.append(f"{i}: зіпсоване кодування тексту")
        if r["status"].lower() not in READY | SKIP:
            err.append(f"{i}: невідомий статус «{r['status']}»")
        try:
            w = when_of(r)
        except ValueError:
            err.append(f"{i}: незрозумілі дата/час «{r['date']} {r['time']}»")
            w = None
        if w:
            if w in slots:
                err.append(f"{i}: той самий час, що й {slots[w]} ({w:%d.%m %H:%M})")
            elif w in taken:
                err.append(f"{i}: час {w:%d.%m %H:%M} уже зайнятий у черзі")
            slots[w] = i
            if now and w < now + timedelta(minutes=lead):
                warn.append(f"{i}: час {w:%d.%m %H:%M} уже минув або надто близько — буде пропущено")
        t = norm(r["text"])
        if t:
            for oid, ot in texts:
                if ot and similar(t, ot):
                    (err if t == ot else warn).append(f"{i}: {'однаковий' if t == ot else 'майже однаковий'} текст з {oid}")
            texts.append((i, t))
    return err, warn


def used_numbers(acc, bank):
    """Номери, які вже зайняті: у базі та в назвах файлів цього проєкту."""
    nums = {int(r["batch"]) for r in bank if (r.get("batch") or "").strip().isdigit()}
    d, files = Path(acc.bank).parent, set()
    for p in d.glob("*.csv") if d.is_dir() else []:
        m = NAME_RX.match(p.name)
        if m and m["prefix"].upper() == prefix_of(acc):
            files.add(int(m["num"]))
    return nums, files


def batch_number(acc, bank, path):
    """Номер із назви файлу, а якщо його немає — наступний вільний."""
    in_bank, in_files = used_numbers(acc, bank)
    m = NAME_RX.match(Path(path).name)
    if m:
        if m["prefix"].upper() != prefix_of(acc):
            raise BatchError(f"файл {Path(path).name} не з проєкту {acc.name} (очікував {prefix_of(acc)}_zbirka_…)")
        if int(m["num"]) in in_bank:
            raise BatchError(f"збірку {m['num']} уже додано в базу")
        return f"{int(m['num']):03d}"
    return f"{max(in_bank | in_files, default=0) + 1:03d}"


def to_bank(rows, number, source):
    out = []
    for r in rows:
        w = when_of(r)
        note = f"збірка {number}, файл {source}"
        if r["photo"]:
            note += f"; бажане фото: {r['photo']}"
        out.append({"id": r["id"], "theme": r["theme"], "text": r["text"], "variant_of": "", "times_used": "0",
                    "last_run": "", "status": "off" if r["status"].lower() in SKIP else "ready",
                    "lang": LANGS.get(r["lang"].lower(), r["lang"]), "condition": "", "note": note,
                    "media_type": "", "media_count": "",
                    "publish_at": w.isoformat(timespec="minutes") if w else "", "topic": r["topic"], "batch": number})
    return out
