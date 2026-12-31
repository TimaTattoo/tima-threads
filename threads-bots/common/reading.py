"""Читає відповіді в Threads зі сторінки «Действия → Ответы». Нічого не публікує й не лайкає."""
import re
import sys
import time
from datetime import datetime, time as clock

from account import ROBOT

DAY = (clock(9, 0), clock(23, 0))          # поза цими годинами сам не працює (кнопки працюють завжди)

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


def robot():
    if str(ROBOT) not in sys.path:
        sys.path.insert(0, str(ROBOT))
    import robot.main as m
    return m


def robot_account(acc):
    """-> (налаштування софту черги, його акаунт). Профіль браузера беремо лише за своїм ніком."""
    cfg, accs = robot().load()
    return cfg, next(a for a in accs if a.expected_username.lower() == acc.me.lower())


def when(row):
    return datetime.fromisoformat(row["time"].replace("Z", "+00:00"))


def allowed_now(t):
    return DAY[0] <= t < DAY[1]


def parent_of(row):
    """Текст поста, під яким відповіли: у рядку він стоїть перед самим коментарем."""
    lines = row["row"].split("\n")[3:]
    while lines and re.fullmatch(r"[\d\s.,KМтысmln]*", lines[-1]):
        lines.pop()
    body, cm = "\n".join(lines), row["comment"].strip()
    return body[:body.rfind(cm)].strip() if cm and cm in body else ""


def answered(row):
    return any(re.search(r"Вы уже ответили|Ви вже відповіли", s or "") for s in row["svgs"])


def check_page(page):
    if any(w in page.url.lower() for w in ("/login", "challenge", "checkpoint", "captcha", "suspended")):
        raise NeedsHuman("Threads просить увійти або пройти перевірку")


def read_rows(page, since, me, seconds=60):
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
    if (who or "").lower() != me.lower():
        raise NeedsHuman(f"у браузері софту інший акаунт або вхід злетів (бачу: {who}, треба: {me})")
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


def collect(acc, since):
    """Відкриває профіль свого акаунта під замком софту черги. None = браузер зараз зайнятий."""
    m = robot()
    from playwright.sync_api import sync_playwright
    cfg, prof = robot_account(acc)
    m.LOGS.mkdir(exist_ok=True)
    lock = m.acquire_lock(m.LOGS / ".lock")
    if lock is None:
        return None
    try:
        if m.profile_busy(prof):
            return None
        with m.keep_awake(), sync_playwright() as pw:
            ctx = m.launch(pw, cfg, prof, True)
            try:
                return read_rows(ctx.pages[0] if ctx.pages else ctx.new_page(), since, acc.me)
            finally:
                ctx.close()
    finally:
        lock.close()
