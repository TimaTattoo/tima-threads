"""Публікує затверджені відповіді з replies.txt під коментарями з comments.json. Журнал: posted.json.
  post.py --dry 2          набрати текст, зробити скріншот, НЕ надсилати
  post.py 2                одна відповідь
  post.py --next 14        наступні 14 за порядком
Перед кожною відповіддю звіряє акаунт, автора, текст коментаря й чи немає вже відповіді. Перша дивина -> стоп.
"""
import sys, json, re, time
from datetime import datetime
import collect as c
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
LOG = c.HERE / "posted.json"
MAX_SEC, PAUSE = 4 * 60, 25       # блок до 5 хвилин, щоб не заважати кнопці робота
WARN = re.compile(r"captcha|капч|подозрительн|підозріл|suspicious|automated|автоматизирован|автоматизован|try again later|"
                  r"повторите попытку позже|попробуйте позже|спробуйте пізніше|ограничили|обмежили|we limit|we restrict|"
                  r"подтвердите, что|не удалось опубликовать|не вдалося опублікувати|couldn.t post", re.I)
flat = lambda t: re.sub(r"\s+", " ", t or "").strip()
key = lambda t: re.sub(r"\W+", "", t or "").lower()
comments = {x["n"]: x for x in json.load(open(c.HERE / "comments.json", encoding="utf-8"))}
replies = [(int(a), b) for a, b in (l.rstrip("\n").split(" | ", 1) for l in open(c.HERE / "replies.txt", encoding="utf-8") if l.strip())]
log = json.load(open(LOG, encoding="utf-8")) if LOG.exists() else []
done = {x["n"] for x in log if x["status"] in ("posted", "skipped")}

def save(n, status, **kw):
    log.append({"n": n, "code": comments[n]["url"].rsplit("/", 1)[1], "user": comments[n]["user"], "status": status,
                "at": f"{datetime.now():%Y-%m-%d %H:%M:%S}", **kw})
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{datetime.now():%H:%M:%S} #{n} {comments[n]['user']}: {status} {kw.get('reply_url') or kw.get('reason') or ''}")

def warnings(page):
    """Попередження шукаємо у вікнах і сповіщеннях, а не в текстах постів."""
    for t in page.locator('[role="dialog"],[role="alert"],[role="alertdialog"],[role="status"]').all_inner_texts():
        if WARN.search(t): return flat(t)[:300]
    return ""

def guard(page):
    c.check_page(page)
    w = warnings(page)
    if w: raise c.Stop("попередження Threads: " + w)

def look(page, cm):
    """Відкриває коментар; повертає (блок коментаря, відповіді T після нього)."""
    c.goto(page, cm["url"], ready='div[data-pressable-container="true"] time', tries=3)
    code = cm["url"].rsplit("/", 1)[1]
    items = []
    for _ in range(10):
        items = page.evaluate(c.EXTRACT)
        if any(x["code"] == code for x in items): break
        page.wait_for_timeout(1000)
    page.wait_for_timeout(2500)
    items = page.evaluate(c.EXTRACT)
    guard(page)
    pos = next((n for n, x in enumerate(items) if x["code"] == code), None)
    if pos is None: return None, []
    return items[pos], [x for x in items[pos + 1:] if x["user"].lower() == c.ME]

def answered_mark(page, code):
    return page.evaluate(r"""code => [...document.querySelectorAll('div[data-pressable-container="true"]')].some(b => {
      const t = b.querySelector('time[datetime]'), a = t && t.closest('a');
      return a && a.getAttribute('href').includes('/post/' + code) && [...b.querySelectorAll('svg')].some(s =>
        /Вы уже ответили/.test(s.getAttribute('title') || s.getAttribute('aria-label') || ''));})""", code)

