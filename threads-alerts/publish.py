"""Публікує відповіді в Threads через браузер софту. Перед кожною звіряє акаунт, автора, текст і чи немає вже відповіді."""
import re
import sys
import time

from alerts import HERE, ME, ROBOT, SIGNED_IN, NeedsHuman, check_page

PAUSE = 25                    # секунд між відповідями
WARN = re.compile(r"captcha|капч|подозрительн|підозріл|suspicious|automated|автоматизирован|автоматизован|try again later|"
                  r"повторите попытку позже|попробуйте позже|спробуйте пізніше|ограничили|обмежили|we limit|we restrict|"
                  r"подтвердите, что|не удалось опубликовать|не вдалося опублікувати|couldn.t post", re.I)
EXTRACT = r"""() => [...document.querySelectorAll('div[data-pressable-container="true"]')].map(b => {
  const t = b.querySelector('time[datetime]'), a = t && t.closest('a[href*="/post/"]');
  if (!a) return null;
  const m = a.getAttribute('href').match(/^\/@([^/]+)\/post\/([^/?#]+)/);
  return m && {user: m[1], code: m[2], url: `https://www.threads.com/@${m[1]}/post/${m[2]}`, text: b.innerText};
}).filter(Boolean)"""
ANSWERED = r"""code => [...document.querySelectorAll('div[data-pressable-container="true"]')].some(b => {
  const t = b.querySelector('time[datetime]'), a = t && t.closest('a');
  return a && a.getAttribute('href').includes('/post/' + code) && [...b.querySelectorAll('svg')].some(s =>
    /Вы уже ответили/.test(s.getAttribute('title') || s.getAttribute('aria-label') || ''));})"""


class Odd(RuntimeError):
    """Сторінка виглядає не так, як очікували: нічого не натискаємо."""


def flat(t):
    return re.sub(r"\s+", " ", t or "").strip()


def key(t):
    return re.sub(r"\W+", "", t or "").lower()


def guard(page):
    check_page(page)
    for t in page.locator('[role="dialog"],[role="alert"],[role="alertdialog"],[role="status"]').all_inner_texts():
        if WARN.search(t):
            raise NeedsHuman("Threads показав попередження: " + flat(t)[:200])


def goto(page, url, ready):
    for n in range(3):
        try:
            page.goto(url, wait_until="commit", timeout=20000)
            page.locator(ready).first.wait_for(state="attached", timeout=20000)
            break
        except Exception:
            check_page(page)
            if n == 2:
                raise
            page.wait_for_timeout(3000)
    page.wait_for_timeout(1500)
    check_page(page)


def look(page, job):
    """-> (блок коментаря або None, наші відповіді під ним)"""
    goto(page, job["url"], 'div[data-pressable-container="true"] time')
    items = []
    for _ in range(10):
        items = page.evaluate(EXTRACT)
        if any(x["code"] == job["code"] for x in items):
            break
        page.wait_for_timeout(1000)
    page.wait_for_timeout(2500)
    items = page.evaluate(EXTRACT)
    guard(page)
    pos = next((n for n, x in enumerate(items) if x["code"] == job["code"]), None)
    if pos is None:
        return None, []
    return items[pos], [x for x in items[pos + 1:] if x["user"].lower() == ME]


def send_button(page, box):
    """Кругла кнопка праворуч від поля: шукаємо за місцем, щоб не натиснути «Ответ» під постом."""
    bb, hits = box.bounding_box(), []
    for b in page.locator('[role="button"]:visible').filter(has=page.locator("svg")).all():
        s, r = b.locator("svg").first, b.bounding_box()
        name = s.get_attribute("title") or s.get_attribute("aria-label") or ""
        if r and re.fullmatch(r"Ответ|Відповідь|Reply|Опубликовать|Опублікувати|Post", name) \
                and bb["x"] + bb["width"] - 5 <= r["x"] < bb["x"] + bb["width"] + 120 \
                and r["y"] + r["height"] > bb["y"] - 5 and r["y"] < bb["y"] + bb["height"] + 25:
            hits.append(b)
    if len(hits) != 1:
        raise Odd(f"кнопок надсилання {len(hits)}, а не 1")
    return hits[0]


