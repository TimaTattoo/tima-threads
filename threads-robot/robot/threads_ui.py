"""Керування сайтом threads.com через Playwright (ставить пост у рідний планувальник Threads).
Селектори підтримують російський, український та англійський інтерфейс."""
import re
from datetime import datetime

COMPOSER_LABELS = ["Пустое текстовое поле", "Порожнє текстове поле", "Empty text field"]
MORE_LABELS = ["Ещё", "Більше", "More"]
SCHEDULE_ITEM = ["Запланировать…", "Запланувати…", "Schedule…", "Запланировать...", "Schedule..."]
DONE = ["Готово", "Done"]
SCHEDULE_BTN = ["Запланировать", "Запланувати", "Schedule"]
DISCARD = ["Не сохранять", "Не зберігати", "Don't save", "Discard"]
CANCEL = ["Отмена", "Скасувати", "Cancel"]
ATTACH_LABELS = ["Прикрепить медиафайлы", "Прикрепить медиафайл", "Прикріпити медіафайли",
                 "Додати медіафайли", "Attach media", "Add media", "Медиафайлы"]
TOPIC_INPUT = ['input[placeholder="Сообщество или тема"]', 'input[placeholder="Спільнота або тема"]',
               'input[placeholder="Community or topic"]', 'input[placeholder="Add a topic"]']
LOCATION_BTN = re.compile(r"Добавить местоположение|Додати місцезнаходження|Додати місце|Add location", re.I)
PLACE_INPUT = ['input[placeholder="Поиск мест"]', 'input[placeholder="Пошук місць"]',
               'input[placeholder="Search locations"]', 'input[placeholder="Search places"]']
NEXT_MONTH = ["Следующий месяц", "Наступний місяць", "Next month"]
MONTHS = [
    ["январ", "січ", "january"], ["феврал", "лют", "february"], ["март", "берез", "march"],
    ["апрел", "квіт", "april"], ["мая", "май", "трав", "may"], ["июн", "черв", "june"],
    ["июл", "лип", "july"], ["август", "серп", "august"], ["сентябр", "верес", "september"],
    ["октябр", "жовт", "october"], ["ноябр", "листопад", "november"], ["декабр", "груд", "december"],
]


DRAFTS = ["Черновики", "Чернетки", "Drafts"]
SCHEDULED_FOR = re.compile(r"^(?:Будет опубликован|Буде опублікован|Will be published|Will post|Scheduled for).*?(\d{1,2}:\d{2})", re.I)
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm")


def confirm_timeout(media):
    """Скільки секунд чекати після «Запланировать»: відео Threads обробляє довго."""
    if any(str(p).lower().endswith(VIDEO_EXT) for p in media or []):
        return 300
    return 60 if media else 30


def _flat(t):
    return re.sub(r"\s+", " ", t or "").strip()


def scheduled_items(body, username):
    """З тексту вікна «Черновики» -> [(HH:MM, текст)] лише запланованих. Чернетки без дати не рахуються:
    вони йдуть одразу за запланованим постом і починаються з рядка з ім'ям акаунта."""
    items, cur = [], None
    for line in (body or "").splitlines():
        m = SCHEDULED_FOR.match(line.strip())
        if m:
            cur = [m.group(1).zfill(5), 0, []]
            items.append(cur)
        elif cur is not None:
            if username and line.strip().lower() == username.lower():
                cur[1] += 1
                if cur[1] > 1:
                    cur = None                 # почалась інша чернетка
                    continue
            cur[2].append(line)
    return [(hm, _flat("\n".join(ls))) for hm, _, ls in items]


class UIError(RuntimeError):
    pass


class QueueFull(UIError):
    """Threads не дає запланувати більше (ліміт відкладених постів)."""


def _any_text(page_or_loc, texts, exact=True):
    pat = "|".join(re.escape(t) for t in texts)
    rx = re.compile(f"^({pat})$" if exact else f"({pat})", re.I)
    return page_or_loc.get_by_text(rx)


