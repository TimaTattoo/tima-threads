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
NEXT_MONTH = ["Следующий месяц", "Наступний місяць", "Next month"]
MONTHS = [
    ["январ", "січ", "january"], ["феврал", "лют", "february"], ["март", "берез", "march"],
    ["апрел", "квіт", "april"], ["мая", "май", "трав", "may"], ["июн", "черв", "june"],
    ["июл", "лип", "july"], ["август", "серп", "august"], ["сентябр", "верес", "september"],
    ["октябр", "жовт", "october"], ["ноябр", "листопад", "november"], ["декабр", "груд", "december"],
]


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

    def confirm_schedule(self):
        d = self.dialog()
        btn = d.locator('[role="button"]').filter(has_text=re.compile(
            "^(" + "|".join(SCHEDULE_BTN) + ")$"))
        btn.last.click()
        editor = self.page.locator('[role="dialog"] [contenteditable="true"]').first
        for _ in range(30):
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
        raise UIError("вікно публікації не закрилося після «Запланировать»")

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
    def schedule_post(self, text, when, expected_username="", dry=False, media=None):
        self.open_composer()
        if not self.current_username_ok(expected_username):
            self.discard()
            raise UIError(f"у браузері відкрито не той акаунт (очікував {expected_username})")
        self.type_text(text)
        self.attach_media(media or [])
        self.open_schedule_picker()
        self.pick_date(when)
        self.set_time(when)
        if dry:
            self.discard()
            return
        self.confirm_schedule()
