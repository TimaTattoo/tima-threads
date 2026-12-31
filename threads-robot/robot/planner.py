"""Планування черги (без браузера): які слоти заповнити і якими тредами."""
import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta, time

BANK_FIELDS = ["id", "theme", "text", "variant_of", "times_used", "last_run", "status",
               "lang", "condition", "note", "media_type", "media_count",
               "publish_at", "topic", "batch", "addition"]
LOG_FIELDS = ["scheduled_for", "id", "run_number", "added_at", "result", "media", "topic", "location"]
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
    topics: dict = field(default_factory=dict)             # тема/спільнота -> вага (частіше = більша вага)
    topic_by_theme: dict = field(default_factory=dict)     # тема треду -> конкретна спільнота
    topic_share: float = 1.0                               # частка постів з темою
    location: str = ""                                     # місце, напр. Warszawa
    location_share: float = 0.0                            # частка постів з місцем
    night_from: str = ""                                   # нічний режим: рідші пости, щоб черга
    night_to: str = ""                                     # з 25 постів дотягнула до ранку
    night_step_minutes: int = 0                            # 0 = вимкнено
    hold_undated: bool = False                             # пауза для тредів без точного часу
    skip_langs: list = field(default_factory=list)         # мови тредів, які не ставити в чергу, напр. ["російська"]
    batch_prefix: str = ""                                 # назва проєкту у файлах збірок: TIMA_zbirka_004_…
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


def in_night(acc, t):
    if not (acc.night_step_minutes and acc.night_from and acc.night_to):
        return False
    a, b = _hm(acc.night_from), _hm(acc.night_to)
    tt = t.time()
    return a <= tt < b if a <= b else (tt >= a or tt < b)


def step_at(acc, t):
    return timedelta(minutes=acc.night_step_minutes if in_night(acc, t) else acc.step_minutes)


def ok_log(log):
    return [r for r in log if r.get("result", "scheduled") == "scheduled"]


def queue_end(log):
    ts = [datetime.fromisoformat(r["scheduled_for"]) for r in ok_log(log)]
    return max(ts) if ts else None


def pending(log, now):
    """Скільки постів ще чекають у черзі Threads (час публікації в майбутньому)."""
    return sum(1 for r in ok_log(log) if datetime.fromisoformat(r["scheduled_for"]) > now)


def parse_when(s):
    """Точний час треду (publish_at), місцевий час з config.json. ValueError, якщо незрозумілий."""
    s = (s or "").strip()
    if len(s) < 16:
        raise ValueError(f"немає дати або часу: {s!r}")
    t = datetime.fromisoformat(s)
    if t.tzinfo:
        raise ValueError(f"час має бути без часового поясу: {s!r}")
    return t.replace(second=0, microsecond=0)


def lang_off(acc, row):
    """Мову треду вимкнено для цього акаунта (skip_langs у config.json)."""
    return (row.get("lang") or "").strip().lower() in {x.strip().lower() for x in acc.skip_langs}


def is_dated(row):
    return bool((row.get("publish_at") or "").strip())


def final_text(row):
    """Текст для публікації: оригінал + дописка (addition) останнім абзацом."""
    add = (row.get("addition") or "").strip()
    return row["text"] + ("\n\n" + add if add else "")


def dated_plan(acc, bank, log, now, min_lead_minutes=20):
    """Треди з точним часом: {"ready": [(час, рядок)], "missed": [...], "clash": [...], "bad": [рядок]}.
    Тред, який уже є в журналі, не береться ніколи. Пропущений час не публікується «зараз»."""
    ids = {r["id"] for r in ok_log(log)}
    busy = {datetime.fromisoformat(r["scheduled_for"]) for r in ok_log(log)}
    out = {"ready": [], "missed": [], "clash": [], "bad": []}
    for r in bank:
        if not is_dated(r) or r["id"] in ids or _i(r.get("times_used")) > 0 or not (r.get("text") or "").strip():
            continue
        if (r.get("status") or "").strip().lower() in SKIP or lang_off(acc, r):
            continue
        if not acc.giveaway_active and (r.get("condition") or "").strip() == "розіграш":
            continue
        try:
            t = parse_when(r["publish_at"])
        except ValueError:
            out["bad"].append(r)
            continue
        if t < now + timedelta(minutes=min_lead_minutes):
            out["missed"].append((t, r))
        elif t in busy:
            out["clash"].append((t, r))
        else:
            busy.add(t)
            out["ready"].append((t, r))
    for k in ("ready", "missed", "clash"):
        out[k].sort(key=lambda x: x[0])
    return out


def plan_slots(acc, log, now, min_lead_minutes=20, dated_ids=(), reserved=()):
    """Вільні слоти від кінця черги до now + horizon.
    Пости з точним часом (dated_ids, reserved) кінець черги не зсувають: слоти просто їх обходять."""
    step = timedelta(minutes=acc.step_minutes)
    earliest = now + timedelta(minutes=min_lead_minutes)
    midnight = earliest.replace(hour=0, minute=0, second=0, microsecond=0)
    n = -(-(earliest - midnight) // step)          # вирівнювання по сітці кроку від 00:00
    t = midnight + n * step
    last = queue_end([r for r in log if r.get("id") not in dated_ids])
    fixed = set(reserved) | {datetime.fromisoformat(r["scheduled_for"]) for r in ok_log(log)
                             if r.get("id") in dated_ids}
    if last and last + step_at(acc, last) > t:
        t = last + step_at(acc, last)
    end = now + timedelta(hours=acc.horizon_hours)
    per_day = {}
    for r in ok_log(log):
        d = datetime.fromisoformat(r["scheduled_for"]).date()
        per_day[d] = per_day.get(d, 0) + 1
    for x in reserved:
        per_day[x.date()] = per_day.get(x.date(), 0) + 1
    slots = []
    room = max(0, acc.max_scheduled - pending(log, now) - len(reserved))   # ліміт Threads: 25 відкладених
    while t <= end and len(slots) < room:
        if any(abs(t - x) < step for x in fixed):
            t += step                                  # поруч пост із точним часом
            continue
        if in_window(acc, t) and per_day.get(t.date(), 0) < acc.posts_per_day:
            slots.append(t)
            per_day[t.date()] = per_day.get(t.date(), 0) + 1
        t += step_at(acc, t)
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

    usable = [r for r in bank if (r.get("status") or "").strip().lower() not in SKIP and not lang_off(acc, r)
              and (r.get("text") or "").strip() and not is_dated(r)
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


def fresh_left(bank, acc=None):
    return sum(1 for r in bank if _i(r.get("times_used")) == 0 and not (acc and lang_off(acc, r))
               and (r.get("status") or "").strip().lower() not in SKIP)


def choose_topic(acc, row, rng=None):
    import random
    rng = rng or random
    if (row.get("topic") or "").strip():
        return row["topic"].strip()
    if not acc.topics and not acc.topic_by_theme:
        return ""
    if rng.random() >= acc.topic_share:
        return ""
    theme = (row.get("theme") or "").lower()
    for key, t in acc.topic_by_theme.items():
        if key.lower() in theme:
            return t
    if not acc.topics:
        return ""
    names, weights = zip(*acc.topics.items())
    return rng.choices(names, weights=weights, k=1)[0]


def choose_location(acc, rng=None):
    import random
    rng = rng or random
    return acc.location if acc.location and rng.random() < acc.location_share else ""
