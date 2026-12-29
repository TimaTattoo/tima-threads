"""Лише ЧИТАЄ коментарі до постів @_tima.tattoo_ і зберігає їх у JSON.
Нічого не публікує, не лайкає, не видаляє. Код, базу й чергу робота не змінює.

Бере той самий замок, що й робот (logs/.lock): якщо робот працює — одразу виходить.
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROBOT = HERE.parent / "threads-robot"
sys.path.insert(0, str(ROBOT))
sys.dont_write_bytecode = True
from robot.main import LOGS, acquire_lock, load, profile_dir  # noqa: E402

ME = "_tima.tattoo_"
DAYS, LIMIT = 7, 80
BASE = "https://www.threads.com"

# Кожен пост/коментар на сторінці: автор, посилання, час, текст, медіа
EXTRACT = r"""() => [...document.querySelectorAll('div[data-pressable-container="true"]')].map(b => {
  const t = b.querySelector('time[datetime]');
  const a = t && t.closest('a[href*="/post/"]');
  if (!a) return null;
  const m = a.getAttribute('href').match(/^\/@([^/]+)\/post\/([^/?#]+)/);
  if (!m) return null;
  return {user: m[1], code: m[2], url: `https://www.threads.com/@${m[1]}/post/${m[2]}`,
          time: t.getAttribute('datetime'), text: b.innerText,
          images: [...b.querySelectorAll('img[alt]')].map(i => i.alt).filter(Boolean),
          videos: b.querySelectorAll('video').length};
}).filter(Boolean)"""


class Stop(RuntimeError):
    pass


def check_page(page):
    url = page.url.lower()
    if any(w in url for w in ("/login", "challenge", "checkpoint", "captcha", "suspended")):
        raise Stop(f"Threads показав вхід або перевірку: {page.url.split('?')[0]}")


def goto(page, url, ready='a[href^="/@"]', tries=3):
    """Відкриває сторінку й чекає на вміст; за повільної мережі пробує ще раз."""
    for n in range(tries):
        try:
            page.goto(url, wait_until="commit", timeout=20000)
            page.locator(ready).first.wait_for(state="attached", timeout=20000)
            page.wait_for_timeout(1500)
            check_page(page)
            return
        except Stop:
            raise
        except Exception:
            check_page(page)
            if n == tries - 1:
                raise
            page.wait_for_timeout(3000)


def signed_in_user(page):
    """Акаунт із посилання «Профіль» у меню."""
    return page.evaluate(r"""() => {
      for (const a of document.querySelectorAll('a[href^="/@"]')) {
        const m = a.getAttribute('href').match(/^\/@([^/?#]+)\/?$/);
        const label = a.querySelector('svg[aria-label]')?.getAttribute('aria-label') || '';
        if (m && [a.innerText.trim(), label, a.getAttribute('aria-label') || '']
              .some(t => /^(Профиль|Профіль|Profile)$/i.test(t))) return m[1];
      }
      return null;
    }""")


def scroll_collect(page, rounds):
    found, idle = {}, 0
    for _ in range(rounds):
        before = len(found)
        for it in page.evaluate(EXTRACT):
            found.setdefault(it["code"], it)
        idle = idle + 1 if len(found) == before else 0
        if idle >= 4:
            break
        page.mouse.move(640, 500)
        page.mouse.wheel(0, 1800)
        page.wait_for_timeout(1500)
    return list(found.values())


def when(it):
    return datetime.fromisoformat(it["time"].replace("Z", "+00:00"))


def main():
    from playwright.sync_api import sync_playwright
    cfg, accs = load()
    acc = next(a for a in accs if a.expected_username == ME)
    lock = acquire_lock(LOGS / ".lock")
    if lock is None:
        print("Робот зараз працює, профіль не відкриваю.")
        return 2
    since = datetime.now(timezone.utc) - timedelta(days=DAYS)
    out = {"account": None, "collected_at": datetime.now().isoformat(timespec="seconds"),
           "activity": [], "threads": [], "errors": []}
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir(acc)), headless=cfg.get("headless", True), locale="ru-RU",
                timezone_id=cfg.get("timezone", "Europe/Warsaw"), ignore_default_args=["--no-sandbox"],
                viewport={"width": 1280, "height": 900}, channel=cfg.get("browser_channel") or None)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                goto(page, BASE + "/")
                out["account"] = signed_in_user(page)
                if (out["account"] or "").lower() != ME:
                    page.screenshot(path=str(HERE / "account-check.png"))
                    raise Stop(f"не підтвердив акаунт {ME}, бачу: {out['account']}")
                goto(page, BASE + "/activity/replies")
                items = scroll_collect(page, 60)
                out["activity"] = items
                todo = sorted((i for i in items if i["user"].lower() != ME and when(i) >= since),
                              key=when, reverse=True)
                for it in todo:
                    if sum(1 for t in out["threads"] if not t["answered"]) >= LIMIT:
                        break
                    try:
                        goto(page, it["url"])
                        chain = page.evaluate(EXTRACT)
                        pos = next((n for n, c in enumerate(chain) if c["code"] == it["code"]), None)
                        if pos is None:
                            raise RuntimeError("коментар не знайдено на його сторінці")
                        after = chain[pos + 1:]
                        out["threads"].append({
                            "comment": chain[pos], "before": chain[:pos], "after": after,
                            "answered": any(c["user"].lower() == ME for c in after)})
                    except Stop:
                        raise
                    except Exception as e:
                        out["errors"].append({"url": it["url"], "error": str(e)[:200]})
            finally:
                ctx.close()
    except Stop as e:
        out["errors"].append({"stop": str(e)})
        print("СТОП:", e)
    finally:
        lock.close()
        path = HERE / f"raw-{datetime.now():%Y%m%d-%H%M%S}.json"
        path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{path.name}: у стрічці {len(out['activity'])}, перевірено {len(out['threads'])}, "
              f"без відповіді {sum(1 for t in out['threads'] if not t['answered'])}, помилок {len(out['errors'])}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
