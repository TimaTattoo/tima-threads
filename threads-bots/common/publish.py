"""Публікує відповіді й підписується через браузер софту. Перед кожною дією звіряє акаунт і людину, вдруге не натискає."""
import re
import time

from reading import SIGNED_IN, NeedsHuman, check_page, robot, robot_account

PAUSE = 25                    # секунд між діями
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
    /Вы уже ответили|Ви вже відповіли/.test(s.getAttribute('title') || s.getAttribute('aria-label') || ''));})"""


FOLLOW = r"^(?:Подписаться|Підписатися|Підписатись|Стежити|Follow|Подписаться в ответ|Підписатися у відповідь|Стежити у відповідь|Follow back)$"
FOLLOWING = r"^(?:Подписки|Вы подписаны|Отменить подписку|Відстежується|Ви підписані|Стежите|Following|Запрос отправлен|Запрошено|Запит надіслано|Requested|Unfollow)$"
# Кнопка «Подписаться» саме цієї людини: найближчий блок, де є її нік і рівно одна така кнопка (на сторінці ще є рекомендації).
CARD = r"""([user, follow, following]) => {
  const F = new RegExp(follow, 'i'), G = new RegExp(following, 'i'), seen = e => !!(e.offsetWidth || e.offsetHeight);
  const btn = rx => [...document.querySelectorAll('[role="button"],button')].filter(b => seen(b) && rx.test(b.innerText.trim()));
  const leaf = e => [...e.querySelectorAll('span,a,div,h1,h2')].some(x => !x.children.length && x.textContent.trim().replace(/^@/, '').toLowerCase() === user);
  const all = [...btn(F), ...btn(G)];
  document.querySelectorAll('[data-bot-follow]').forEach(b => b.removeAttribute('data-bot-follow'));
  const hits = {todo: [], done: []};
  for (const b of all) {
    for (let e = b.parentElement; e && e !== document.body; e = e.parentElement) {
      if (all.filter(x => e.contains(x)).length > 1) break;
      if (leaf(e)) { (F.test(b.innerText.trim()) ? hits.todo : hits.done).push(b); break; }
    }
  }
  if (hits.todo.length === 1 && !hits.done.length) { hits.todo[0].setAttribute('data-bot-follow', '1'); return 'todo'; }
  if (hits.done.length && !hits.todo.length) return 'done';
  return hits.todo.length ? 'many' : 'none';
}"""


class Odd(RuntimeError):
    """Сторінка виглядає не так, як очікували: нічого не натискаємо."""


def flat(t):
    return re.sub(r"\s+", " ", t or "").strip()


def key(t):
    return re.sub(r"\W+", "", t or "").lower()


def same_text(comment, block):
    """Чи це той самий коментар. Посилання не порівнюємо: Threads показує їх карткою або вкорочує."""
    return all(key(part)[:60] in key(block) for part in re.split(r"(?:https?://|www\.)\S+", comment or ""))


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


def look(page, job, me):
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
    return items[pos], [x for x in items[pos + 1:] if x["user"].lower() == me.lower()]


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


def reply(page, job, me, shots, dry=False):
    """-> (стан, пояснення, посилання). Стани: posted, already, gone, unverified, dry."""
    block, mine = look(page, job, me)
    if block is None:
        return "gone", "коментаря вже немає", ""
    if block["user"].lower() != job["user"].lower() or not same_text(job["comment"], block["text"]):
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
        page.screenshot(path=str(shots / "test.png"))
        return "dry", "усі кроки пройдено, нічого не надіслано", ""
    try:
        button.click(timeout=8000)               # від цього рядка вважаємо, що відповідь могла піти
        page.wait_for_timeout(5000)
        guard(page)
        for _ in range(3):                       # лише перевіряємо, вдруге НЕ надсилаємо
            _, mine = look(page, job, me)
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


def follow(page, job, me, shots, dry=False):
    """-> (стан, пояснення, посилання). Стани: followed, already, gone, unverified, dry."""
    user, state = job["user"].lower(), "none"
    if user == me.lower():
        raise Odd("це наш власний акаунт")
    for url, ready in ((job["url"], 'div[data-pressable-container="true"] time'), (f"https://www.threads.com/@{job['user']}", 'a[href^="/@"]')):
        goto(page, url, ready)
        guard(page)
        for _ in range(4):
            page.wait_for_timeout(1200)
            state = page.evaluate(CARD, [user, FOLLOW, FOLLOWING])
            if state != "none":
                break
        if state != "none":
            break
    if state == "done":
        return "already", "підписка вже є", ""
    if state != "todo":
        return "gone", "не видно кнопки підписки цієї людини", ""
    if dry:
        return "dry", "кнопку підписки знайдено, нічого не натиснуто", ""
    try:
        page.locator("[data-bot-follow]").click(timeout=8000)      # один раз, повторно не натискаємо
        page.wait_for_timeout(3000)
        guard(page)
        for _ in range(4):
            if page.evaluate(CARD, [user, FOLLOW, FOLLOWING]) != "todo":
                return "followed", "", ""
            page.wait_for_timeout(1500)
    except NeedsHuman:
        raise
    except Exception as e:
        return "unverified", f"натиснув, але перевірити не вдалося ({type(e).__name__})", ""
    return "unverified", "натиснув, але Threads не показав підписку", ""


def run(acc, jobs, stop, on_start, on_done, dry=False, pause=PAUSE):
    """jobs: {"kind": "reply" або "follow", ...}. Повертає False, якщо браузер зайнятий (тоді нічого не зроблено).
    NeedsHuman (вхід, перевірка, попередження) летить нагору й зупиняє все."""
    m = robot()
    from playwright.sync_api import sync_playwright
    cfg, prof = robot_account(acc)
    m.LOGS.mkdir(exist_ok=True)
    lock = m.acquire_lock(m.LOGS / ".lock")
    if lock is None:
        return False
    try:
        if m.profile_busy(prof):
            return False
        with m.keep_awake(), sync_playwright() as pw:
            ctx = m.launch(pw, cfg, prof, cfg.get("headless", True))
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
                if (who or "").lower() != acc.me.lower():
                    raise NeedsHuman(f"у браузері софту інший акаунт або вхід злетів (бачу: {who}, треба: {acc.me})")
                odd = 0
                for n, job in enumerate(jobs):
                    if n and stop.wait(0 if dry else pause) or stop.is_set():
                        break
                    on_start(job)
                    try:
                        res = (follow if job["kind"] == "follow" else reply)(page, job, acc.me, acc.folder, dry)
                        odd = 0
                    except NeedsHuman as e:
                        on_done(job, "unverified" if getattr(e, "after_send", False) else "error", str(e), "")
                        raise
                    except Exception as e:
                        page.screenshot(path=str(acc.file("error.png")))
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