class ThreadsUI:
    def __init__(self, page, shots_dir=None):
        self.page = page
        self.shots = shots_dir
        self.submitted = False          # чи натиснуто «Запланировать» для останнього посту

    def snap(self, name):
        if self.shots:
            try:
                self.page.screenshot(path=str(self.shots / f"{datetime.now():%Y%m%d-%H%M%S}-{name}.png"))
            except Exception:
                pass

    # ---------- стан ----------
    def open_home(self):
        last = None
        for _ in range(3):
            try:
                self.page.goto("https://www.threads.com/", wait_until="domcontentloaded", timeout=60000)
                self.page.wait_for_timeout(3000)
                return
            except Exception as e:
                last = e
                self.page.wait_for_timeout(5000)
        raise UIError(f"сайт Threads не відкрився (інтернет?): {type(last).__name__}")

    def composer_trigger(self):
        sel = ",".join(f'[aria-label^="{l}"]' for l in COMPOSER_LABELS)
        return self.page.locator(sel).first

    def is_logged_in(self):
        try:
            self.composer_trigger().wait_for(state="visible", timeout=8000)
            return True
        except Exception:
            return False

    def dialog(self):
        return self.page.locator('[role="dialog"]').filter(
            has=self.page.locator('[contenteditable="true"]')).last

    # ---------- кроки ----------
    def open_composer(self):
        self.composer_trigger().click()
        self.page.locator('[role="dialog"] [contenteditable="true"]').first.wait_for(timeout=10000)
        self.page.wait_for_timeout(500)

    def current_username_ok(self, expected):
        if not expected:
            return True
        return expected.lower() in self.dialog().inner_text().lower()

    def type_text(self, text):
        box = self.page.locator('[role="dialog"] [contenteditable="true"]').first
        box.click()
        self.page.keyboard.insert_text(text)
        self.page.wait_for_timeout(400)
        got = box.inner_text().strip()
        if text.strip()[:30] not in got:
            raise UIError("текст не вставився в поле")

    def attach_media(self, paths):
        """Прикріплює фото/відео до посту і чекає, поки вони завантажаться."""
        if not paths:
            return
        paths = [str(p) for p in paths]
        d = self.dialog()
        before = d.locator("img, video").count()
        done = False
        sel = ",".join(f'[aria-label="{l}"]' for l in ATTACH_LABELS)
        icon = d.locator(sel)
        if icon.count():
            try:
                with self.page.expect_file_chooser(timeout=6000) as fc:
                    icon.first.click()
                fc.value.set_files(paths)
                done = True
            except Exception:
                done = False
        if not done:
            inp = d.locator('input[type="file"]')
            if inp.count() == 0:
                inp = self.page.locator('input[type="file"]')
            if inp.count() == 0:
                raise UIError("не знайшов, куди завантажити медіа")
            inp.first.set_input_files(paths)
        # чекаємо прев'ю і завершення завантаження (відео довше)
        for _ in range(180):
            self.page.wait_for_timeout(1000)
            n = d.locator("img, video").count()
            busy = d.locator('[role="progressbar"]').count()
            if n >= before + len(paths) and not busy:
                self.page.wait_for_timeout(1500)
                return
        raise UIError("медіа не завантажилось за 3 хвилини")

    def set_topic(self, topic):
        """Ставить спільноту/тему. Повертає назву, яку прийняв Threads, або '' (пост іде без теми)."""
        if not topic:
            return ""
        d = self.dialog()
        inp = d.locator(", ".join(TOPIC_INPUT)).first
        try:
            inp.wait_for(timeout=5000)
            inp.click()
            inp.fill("")
            inp.type(topic, delay=40)
            opts = self.page.locator('[role="listbox"] [role="option"]')
            opts.first.wait_for(timeout=8000)
            self.page.wait_for_timeout(800)
            texts = [t.strip() for t in opts.all_inner_texts()]
            idx = next((i for i, t in enumerate(texts) if t.split("\n")[0].strip().lower() == topic.lower()), 0)
            opts.nth(idx).click()
            self.page.wait_for_timeout(600)
            got = inp.input_value().strip()
            if not got:
                raise UIError("тема не прийнялась")
            return got
        except Exception:
            try:
                inp.fill("")
            except Exception:
                pass
            return ""

    def set_location(self, place):
        """Додає місце (наприклад Warszawa). Повертає назву або '' якщо не вийшло."""
        if not place:
            return ""
        d = self.dialog()
        try:
            d.get_by_role("button", name=LOCATION_BTN).first.click()
            box = self.page.locator(", ".join(PLACE_INPUT)).first
            box.wait_for(timeout=8000)
            box.click()
            box.type(place, delay=40)
            self.page.wait_for_timeout(2500)
            pdlg = self.page.locator('[role="dialog"]').filter(has=box).last
            rx = re.compile(rf"^{re.escape(place)}\s+(Значок|Іконка|Instagram|Icon|Ikona)", re.I)
            cand = pdlg.get_by_role("button", name=rx)
            if cand.count() == 0:
                cand = pdlg.get_by_role("button", name=re.compile(rf"^{re.escape(place)}", re.I))
            cand.first.click()
            self.page.wait_for_timeout(1000)
            ok = self.dialog().get_by_role("button", name=re.compile(rf"^{re.escape(place)}$", re.I)).count() > 0
            return place if ok else ""
        except Exception:
            # закриваємо вікно вибору місця, якщо воно лишилось
            try:
                pd = self.page.locator('[role="dialog"]').filter(has=self.page.locator(", ".join(PLACE_INPUT))).last
                if pd.count():
                    _any_text(pd, CANCEL).first.click(timeout=2000)
            except Exception:
                pass
            return ""

    def open_schedule_picker(self):
        d = self.dialog()
        sel = ",".join(f'[aria-label="{l}"]' for l in MORE_LABELS)
        d.locator(sel).first.click()
        self.page.wait_for_timeout(600)
        item = self.page.locator('[role="menuitem"]').filter(has=_any_text(self.page, SCHEDULE_ITEM))
        if item.count() == 0:
            item = _any_text(self.page, SCHEDULE_ITEM)
        item.first.click()
        self.page.locator('input[placeholder="hh"]').wait_for(timeout=8000)
        self.page.wait_for_timeout(400)

    def _day_cell(self, when):
        """Клітинка дня: її текст виду 'Понедельник, 21 декабрь 2026 г.\n21'."""
        stems = MONTHS[when.month - 1]
        cells = self.page.locator('[role="grid"] [role="gridcell"]')
        for i in range(cells.count()):
            c = cells.nth(i)
            label = (c.inner_text() or "").split("\n")[0].lower()
            if str(when.year) in label and re.search(rf"(^|\D){when.day}(\D|$)", label) \
                    and any(st in label for st in stems):
                if c.get_attribute("aria-disabled") == "true":
                    raise UIError(f"дата {when:%d.%m.%Y} недоступна в календарі")
                return c
        return None

    def pick_date(self, when):
        nxt = ",".join(f'[aria-label="{l}"]' for l in NEXT_MONTH)
        for _ in range(4):
            cell = self._day_cell(when)
            if cell is not None:
                cell.click()
                self.page.wait_for_timeout(300)
                return
            btn = self.page.locator(nxt)
            if btn.count() == 0:
                break
            btn.first.click()
            self.page.wait_for_timeout(400)
        raise UIError(f"не знайшов дату {when:%d.%m.%Y} в календарі")

    def set_time(self, when):
        for ph, val in (("hh", f"{when:%H}"), ("mm", f"{when:%M}")):
            inp = self.page.locator(f'input[placeholder="{ph}"]')
            inp.click()
            self.page.keyboard.press("Control+A")
            self.page.keyboard.type(val)
            self.page.wait_for_timeout(150)
            if inp.input_value() != val:
                raise UIError(f"поле {ph} не прийняло {val}")
        _any_text(self.page, DONE).last.click()
        self.page.wait_for_timeout(700)
        if f"{when:%H:%M}" not in self.dialog().inner_text():
            raise UIError("після вибору часу не видно банера з часом публікації")

    def confirm_schedule(self, timeout=30):
        d = self.dialog()
        btn = d.locator('[role="button"]').filter(has_text=re.compile(
            "^(" + "|".join(SCHEDULE_BTN) + ")$"))
        self.submitted = True
        btn.last.click()
        editor = self.page.locator('[role="dialog"] [contenteditable="true"]').first
        for _ in range(int(timeout * 2)):
            self.page.wait_for_timeout(500)
            body = self.page.locator('[role="dialog"]').all_inner_texts()
            if any(re.search(r"Невозможно запланировать|Неможливо запланувати|Can.t schedule|Unable to schedule", t, re.I) for t in body):
                ok = _any_text(self.page, ["OK", "ОК", "Ок"])
                if ok.count():
                    ok.last.click()
                raise QueueFull("Threads: досягнуто ліміт відкладених постів")
            if editor.count() == 0:
                self.page.wait_for_timeout(1000)
                return
        raise UIError(f"вікно публікації не закрилося після «Запланировать» за {timeout} с")

    def scheduled_list(self, username=""):
        """Лише читає вікно «Черновики»: [(HH:MM, текст)] або None, якщо прочитати не вдалося."""
        try:
            self.open_home()
            self.open_composer()
            btn = self.dialog().locator(",".join(f'[aria-label="{l}"]' for l in DRAFTS))
            if btn.count() == 0:
                return None
            btn.first.click()
            _any_text(self.page.locator('[role="dialog"]').last, DRAFTS).first.wait_for(timeout=10000)
            self.page.wait_for_timeout(4000)
            found, seen = [], None
            for _ in range(12):
                dlg = self.page.locator('[role="dialog"]').last
                body = dlg.inner_text()
                found += [x for x in scheduled_items(body, username) if x not in found]
                if body == seen:
                    break
                seen = body
                box = dlg.bounding_box()
                if box:
                    self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                self.page.mouse.wheel(0, 2500)
                self.page.wait_for_timeout(1200)
            return found or None               # порожній або нерозпізнаний список нічого не доводить
        except Exception:
            return None
        finally:
            try:
                self.page.keyboard.press("Escape")
                self.open_home()
            except Exception:
                pass

    def is_scheduled(self, text, when, username=""):
        """True / False, або None, якщо перевірити не вдалося."""
        items = self.scheduled_list(username)
        if items is None:
            return None
        want, hm = _flat(text)[:60], f"{when:%H:%M}"
        return any(t == hm and want in b for t, b in items)

    def discard(self):
        try:
            self.page.keyboard.press("Escape")
            self.page.wait_for_timeout(300)
            c = self.dialog().locator('[role="button"]').filter(has=_any_text(self.page, CANCEL))
            if c.count():
                c.first.click()
                self.page.wait_for_timeout(500)
            dz = _any_text(self.page, DISCARD)
            if dz.count():
                dz.first.click()
        except Exception:
            pass

    # ---------- один пост ----------
    def schedule_post(self, text, when, expected_username="", dry=False, media=None,
                      topic="", location=""):
        """Повертає (тема, місце), які реально поставились."""
        self.submitted = False
        self.open_composer()
        if not self.current_username_ok(expected_username):
            self.discard()
            raise UIError(f"у браузері відкрито не той акаунт (очікував {expected_username})")
        self.type_text(text)
        self.attach_media(media or [])
        got_topic = self.set_topic(topic)
        got_loc = self.set_location(location)
        self.open_schedule_picker()
        self.pick_date(when)
        self.set_time(when)
        if dry:
            self.discard()
            return got_topic, got_loc
        self.confirm_schedule(confirm_timeout(media))
        return got_topic, got_loc
