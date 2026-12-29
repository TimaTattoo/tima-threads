"""Читає нові відповіді в Threads і шле в Telegram ті, що варті уваги. У Threads нічого не публікує й не лайкає.

py alerts.py          перевірити й надіслати
py alerts.py --dry    лише показати, нічого не надсилати й не запам'ятовувати
"""
import json
import re
import sys
import time
from datetime import datetime, time as clock, timedelta, timezone
from pathlib import Path

import telegram as tg
from rules import classify

HERE = Path(__file__).resolve().parent
ROBOT = HERE.parent / "threads-robot"
STATE = HERE / "state.json"
LOG = HERE / "log.txt"

ME = "_tima.tattoo_"
DAY = (clock(9, 0), clock(23, 0))          # поза цими годинами не працює
QUIET = [(clock(10, 50), clock(11, 15)),   # тут Maxym сам запускає чергу, браузер не займаємо
         (clock(18, 20), clock(18, 45)),
         (clock(20, 50), clock(21, 15)),
         (clock(22, 50), clock(23, 15))]
FIRST_HOURS, MAX_DAYS, KEEP_DAYS = 24, 7, 14

ROWS = r"""() => [...document.querySelectorAll('[data-pressable-container]')].filter(r => r.offsetParent).map(r => {
  const t = r.querySelector('time[datetime]');
  const a = [...r.querySelectorAll('a[href*="/post/"]')].find(x => /^\/@[^/]+\/post\/[^/]+$/.test(x.getAttribute('href')));
  if (!t || !a) return null;
  const m = a.getAttribute('href').match(/^\/@([^/]+)\/post\/([^/?#]+)/);
  return {user: m[1], code: m[2], url: `https://www.threads.com/@${m[1]}/post/${m[2]}`,
          time: t.getAttribute('datetime'), comment: a.innerText, row: r.innerText,
          svgs: [...r.querySelectorAll('svg[title],svg[aria-label]')].map(s => s.getAttribute('title') || s.getAttribute('aria-label'))};
}).filter(Boolean)"""

SIGNED_IN = r"""() => {
  for (const a of document.querySelectorAll('a[href^="/@"]')) {
    const m = a.getAttribute('href').match(/^\/@([^/?#]+)\/?$/);
    const label = a.querySelector('svg[aria-label]')?.getAttribute('aria-label') || '';
    if (m && [a.innerText.trim(), label, a.getAttribute('aria-label') || '']
          .some(t => /^(Профиль|Профіль|Profile)$/i.test(t))) return m[1];
  }
  return null;
}"""


class NeedsHuman(RuntimeError):
    """Threads просить увійти чи пройти перевірку: зупиняємося, нічого не обходимо."""


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    if sys.stdout:
        print(line)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def when(row):
    return datetime.fromisoformat(row["time"].replace("Z", "+00:00"))


def allowed_now(t):
    return DAY[0] <= t < DAY[1] and not any(a <= t < b for a, b in QUIET)


def load_state():
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"seen": {}, "last_ok": None, "warned": ""}


def save_state(st):
    limit = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    st["seen"] = {k: v for k, v in st["seen"].items() if v >= limit}
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st), encoding="utf-8")
    tmp.replace(STATE)


def since_when(st, now):
    if not st["last_ok"]:
        return now - timedelta(hours=FIRST_HOURS)
    return max(datetime.fromisoformat(st["last_ok"]) - timedelta(hours=3), now - timedelta(days=MAX_DAYS))


def parent_of(row):
    """Текст поста, під яким відповіли: у рядку він стоїть перед самим коментарем."""
    lines = row["row"].split("\n")[3:]
    while lines and re.fullmatch(r"[\d\s.,KМтысmln]*", lines[-1]):
        lines.pop()
    body, cm = "\n".join(lines), row["comment"].strip()
    return body[:body.rfind(cm)].strip() if cm and cm in body else ""


def pick(rows, st, since):
    """-> (що надсилати, що пропущено й чому); старіші йдуть першими."""
    good, skipped = [], []
    for r in sorted(rows, key=when):
        if r["code"] in st["seen"] or r["user"].lower() == ME or when(r) < since:
            continue
        cat, why = (None, "вже відповіли") if "Вы уже ответили" in r["svgs"] else classify(r["comment"])
        (good if cat else skipped).append((dict(r, parent=parent_of(r)), cat, why))
    return good, skipped


