"""Планування черги (без браузера): які слоти заповнити і якими тредами."""
import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta, time

BANK_FIELDS = ["id", "theme", "text", "variant_of", "times_used", "last_run", "status",
               "lang", "condition", "note", "media_type", "media_count"]
LOG_FIELDS = ["scheduled_for", "id", "run_number", "added_at", "result", "media"]
SKIP = {"off", "skip", "скип", "вимкнено"}


@dataclass
class Account:
    name: str
    bank: str
    log: str
    enabled: bool = True
    expected_username: str = ""
    step_minutes: int = 30
    active_from: str = "00:00"
    active_to: str = "23:59"
    posts_per_day: int = 48
    horizon_hours: int = 48
    repeat_after_runs: int = 7
    max_repeats: int = 1
    max_scheduled: int = 25
    giveaway_active: bool = True
    media_dir: str = ""
    media_share: float = 0.0
    media_folders: list = field(default_factory=list)      # підпапки ВІДІБРАНЕ, які створює робот
    media_general: list = field(default_factory=list)      # звідки брати фото "до настрою"
    media_theme_map: dict = field(default_factory=dict)    # тема треду -> папка
    media_reuse: list = field(default_factory=list)        # папки багаторазових файлів
    extra: dict = field(default_factory=dict)


def read_csv(p):
    try:
        with open(p, newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []


def write_csv(p, rows, fields):
    with open(p, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _i(v, d=0):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return d


def _hm(s):
    h, m = s.split(":")
    return time(int(h), int(m))


def in_window(acc, t):
    a, b = _hm(acc.active_from), _hm(acc.active_to)
    tt = t.time()
    return a <= tt <= b if a <= b else (tt >= a or tt <= b)


def ok_log(log):
    return [r for r in log if r.get("result", "scheduled") == "scheduled"]


def queue_end(log):
    ts = [datetime.fromisoformat(r["scheduled_for"]) for r in ok_log(log)]
    return max(ts) if ts else None


def pending(log, now):
    """Скільки постів ще чекають у черзі Threads (час публікації в майбутньому)."""
    return sum(1 for r in ok_log(log) if datetime.fromisoformat(r["scheduled_for"]) > now)


def plan_slots(acc, log, now, min_lead_minutes=20):
    """Вільні слоти від кінця черги до now + horizon."""
    step = timedelta(minutes=acc.step_minutes)
    earliest = now + timedelta(minutes=min_lead_minutes)
    midnight = earliest.replace(hour=0, minute=0, second=0, microsecond=0)
    n = -(-(earliest - midnight) // step)          # вирівнювання по сітці кроку від 00:00
    t = midnight + n * step
    last = queue_end(log)
    if last and last + step > t:
        t = last + step
    end = now + timedelta(hours=acc.horizon_hours)
    per_day = {}
    for r in ok_log(log):
        d = datetime.fromisoformat(r["scheduled_for"]).date()
        per_day[d] = per_day.get(d, 0) + 1
    slots = []
    room = max(0, acc.max_scheduled - pending(log, now))   # ліміт Threads: 25 відкладених
    while t <= end and len(slots) < room:
        if in_window(acc, t) and per_day.get(t.date(), 0) < acc.posts_per_day:
            slots.append(t)
            per_day[t.date()] = per_day.get(t.date(), 0) + 1
        t += step
    return slots


def pick(acc, bank, run_number, exclude=()):
    fam_last = {}
    for r in bank:
        if _i(r.get("times_used")) > 0:
            fam = (r.get("variant_of") or "").strip() or r["id"]
            fam_last[fam] = max(fam_last.get(fam, 0), _i(r.get("last_run")))

    def fam_ok(r):
        fam = (r.get("variant_of") or "").strip() or r["id"]
        return fam not in fam_last or run_number - fam_last[fam] >= acc.repeat_after_runs

    usable = [r for r in bank if (r.get("status") or "").strip().lower() not in SKIP
              and (r.get("text") or "").strip()
              and (acc.giveaway_active or (r.get("condition") or "").strip() != "розіграш")
              and r["id"] not in exclude]
    fresh = [r for r in usable if _i(r.get("times_used")) == 0 and fam_ok(r)]
    if fresh:
        return fresh[0], "унікальний"
    rep = [r for r in usable if 0 < _i(r.get("times_used")) <= acc.max_repeats and fam_ok(r)]
    rep.sort(key=lambda r: (0 if (r.get("variant_of") or "").strip() else 1,
                            _i(r.get("times_used")), _i(r.get("last_run"))))
    return (rep[0], "повтор") if rep else (None, "база вичерпана")


def mark_used(row, run_number):
    row["times_used"] = str(_i(row.get("times_used")) + 1)
    row["last_run"] = str(run_number)
    row["status"] = "scheduled"


def fresh_left(bank):
    return sum(1 for r in bank if _i(r.get("times_used")) == 0
               and (r.get("status") or "").strip().lower() not in SKIP)