def one(page, n, text, dry):
    cm = comments[n]; code = cm["url"].rsplit("/", 1)[1]
    block, mine = look(page, cm)
    if block is None:
        return save(n, "skipped", reason="коментаря немає на сторінці (видалений або недоступний)")
    if block["user"].lower() != cm["user"].lower() or (cm["comment"] and key(cm["comment"])[:60] not in key(block["text"])):
        return save(n, "skipped", reason="автор або текст коментаря не збігається")
    if mine or answered_mark(page, code):
        return save(n, "skipped", reason="T уже відповів: " + (flat(mine[0]["text"])[:100] if mine else "позначка Threads"))
    boxes = page.locator('[contenteditable="true"]:visible')
    hint = page.get_by_text(re.compile(rf"^(Ответьте|Відповідь|Reply to)\s+{re.escape(cm['user'])}", re.I))
    if boxes.count() != 1 or hint.count() < 1:
        page.screenshot(path=str(c.HERE / f"post-{n}.png"))
        raise c.Stop(f"#{n}: полів {boxes.count()}, підказок «Ответьте {cm['user']}» {hint.count()}")
    box = boxes.first; box.click(timeout=8000); page.keyboard.insert_text(text); page.wait_for_timeout(1200)
    if flat(box.inner_text()) != flat(text):
        page.screenshot(path=str(c.HERE / f"post-{n}.png")); raise c.Stop(f"#{n}: текст у полі відрізняється: {box.inner_text()!r}")
    if dry:
        page.screenshot(path=str(c.HERE / f"post-{n}.png"))
        print("ПРОБА, не надіслано. Кнопки:", page.evaluate(r"""() => {let e=document.querySelector('[contenteditable="true"]');
          for(let i=0;i<14&&e.parentElement;i++) e=e.parentElement;
          return [...e.querySelectorAll('[role="button"],button')].map(b=>[b.innerText.slice(0,40),[...b.querySelectorAll('svg')].map(s=>s.getAttribute('title')||s.getAttribute('aria-label')).join(),b.getAttribute('aria-disabled')])}"""))
        return
    send(page, box); page.wait_for_timeout(5000); guard(page)
    for _ in range(3):                       # перевірка після перезавантаження, повторно НЕ надсилаємо
        _, mine = look(page, cm)
        hit = next((x for x in mine if key(text) in key(x["text"])), None)
        if hit: return save(n, "posted", reply_url=hit["url"], text=text)
        page.wait_for_timeout(4000)
    page.screenshot(path=str(c.HERE / f"post-{n}.png"))
    save(n, "unverified", reason="надіслано, але відповідь під коментарем не видно", text=text)
    raise c.Stop(f"#{n}: не бачу відповіді після надсилання")

def send(page, box):
    """Кругла кнопка зі стрілкою праворуч від поля: шукаємо за місцем, щоб не натиснути «Ответ» під постом."""
    bb = box.bounding_box(); hits = []
    for b in page.locator('[role="button"]:visible').filter(has=page.locator('svg')).all():
        t = b.locator("svg").first; r = b.bounding_box()
        name = t.get_attribute("title") or t.get_attribute("aria-label") or ""
        if r and re.fullmatch(r"Ответ|Відповідь|Reply|Опубликовать|Опублікувати|Post", name) \
                and r["x"] >= bb["x"] + bb["width"] - 5 and r["x"] < bb["x"] + bb["width"] + 120 \
                and r["y"] + r["height"] > bb["y"] - 5 and r["y"] < bb["y"] + bb["height"] + 25:
            hits.append(b)
    if len(hits) != 1: raise c.Stop(f"кнопок надсилання {len(hits)}, а не 1")
    hits[0].click(timeout=8000)

def main():
    a = sys.argv[1:]; dry = "--dry" in a
    if "--next" in a: todo = [r for r in replies if r[0] not in done][:int(a[a.index("--next") + 1])]
    else: todo = [r for r in replies if str(r[0]) in a and r[0] not in done]
    now = f"{datetime.now():%H:%M}"
    if any(a <= now < b for a, b in (("18:10", "18:45"), ("22:40", "23:15"))): print("вікно робота, не починаю"); return 5
    tail = (c.LOGS / "robot.log").read_text(encoding="utf-8").strip().splitlines()[-1]
    if "робот уже працює" in tail: print("роботу щойно відмовили в запуску, не починаю:", tail); return 6
    cfg, accs = c.load(); acc = next(x for x in accs if x.expected_username == c.ME)
    lock = c.acquire_lock(c.LOGS / ".lock")
    if lock is None: print("BUSY"); return 2
    t0 = time.time(); rc = 0
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(user_data_dir=str(c.profile_dir(acc)), headless=cfg.get("headless", True),
                locale="ru-RU", timezone_id="Europe/Warsaw", ignore_default_args=["--no-sandbox"],
                viewport={"width": 1280, "height": 900}, channel=cfg.get("browser_channel") or None)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                c.goto(page, c.BASE + "/")
                who = None
                for _ in range(10):
                    who = c.signed_in_user(page)
                    if who: break
                    page.wait_for_timeout(1000)
                guard(page)
                if (who or "").lower() != c.ME: raise c.Stop(f"не той акаунт: {who}")
                print("акаунт", who)
                for k, (n, text) in enumerate(todo):
                    if time.time() - t0 > MAX_SEC: print("час запуску вийшов"); break
                    if k: page.wait_for_timeout(PAUSE * 1000)
                    one(page, n, text, dry)
            finally:
                ctx.close()
    except c.Stop as e: print("СТОП:", e); rc = 3
    except Exception as e: print("ПОМИЛКА:", type(e).__name__, str(e)[:300]); rc = 4
    finally: lock.close()
    print(f"{time.time()-t0:.0f} с, код {rc}"); return rc

if __name__ == "__main__": sys.exit(main())
