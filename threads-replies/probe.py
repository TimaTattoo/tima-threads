"""Лише читає: як влаштована сторінка «Действия > Ответы»."""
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
        c.goto(page, c.BASE + "/")
        page.locator('a[href^="/activity"]').first.click()
        page.wait_for_timeout(5000); c.check_page(page)
        print(page.url, [ (a.get_attribute("href"), a.inner_text()) for a in page.locator('a[href^="/activity"]').all()])
        print(page.locator("body").inner_text()[:1500])
        print(page.url)
        page.screenshot(path=str(c.HERE / "probe-activity.png"))
        print(json.dumps(page.evaluate(r"""() => ({
          pressable: document.querySelectorAll('[data-pressable-container]').length,
          times: document.querySelectorAll('time').length,
          links: [...document.querySelectorAll('a[href*="/post/"]')].slice(0,12).map(a=>[a.getAttribute('href'), a.innerText.slice(0,80), !!a.querySelector('time')]),
          first: (()=>{const e=document.querySelector('[data-pressable-container]'); return e? e.outerHTML.replace(/class="[^"]*"/g,'').replace(/style="[^"]*"/g,'').replace(/src="[^"]*"/g,'').slice(0,5000):null})()
        })"""), ensure_ascii=False, indent=1))
    finally:
        ctx.close(); lock.close()
