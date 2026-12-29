"""Крок 2, лише читає: попередні повідомлення для коментарів, що не стоять прямо під постом із бази."""
import sys, json, csv, re, asyncio, time
import collect as c
from playwright.async_api import async_playwright
sys.stdout.reconfigure(encoding="utf-8")
cfg, accs = c.load(); acc = next(a for a in accs if a.expected_username == c.ME)
flat = lambda t: re.sub(r"\W+", "", t or "").lower()
with open(acc.bank, encoding="utf-8-sig", newline="") as f:
    bank = {flat(v) for r in csv.DictReader(f) for v in r.values() if v and len(v) > 15}
rows = [r for r in json.load(open(c.HERE / "feed.json", encoding="utf-8")) if "Вы уже ответили" not in r["svgs"]][:c.LIMIT]
for r in rows:
    lines = r["row"].split("\n")[3:]
    while lines and re.fullmatch(r"[\d\s.,KМтысmln]*", lines[-1]): lines.pop()
    body = "\n".join(lines); cm = r["comment"].strip()
    r["parent"] = body[:body.rfind(cm)].strip() if cm and cm in body else body
    r["direct"] = bool(r["parent"]) and flat(r["parent"]) in bank
need = [r for r in rows if not r["direct"] or r["media"] or r["videos"] or not r["comment"].strip()]
print("усього", len(rows), "| відкрити", len(need))
if "--go" not in sys.argv: sys.exit()
lock = c.acquire_lock(c.LOGS / ".lock")
if lock is None: sys.exit("BUSY")
stop = []
async def main():
    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(user_data_dir=str(c.profile_dir(acc)), headless=True, locale="ru-RU",
            timezone_id="Europe/Warsaw", ignore_default_args=["--no-sandbox"], viewport={"width":1280,"height":900}, channel=cfg.get("browser_channel") or None)
        q = list(need); t0 = time.time()
        async def tab():
            p = await ctx.new_page()
            while q and not stop and time.time() - t0 < 140:
                r = q.pop(0)
                for n in range(2):
                    try:
                        await p.goto(r["url"], wait_until="commit", timeout=20000)
                        await p.locator(f'a[href*="/post/{r["code"]}"] time').first.wait_for(state="attached", timeout=15000)
                        await p.wait_for_timeout(2000)
                        r["chain"] = await p.evaluate(c.EXTRACT); r.pop("error", None)
                        if r["media"] or r["videos"] or not r["comment"].strip():
                            await p.screenshot(path=str(c.HERE / f"media-{r['code']}.png"))
                        break
                    except Exception as e:
                        r["error"] = str(e)[:150]
                    if any(w in p.url.lower() for w in ("/login", "challenge", "checkpoint", "captcha")): stop.append(p.url)
        try: await asyncio.gather(*[tab() for _ in range(3)])
        finally: await ctx.close()
try: asyncio.run(main())
finally:
    lock.close()
    (c.HERE / "context.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
print("СТОП" if stop else "ok", "| відкрито", sum("chain" in r for r in need), "| помилки", [r["code"] for r in need if "chain" not in r])
for i, r in enumerate(rows, 1):
    if "chain" in r:
        pos = next((n for n, x in enumerate(r["chain"]) if x["code"] == r["code"]), None)
        print(f"\n#{i} {r['user']} pos={pos}")
        for n, x in enumerate(r["chain"][:(pos or 0) + 3]):
            print(("  >> " if n == pos else "     ") + x["user"], "|", " / ".join(x["text"].split("\n")[2:])[:330], "| img", [a for a in x["images"] if "профил" not in a.lower()], x["videos"])