def one(page, job, dry=False):
    """-> (стан, пояснення, посилання). Стани: posted, already, gone, unverified, dry."""
    block, mine = look(page, job)
    if block is None:
        return "gone", "коментаря вже немає", ""
    if block["user"].lower() != job["user"].lower() or key(job["comment"])[:60] not in key(block["text"]):
        return "gone", "автор або текст коментаря змінився", ""
    if mine or page.evaluate(ANSWERED, job["code"]):
        return "already", "твоя відповідь там уже є", mine[0]["url"] if mine else ""
    boxes = page.locator('[contenteditable="true"]:visible')
    hint = page.get_by_text(re.compile(rf"^(Ответьте|Відповідь|Reply to)\s+{re.escape(job['user'])}", re.I))
    if boxes.count() != 1 or hint.count() < 1:
        raise Odd(f"полів для відповіді {boxes.count()}, підказок {hint.count()}")
    box = boxes.first
    box.click(timeout=8000)
    page.keyboard.insert_text(job["text"])
    page.wait_for_timeout(1200)
    if flat(box.inner_text()) != flat(job["text"]):
        raise Odd("текст у полі відрізняється від чернетки")
    button = send_button(page, box)
    if dry:
        page.screenshot(path=str(HERE / "test.png"))
        return "dry", "усі кроки пройдено, нічого не надіслано", ""
    try:
        button.click(timeout=8000)               # від цього рядка вважаємо, що відповідь могла піти
        page.wait_for_timeout(5000)
        guard(page)
        for _ in range(3):                       # лише перевіряємо, вдруге НЕ надсилаємо
            _, mine = look(page, job)
            hit = next((x for x in mine if key(job["text"]) in key(x["text"])), None)
            if hit or (mine and not key(job["text"])):
                return "posted", "", (hit or mine[0])["url"]
            page.wait_for_timeout(4000)
    except NeedsHuman as e:
        e.after_send = True
        raise
    except Exception as e:
        return "unverified", f"надіслано, але перевірити не вдалося ({type(e).__name__})", ""
    return "unverified", "надіслано, але відповіді під коментарем не видно", ""


def run(jobs, stop, on_start, on_done, dry=False, pause=PAUSE):
    """Повертає False, якщо браузер зайнятий (тоді нічого не зроблено).
    NeedsHuman (вхід, перевірка, попередження) летить нагору й зупиняє все."""
    sys.path.insert(0, str(ROBOT))
    from robot.main import LOGS, acquire_lock, keep_awake, launch, load, profile_busy
    from playwright.sync_api import sync_playwright
    cfg, accs = load()
    acc = next(a for a in accs if a.expected_username == ME)
    lock = acquire_lock(LOGS / ".lock")
    if lock is None:
        return False
    try:
        if profile_busy(acc):
            return False
        with keep_awake(), sync_playwright() as pw:
            ctx = launch(pw, cfg, acc, cfg.get("headless", True))
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                goto(page, "https://www.threads.com/", 'a[href^="/@"]')
                who = None
                for _ in range(10):
                    who = page.evaluate(SIGNED_IN)
                    if who:
                        break
                    page.wait_for_timeout(1000)
                guard(page)
                if (who or "").lower() != ME:
                    raise NeedsHuman(f"у браузері софту інший акаунт або вхід злетів (бачу: {who})")
                odd = 0
                for n, job in enumerate(jobs):
                    if n and stop.wait(0 if dry else pause) or stop.is_set():
                        break
                    on_start(job)
                    try:
                        res = one(page, job, dry)
                        odd = 0
                    except NeedsHuman as e:
                        on_done(job, "unverified" if getattr(e, "after_send", False) else "error", str(e), "")
                        raise
                    except Exception as e:
                        page.screenshot(path=str(HERE / "error.png"))
                        res, odd = ("error", str(e)[:200] if isinstance(e, Odd) else type(e).__name__, ""), odd + 1
                    on_done(job, *res)
                    if res[0] == "unverified" or odd >= 2:      # щось не так: далі не йдемо
                        break
            finally:
                ctx.close()
        return True
    finally:
        lock.close()
        time.sleep(0.5)