def check_page(page):
    if any(w in page.url.lower() for w in ("/login", "challenge", "checkpoint", "captcha", "suspended")):
        raise NeedsHuman("Threads просить увійти або пройти перевірку")


def read_rows(page, since, seconds=60):
    for n in range(2):
        try:
            page.goto("https://www.threads.com/activity/replies", wait_until="commit", timeout=20000)
            page.locator('a[href*="/post/"]').first.wait_for(state="attached", timeout=20000)
            break
        except Exception:
            check_page(page)
            if n:
                raise
    page.wait_for_timeout(1500)
    check_page(page)
    who = page.evaluate(SIGNED_IN)
    if (who or "").lower() != ME:
        raise NeedsHuman(f"у браузері софту інший акаунт або вхід злетів (бачу: {who})")
    found, idle, start = {}, 0, time.time()
    while time.time() - start < seconds and idle < 10:
        before = len(found)
        for r in page.evaluate(ROWS):
            found.setdefault(r["code"], r)
        if any(when(r) < since for r in found.values()):
            break
        idle = idle + 1 if len(found) == before else 0
        page.mouse.move(370, 600)
        page.mouse.wheel(0, 2500)
        page.wait_for_timeout(900)
    return list(found.values())


def collect(since):
    """Відкриває профіль софту під його ж замком. None = софт зараз працює."""
    sys.path.insert(0, str(ROBOT))
    from robot.main import LOGS, acquire_lock, launch, load, profile_busy
    from playwright.sync_api import sync_playwright
    cfg, accs = load()
    acc = next(a for a in accs if a.expected_username == ME)
    lock = acquire_lock(LOGS / ".lock")
    if lock is None:
        return None
    try:
        if profile_busy(acc):
            return None
        with sync_playwright() as pw:
            ctx = launch(pw, cfg, acc, True)
            try:
                return read_rows(ctx.pages[0] if ctx.pages else ctx.new_page(), since)
            finally:
                ctx.close()
    finally:
        lock.close()


def warn_once(cfg, st, text):
    today = f"{datetime.now():%Y-%m-%d}"
    if st["warned"] != today:
        tg.send_text(cfg, f"⚠ {text}. Поки не виправиш, сповіщень не буде.")
        st["warned"] = today
        save_state(st)


def main(dry=False, collect=collect, pause=1.1):
    if not dry and not allowed_now(datetime.now().time()):
        log("не час: ніч або вікно для твоєї кнопки, пропускаю")
        return 0
    cfg = None if dry else tg.settings()
    st, now = load_state(), datetime.now(timezone.utc)
    since = since_when(st, now)
    try:
        rows = collect(since)
    except NeedsHuman as e:
        log(f"СТОП: {e}")
        if cfg:
            warn_once(cfg, st, str(e))
        return 1
    if rows is None:
        log("софт зараз працює, спробую наступного разу")
        return 0
    good, skipped = pick(rows, st, since)
    if dry:
        for r, cat, why in good:
            log(f"[тест] {cat} ({why}) @{r['user']}: {tg.short(r['comment'], 120)!r} {r['url']}")
        log(f"[тест] прочитано {len(rows)}, цікавих {len(good)}, пропущено {len(skipped)}")
        return 0
    for r, cat, why in good:
        tg.send_row(cfg, r, cat)            # помилка тут = коментар не позначено, піде наступного разу
        st["seen"][r["code"]] = now.isoformat()
        save_state(st)
        time.sleep(pause)
    for r, _, why in skipped:
        st["seen"][r["code"]] = now.isoformat()
        log(f"пропущено ({why}) @{r['user']}: {tg.short(r['comment'], 80)!r}")
    st["last_ok"], st["warned"] = now.isoformat(), ""
    save_state(st)
    log(f"прочитано {len(rows)}, надіслано {len(good)}, пропущено {len(skipped)}")
    return 0


if __name__ == "__main__":
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main("--dry" in sys.argv))
    except tg.TelegramError as e:
        log(f"Telegram: {e}")
        sys.exit(1)
    except Exception as e:
        log(f"помилка: {type(e).__name__}: {str(e)[:300]}")
        sys.exit(1)
