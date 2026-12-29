"""Лише читає: дочитує сторінки, що не встигли завантажитись."""
import sys, json
import collect as c
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding="utf-8")
cfg, accs = c.load(); acc = next(a for a in accs if a.expected_username == c.ME)
rows = json.load(open(c.HERE/"context.json", encoding="utf-8"))
lock = c.acquire_lock(c.LOGS / ".lock")
if lock is None: sys.exit("BUSY")
with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(user_data_dir=str(c.profile_dir(acc)), headless=True, locale="ru-RU",
        timezone_id="Europe/Warsaw", ignore_default_args=["--no-sandbox"], viewport={"width":1280,"height":900}, channel=cfg.get("browser_channel") or None)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for i in (3, 67, 60, 27):
            r = rows[i-1]
            try:
                c.goto(page, r["url"], ready='div[data-pressable-container="true"] time', tries=2)
                page.wait_for_timeout(4000)
                ch = page.evaluate(c.EXTRACT)
                if any(x["code"] == r["code"] for x in ch): r["chain"] = ch
                page.screenshot(path=str(c.HERE / f"media-{r['code']}.png"))
                print(i, [(x["user"], x["text"][:260], x["images"][1:]) for x in ch[:8]])
            except c.Stop: raise
            except Exception as e: print(i, "помилка", str(e)[:120])
    finally:
        ctx.close(); lock.close()
        (c.HERE/"context.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
