"""Крок 1, лише читає: усі рядки «Действия > Ответы» за 7 днів -> feed.json (зберігається й частковий результат)."""
import sys, json, time
from datetime import datetime, timedelta, timezone
import collect as c
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding="utf-8")
ROWS = r"""() => [...document.querySelectorAll('[data-pressable-container]')].filter(r=>r.offsetParent).map(r=>{
  const t=r.querySelector('time[datetime]'), a=[...r.querySelectorAll('a[href*="/post/"]')].find(x=>/^\/@[^/]+\/post\/[^/]+$/.test(x.getAttribute('href')));
  if(!t||!a) return null;
  const m=a.getAttribute('href').match(/^\/@([^/]+)\/post\/([^/?#]+)/);
  return {user:m[1],code:m[2],url:'https://www.threads.com'+a.getAttribute('href'),time:t.getAttribute('datetime'),
    comment:a.innerText,row:r.innerText,svgs:[...r.querySelectorAll('svg[title],svg[aria-label]')].map(s=>s.getAttribute('title')||s.getAttribute('aria-label')),
    paths:[...r.querySelectorAll('svg path')].map(p=>p.getAttribute('d').slice(0,30)),
    media:[...r.querySelectorAll('img')].filter(i=>i.width>40).map(i=>i.alt), videos:r.querySelectorAll('video').length}}).filter(Boolean)"""
cfg, accs = c.load(); acc = next(a for a in accs if a.expected_username == c.ME)
lock = c.acquire_lock(c.LOGS / ".lock")
if lock is None: sys.exit("BUSY")
since = datetime.now(timezone.utc) - timedelta(days=c.DAYS)
found, end, start = {}, "час вийшов", time.time()
with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(user_data_dir=str(c.profile_dir(acc)), headless=True, locale="ru-RU",
        timezone_id="Europe/Warsaw", ignore_default_args=["--no-sandbox"], viewport={"width":1280,"height":900}, channel=cfg.get("browser_channel") or None)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        c.goto(page, c.BASE + "/activity/replies", ready='a[href*="/post/"]', tries=2)
        who = c.signed_in_user(page)
        if (who or "").lower() != c.ME: sys.exit(f"не той акаунт: {who}")
        idle = 0; t0 = time.time()
        while time.time() - t0 < 75:
            n = len(found)
            for r in page.evaluate(ROWS): found.setdefault(r["code"], r)
            if any(c.when(r) < since for r in found.values()): end = "дійшов до 7 днів"; break
            idle = idle + 1 if len(found) == n else 0
            if idle >= 12: end = "стрічка більше не вантажиться"; break
            page.mouse.move(370, 600); page.mouse.wheel(0, 2500); page.wait_for_timeout(900)
        page.screenshot(path=str(c.HERE / "probe-activity.png"))
    finally:
        ctx.close(); lock.close()
rows = sorted((r for r in found.values() if c.when(r) >= since), key=c.when, reverse=True)
(c.HERE / "feed.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
print(end, "| рядків", len(rows), "| найстаріший", rows[-1]["time"] if rows else None, f"| {time.time()-start:.0f} с")
for r in rows[:8]: print(r["user"], r["svgs"], r["paths"])
