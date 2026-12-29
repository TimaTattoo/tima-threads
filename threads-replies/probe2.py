"""Лише читає: рядки сторінки «Ответы»."""
import sys, json
import collect as c
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding="utf-8")
cfg, accs = c.load(); acc = next(a for a in accs if a.expected_username == c.ME)
lock = c.acquire_lock(c.LOGS / ".lock")
if lock is None: sys.exit("BUSY")
with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(user_data_dir=str(c.profile_dir(acc)), headless=True, locale="ru-RU",
        timezone_id="Europe/Warsaw", ignore_default_args=["--no-sandbox"], viewport={"width":1280,"height":900}, channel=cfg.get("browser_channel") or None)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        c.goto(page, c.BASE + "/activity/replies", ready='a[href*="/post/"]', tries=2)
        page.wait_for_timeout(2000)
        page.screenshot(path=str(c.HERE / "probe-activity.png"))
        print(page.url, c.signed_in_user(page))
        print(json.dumps(page.evaluate(r"""() => [...document.querySelectorAll('a[href*="/post/"]')].filter(a=>a.offsetParent).slice(0,30).map(a=>{
          const r=a.closest('[data-pressable-container]'); return [a.getAttribute('href'), a.innerText.slice(0,60), r? r.innerText.slice(0,160):null, r? r.querySelectorAll('time').length : -1]})"""), ensure_ascii=False, indent=0))
    finally:
        ctx.close(); lock.close()
