"""Бот у Telegram для одного акаунта Threads.

py bot.py tima           працювати постійно (так його запускає «3. Запустити бота.bat»)
py bot.py tima --test    живий тест без публікації: набрати чернетку, знайти кнопку підписки, нічого не натискати
"""
import csv
import html
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import account
import ai
import brain
import publish
import reading
import telegram as tg
from account import ROBOT
from bank import MAX_LEN, NAME as BANK_FILE, Bank
from reading import NeedsHuman
from store import Store, ago, now_iso
from triggers import NAME as TRIGGER_FILE, Triggers

B_CHECK, B_WARM, B_AUTO, B_QUEUE, B_STATUS, B_WAIT, B_STOP = (
    "🔍 Перевірити зараз", "🔥 Теплі клієнти", "🤖 Автоматика", "📅 Черга тредів", "📊 Статус", "🤍 Чекають на тебе", "⛔ Стоп")
MENU = {"keyboard": [[{"text": B_CHECK}, {"text": B_WARM}], [{"text": B_AUTO}, {"text": B_QUEUE}],
                     [{"text": B_STATUS}, {"text": B_WAIT}], [{"text": B_STOP}]], "resize_keyboard": True, "is_persistent": True}
EVERY = 60 * 60               # перевірка коментарів, секунд
AGAIN = 6 * 60                # браузер був зайнятий: спробувати ще через стільки
FIRST_HOURS = 72
CARDS = 10                    # стільки карток за раз
AUTO_HOURS = 48               # на старіші коментарі сам не відповідає
FOLLOW_HOURS = 72
REPEAT_HOURS = 20             # той самий текст не раніше ніж через стільки годин
PER_USER = 2                  # автовідповідей одній людині за добу
LATE = 12 * 3600              # натискання, старіші за це, не виконуємо
BUSY_WAIT = 15 * 60
OPEN = ("new", "card")
QUEUES = (("Tima Tattoo", "Tima Tattoo"), ("Urban", "Urban Street Club"))
FOR_CLAUDE, FROM_CLAUDE = "for_claude.txt", "from_claude.txt"
esc = html.escape
one_line = lambda t, n: tg.short(" ".join((t or "").split()), n)


def own_posts(acc):
    """Тексти наших тредів із бази софту: за ними видно, що коментар стоїть прямо під постом."""
    prof = reading.robot_account(acc)[1]
    with open(prof.bank, encoding="utf-8-sig", newline="") as f:
        return {publish.key(r["text"]) for r in csv.DictReader(f) if len(publish.key(r["text"])) > 12}


def robot_command(*args):
    """Запускає софт черги окремим процесом. -> (код, текст)"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    p = subprocess.run([sys.executable, "-m", "robot.main", *args], cwd=str(ROBOT), env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60 * 60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p.returncode, p.stdout.decode("utf-8", "replace")


class Bot:
    def __init__(self, acc, cfg, store=None, reader=reading.collect, publisher=publish.run, robot=robot_command,
                 posts=own_posts, writer=ai.write, wait=30):
        self.acc, self.cfg, self.s = acc, cfg, store or Store(acc.folder)
        self.bank, self.trig = Bank(acc.file(BANK_FILE)), Triggers(acc.file(TRIGGER_FILE))
        self.reader, self.publisher, self.robot, self.posts, self.writer = reader, publisher, robot, posts, writer
        self.wait, self.log = wait, acc.log
        self.jobs, self.stop, self.quit = queue.Queue(), threading.Event(), threading.Event()
        self.waiting, self.now, self.retry_at = set(), "", 0
        who = defaultdict(set)
        for it in self.s.d["items"].values():
            who[publish.key(it["parent"])].add(it["user"].lower())
        for it in self.s.d["items"].values():
            if it["status"] in ("sending", "queued"):       # ноут вимкнувся посеред надсилання
                it["status"] = "card" if it.get("msg") else "new"
            if "route" not in it:                           # коментар з попередньої версії бота
                post = bool(it["parent"]) and len(who[publish.key(it["parent"])]) > 1
                self.judge(it, not post and it["user"].lower() in self.s.d["talked"], post)
                if it["status"] == "card":
                    it["route"] = "card"
        self.s.save()

    # ---------- дрібниці ----------
    def say(self, text, buttons=None, **kw):
        return tg.post(self.cfg, text, buttons, **kw)

    def quietly(self, text, buttons=None, **kw):
        try:
            return self.say(text, buttons, **kw)
        except tg.TelegramError as e:
            self.log(f"бот: {e}")

    def change(self, msg, text, buttons=None):
        """Змінює повідомлення. Збій звʼязку не має зупиняти саму роботу."""
        try:
            tg.edit(self.cfg, msg, text, buttons)
        except tg.TelegramError as e:
            self.log(f"бот: повідомлення не оновилось: {e}")

    def add(self, kind, *args):
        """Ставить роботу в чергу; однакову двічі не ставить."""
        k = (kind, *args)
        with self.s.lock:
            if k in self.waiting:
                return False
            self.waiting.add(k)
        self.jobs.put(k)
        return True

    # ---------- розбір ----------
    def judge(self, it, talk, direct):
        trigs = self.trig.find(it["comment"])
        it.update(brain.analyse(self.acc, it["comment"], it["parent"], trigs, talk, direct, it["user"]), talk=talk, direct=direct)

    def template(self, it):
        return brain.template_ok(it, self.bank)

    def ai_ok(self):
        return ai.ready() and self.s.d["ai_block"] < now_iso() and self.today("ai") < self.acc.ai_day

    def today(self, what, user=None):
        return sum(e["event"] == what and (user is None or (e["user"] or "").lower() == user.lower()) for e in self.s.events(ago(hours=24)))

    def generate(self, it, auto=False):
        """Відповідь від Claude або None. Кожен виклик рахується в денну межу."""
        if not self.ai_ok():
            return None
        t = self.s.d["talked"].get(it["user"].lower()) or {}
        prev = self.s.item(t.get("code") or "") if it.get("talk") else None
        before = f"людина написала «{one_line(prev['comment'], 300)}», ми відповіли «{one_line(prev.get('draft'), 300)}»" if prev and prev is not it else ""
        try:
            text, use, why = self.writer(self.acc, it["lang"], it["comment"], it["parent"], self.samples(it["lang"]), before, auto)
        except ai.AIError as e:
            self.log(f"Claude: {e}")
            self.s.d["ai_block"] = (datetime.now(timezone.utc) + timedelta(hours=12 if e.fatal else 1)).isoformat(timespec="seconds")
            if e.fatal:
                self.quietly(f"⚠️ {esc(str(e))}. Поки що працюю з готовою базою.")
            return None
        self.s.event(it["code"], "ai", text=text, why=why, **use)
        if not text:
            it["ai_no"] = why
        return text

    def samples(self, lang):
        """Приклади тону: спершу те, що власник писав сам, потім із бази."""
        mine = [e["text"] for e in self.s.events(ago(days=30)) if e["event"] == "sent" and e.get("source") == "своя" and e.get("lang") == lang][-6:]
        pool = [t for s in self.bank.data.values() for t in s[lang]]
        return mine + pool[::max(1, len(pool) // (12 - len(mine)))][:12 - len(mine)]

    def draft(self, it, avoid=()):
        if it["human"] or not it.get("sit"):
            return None
        return self.bank.pick(it["sit"], it["lang"], self.s.d["used"], avoid)

    def prepare(self, it):
        """Чернетка для картки: складне пише Claude, просте береться з бази."""
        if it.get("draft") or it["human"]:
            return
        hard = len(it["trig"]) >= 2 or it["long"] or it["talk"] or not it["sit"]
        if hard:
            text = self.generate(it)
            if text:
                it.update(draft=text, source="claude")
                return
        it.update(draft=self.draft(it), source="база")

    # ---------- картка ----------
    def follow_note(self, it):
        f = self.s.d["follows"].get(it["user"].lower())
        if not f:
            return ""
        return {"done": "➕ Підписався", "already": "➕ Підписка вже була", "fail": "➕ Підписатися не вийшло"}.get(
            f["state"], "➕ Підпишусь при наступній перевірці" if self.s.d["follow_on"] else "➕ Автопідписка вимкнена")

    def card_text(self, it, tail=""):
        parts = [f"<b>{esc(it['cat'] or 'Коментар')}</b>", f"@{esc(it['user'])}:",
                 f"<blockquote>{esc(tg.short(it['comment'] or '📷 фото або відео без тексту', 900))}</blockquote>"]
        if it["parent"]:
            parts.append(f"<i>До: {esc(one_line(it['parent'], 200))}</i>")
        if it.get("draft"):
            parts.append(f"\n✍️ <b>Відповідь{' (Claude)' if it.get('source') == 'claude' else ''}:</b>\n{esc(it['draft'])}")
        elif it["status"] in OPEN:
            parts.append("\n✍️ Делікатна тема, напиши сам: «Своя»" if it["human"] else "\n✍️ Готової відповіді немає, натисни «Своя»")
        note = self.follow_note(it)
        if note:
            parts.append(note)
        if tail:
            parts.append(f"\n{tail}")
        return "\n".join(parts)

    def card_buttons(self, it):
        c, rows = it["code"], []
        if it["status"] not in OPEN:
            return [[{"text": "Відкрити в Threads", "url": it.get("reply_url") or it["url"]}]]
        if it.get("draft"):
            rows.append([{"text": "✅ Надіслати", "callback_data": f"send:{c}"}])
        second = [{"text": "✏️ Своя", "callback_data": f"own:{c}"}, {"text": "⏭ Пропустити", "callback_data": f"skip:{c}"}]
        if not it["human"] and it.get("sit") and len(self.bank.variants(it["sit"], it["lang"])) > 1:
            second.insert(0, {"text": "🔄 Інша", "callback_data": f"next:{c}"})
        rows.append(second)
        last = [{"text": "Відкрити в Threads", "url": it["url"]}]
        if ai.ready() and not it["human"] and it["comment"]:
            last.insert(0, {"text": "🧠 Напиши через Claude", "callback_data": f"gen:{c}"})
        return rows + [last]

    def redraw(self, it, tail=""):
        if it.get("msg"):
            self.change(it["msg"], self.card_text(it, tail), self.card_buttons(it))

    def send_card(self, it):
        it["msg"] = self.say(self.card_text(it), self.card_buttons(it))      # помилка тут = картка піде наступного разу
        it["status"] = "card"
        self.s.save()

    # ---------- читання ----------
    def ingest(self, rows, posts, since):
        """Розкладає нові коментарі. -> скільки нових"""
        with self.s.lock:
            return self._ingest(rows, posts, since)

    def _ingest(self, rows, posts, since):
        n, who = 0, defaultdict(set)
        parents = {r["code"]: reading.parent_of(r) for r in rows}
        for r in rows:                               # під один текст пишуть різні люди = це пост, а не розмова
            who[publish.key(parents[r["code"]])].add(r["user"].lower())
        for i in self.s.d["items"].values():
            who[publish.key(i["parent"])].add(i["user"].lower())
        for r in sorted(rows, key=reading.when):
            code, user, text = r["code"], r["user"], r["comment"].strip()
            if user.lower() in self.acc.own:
                continue
            done = reading.answered(r)
            it = self.s.item(code)
            if it:
                if done and it["status"] in OPEN:
                    was = it["status"]
                    it["status"] = "answered"
                    if was == "card":
                        self.redraw(it, "☑️ Відповідь уже є в Threads")
                continue
            if reading.when(r) < since:
                continue
            if text.lower() in ("вам ответили", "вам відповіли"):
                text = ""
            parent, t = parents[code], self.s.d["talked"].get(user.lower())
            at = reading.when(r).astimezone(timezone.utc).isoformat(timespec="seconds")
            talk = bool(t and at > t["at"])
            if talk and not t["back"]:
                t["back"] = True
                self.s.event(t["code"], "replied_back", user=user)
            pk = publish.key(parent)
            post = bool(pk) and (any(p in pk for p in posts) or len(who[pk]) > 1)
            it = {"code": code, "user": user, "url": r["url"], "time": at, "comment": text, "parent": parent, "status": "new", "msg": None, "draft": None}
            self.judge(it, talk and not post, post)
            if it["route"] == "ignore":
                it["status"] = "ignored"
            if done:
                it["status"] = "answered"
            self.s.d["items"][code] = it
            if it["route"] == "card" and user.lower() not in self.s.d["follows"]:
                self.s.d["follows"][user.lower()] = {"user": user, "code": code, "url": r["url"], "at": at, "state": "todo"}
            n += not done
        return n

    def read(self, patient):
        """-> скільки нових коментарів або None, якщо браузер зайнятий"""
        now, last = datetime.now(timezone.utc), self.s.d["last_ok"]
        since = now - timedelta(hours=FIRST_HOURS) if not last else max(
            datetime.fromisoformat(last) - timedelta(hours=3), now - timedelta(days=7))
        self.now = "читаю коментарі"
        rows = self.when_free(lambda: self.reader(self.acc, since), patient)
        if rows is None:
            return None
        fresh = self.ingest(rows, self.posts(self.acc), since)
        self.s.d["last_ok"], self.s.d["warned"] = now.isoformat(), ""
        self.s.save()
        self.log(f"бот: прочитано {len(rows)}, нових {fresh}")
        return fresh

    def check(self, manual=False):
        if self.read(manual) is None:
            self.retry_at = time.time() + AGAIN
            return
        sent = self.flush()
        done = self.automate(manual)
        if manual and not sent and not done:
            left = "" if self.s.d["auto_on"] else f"\nБез тригерів чекає {len(self.auto_ready())}, автовідповіді зараз вимкнені («{B_AUTO}»)."
            self.say("Перевірив: нових коментарів зі словами-тригерами немає." + left)

    def when_free(self, fn, patient):
        """Чекає, поки софт звільнить браузер. fn повертає None/False, якщо зайнято."""
        end, told = time.time() + BUSY_WAIT, False
        while True:
            res = fn()
            if res is not None and res is not False:
                return res
            if not patient:
                self.log("бот: браузер зайнятий, спробую за кілька хвилин")
                return None
            if time.time() > end or self.stop.is_set() or self.quit.is_set():
                self.quietly("Браузер досі зайнятий, нічого не зроблено. Спробуй ще раз пізніше.")
                return None
            if not told:
                told = True
                self.quietly("Браузер зараз зайнятий іншою роботою. Почекаю до 15 хвилин і продовжу.")
            self.stop.wait(self.wait)

    def by_route(self, route):
        its = [i for i in self.s.d["items"].values() if i["route"] == route and i["status"] == "new"]
        return sorted(its, key=lambda i: i["time"], reverse=True)

    def flush(self, limit=CARDS):
        """Картки лише для коментарів із тригерами. Спершу ті, де тригерів більше."""
        return self.cards(sorted(self.by_route("card"), key=lambda i: -len(i["trig"])), limit, "more:")

    def cards(self, todo, limit, more):
        for it in todo[:limit]:
            self.prepare(it)
            self.send_card(it)
            time.sleep(self.cfg.get("pause", 1.1))
        if len(todo) > limit:
            self.say(f"Є ще {len(todo) - limit}.", [[{"text": "Показати ще", "callback_data": more}]])
        return min(len(todo), limit)

    # ---------- надсилання ----------
    def start_job(self, job):
        if job["kind"] == "reply":
            self.s.item(job["code"])["status"] = "sending"
            self.s.save()

    def finish_job(self, job, state, why, url):
        with self.s.lock:
            job["result"] = state
            (self._followed if job["kind"] == "follow" else self._finish)(job, state, why, url)
            self.s.save()

    def _followed(self, job, state, why, url):
        f = self.s.d["follows"][job["user"].lower()]
        f["tries"] = f.get("tries", 0) + 1
        f["state"] = {"followed": "done", "already": "already"}.get(state, "todo" if state == "error" and f["tries"] < 3 else "fail")
        self.s.event(job["code"], "follow" if state == "followed" else "follow_other", user=job["user"], state=state, why=why)
        it = self.s.item(job["code"])
        if it and it["status"] == "card":
            self.redraw(it)

    def _finish(self, job, state, why, url):
        it = self.s.item(job["code"])
        it["reply_url"] = url
        if state == "posted":
            it["status"], it["sent_at"], it["draft"] = "sent", now_iso(), job["text"]
            self.s.d["used"][job["text"]] = it["sent_at"]
            self.s.d["talked"][it["user"].lower()] = {"at": it["sent_at"], "code": it["code"], "back": False}
            self.s.event(it["code"], "auto" if job["auto"] else "sent", text=job["text"], source=it.get("source", "база"))
            tail = "✅ Надіслано"
        elif state in ("already", "gone"):
            it["status"] = "answered" if state == "already" else "gone"
            tail = f"☑️ Не надсилав: {why}"
        elif state == "unverified":
            it["status"] = "check"
            tail = f"⚠️ {esc(why)}. Відкрий і перевір, сам повторювати не буду"
        else:
            it["status"], it["fails"] = "card" if it.get("msg") else "new", it.get("fails", 0) + 1
            tail = f"⚠️ Не вийшло: {esc(why)}. Нічого не надіслано"
        if state != "posted":
            self.s.event(it["code"], "failed", state=state, why=why)
        self.redraw(it, tail)

    def publish(self, jobs, patient=True):
        """-> True, якщо браузер відкрився і роботу зроблено (хоч частково)"""
        return bool(self.when_free(lambda: self.publisher(self.acc, jobs, self.stop, self.start_job, self.finish_job), patient))

    def reply_job(self, it, text, auto):
        return {"kind": "reply", "code": it["code"], "url": it["url"], "user": it["user"], "comment": it["comment"], "text": text, "auto": auto}

    def send_many(self, codes):
        jobs = [self.reply_job(it, it["draft"], False) for it in map(self.s.item, codes) if it and it["status"] == "queued" and it.get("draft")]
        self.now = f"надсилаю відповіді: {len(jobs)}"
        try:
            if jobs:
                self.publish(jobs)
        finally:
            for j in jobs:                           # не дійшли (стоп, зайнято, попередження): кнопки повертаються
                it = self.s.item(j["code"])
                if it["status"] in ("queued", "sending"):
                    it["status"] = "card"
                    self.redraw(it, "Не надіслано, можна натиснути ще раз")
            self.s.save()

    # ---------- автоматика ----------
    def auto_ready(self):
        old = ago(hours=AUTO_HOURS)
        return [i for i in self.by_route("auto") if i["time"] > old and i.get("fails", 0) < 2 and not i.get("ai_no")
                and (self.template(i) or ai.ready() and not i["human"])]

    def follow_ready(self):
        old = ago(hours=FOLLOW_HOURS)
        return [dict(f, kind="follow") for f in self.s.d["follows"].values() if f["state"] == "todo" and f["at"] > old]

    def auto_jobs(self):
        """Що зробити зараз: відповіді без тригерів, потім підписки. Межі рахуються за добу."""
        jobs, texts, users = [], [], set()
        blocked = self.s.d["auto_block"] > now_iso()
        if self.s.d["auto_on"] and not blocked:
            room = min(self.acc.auto_run, self.acc.auto_day - self.today("auto"))
            for it in self.auto_ready():
                if len(jobs) >= room or self.stop.is_set():
                    break
                if it["user"].lower() in users or self.today("auto", it["user"]) >= PER_USER:
                    continue
                text, src = None, "база"
                if self.template(it):
                    text = self.bank.pick(it["sit"], it["lang"], self.s.d["used"], texts, fresh_after=ago(hours=REPEAT_HOURS))
                if not text:
                    text, src = self.generate(it, auto=True), "claude"
                if text:
                    it["source"] = src
                    jobs.append(self.reply_job(it, text, True))
                    texts.append(text)
                    users.add(it["user"].lower())
        if self.s.d["follow_on"] and not blocked:
            room = min(self.acc.follow_run, self.acc.follow_day - self.today("follow"))
            jobs += self.follow_ready()[:max(0, room)]
        self.s.save()
        return jobs

    def automate(self, manual=False):
        """-> скільки дій виконано"""
        if not (self.s.d["auto_on"] or self.s.d["follow_on"]):
            return 0
        jobs = self.auto_jobs()
        if not jobs:
            return 0
        self.now = f"автоматика: {len(jobs)}"
        try:
            self.publish(jobs, manual)
        finally:
            for j in jobs:
                it = self.s.item(j["code"])
                if j["kind"] == "reply" and it["status"] == "sending":
                    it["status"] = "new"
            self.s.save()
            self.report(jobs)
        return sum("result" in j for j in jobs)

    def report(self, jobs):
        ok = [j for j in jobs if j.get("result") == "posted"]
        fol = [j for j in jobs if j.get("result") == "followed"]
        bad = [j for j in jobs if j.get("result") == "unverified" and j["kind"] == "reply"]
        if not (ok or fol or bad):
            return
        lines = [f"🤖 Відповів сам: {len(ok)}"] if ok else []
        for j in ok:
            it = self.s.item(j["code"])
            lines.append(f"• <a href=\"{esc(it['reply_url'])}\">@{esc(j['user'])}</a>: {esc(one_line(j['comment'], 70))}\n   → {esc(one_line(j['text'], 200))}")
        if fol:
            lines.append("➕ Підписався: " + ", ".join(f"@{esc(j['user'])}" for j in fol))
        lines += [f"⚠️ @{esc(j['user'])}: перевір сам, чи є відповідь: {esc(j['url'])}" for j in bad]
        self.quietly("\n".join(lines), disable_notification=True)

    def panel_text(self):
        d = self.s.d
        on = lambda x: "✅ увімкнено" if x else "⛔ вимкнено"
        paused = "\n⏸ Пауза добу: Threads показував попередження." if d["auto_block"] > now_iso() else ""
        brainy = "✅ підключено" if ai.ready() else "не підключено, складні коментарі без тригерів чекають на тебе"
        return (f"🤖 <b>Автоматика, {esc(self.acc.name)}</b>\n\nАвтовідповіді без тригерів: {on(d['auto_on'])}\n"
                f"За добу {self.today('auto')} з {self.acc.auto_day}, готові зараз: {len(self.auto_ready())}\n\n"
                f"Підписка на людей із тригерами: {on(d['follow_on'])}\nЗа добу {self.today('follow')} з {self.acc.follow_day}, у черзі: {len(self.follow_ready())}\n\n"
                f"Claude для складного: {brainy}{paused}\n\nКоментарі з тригерами завжди чекають твого підтвердження.")

    def panel_buttons(self):
        d = self.s.d
        return [[{"text": ("⛔ Вимкнути" if d["auto_on"] else "✅ Увімкнути") + " автовідповіді", "callback_data": "auto:" + ("0" if d["auto_on"] else "1")}],
                [{"text": ("⛔ Вимкнути" if d["follow_on"] else "✅ Увімкнути") + " підписку", "callback_data": "follow:" + ("0" if d["follow_on"] else "1")}],
                [{"text": "▶️ Запустити зараз", "callback_data": "run:"}]]

    def run_now(self):
        if not (self.s.d["auto_on"] or self.s.d["follow_on"]):
            self.say("Спершу увімкни автовідповіді або підписку кнопкою вище.")
            return
        if self.s.d["auto_block"] > now_iso():
            self.say("Автоматика на паузі добу, бо Threads показував попередження. Відповіді з карток працюють.")
            return
        self.say("Читаю свіжі коментарі й працюю. Напишу, коли закінчу.")
        if self.read(True) is None:
            return
        cards = self.flush()
        if not self.automate(True) and not cards:
            self.say("Зараз немає на що відповідати.")

    # ---------- решта кнопок ----------
    def warm_list(self):
        hot = [i for i in self.s.d["items"].values() if i["route"] == "card" and i["time"] > ago(days=14)]
        hot.sort(key=lambda i: i["time"], reverse=True)
        seen, out = set(), []
        for i in hot:
            if i["user"] not in seen:
                seen.add(i["user"])
                out.append(i)
        if not out:
            self.say(f"Поки порожньо. Натисни «{B_CHECK}».")
            return
        mark = {"new": "🔴 чекає", "card": "🔴 чекає", "queued": "⏳ у черзі", "sending": "⏳ надсилається", "sent": "✅ відповів", "answered": "✅ відповів",
                "skipped": "⏭ пропущено", "check": "⚠️ перевір", "gone": "видалено"}
        out.sort(key=lambda i: i["status"] not in OPEN)
        lines = [f"🔥 <b>Теплі за 14 днів: {len(out)}</b>\n"]
        for i in out[:15]:
            fol = "➕" if self.s.d["follows"].get(i["user"].lower(), {}).get("state") in ("done", "already") else ""
            lines.append(f"{mark.get(i['status'], i['status'])} <a href=\"{esc(i['url'])}\">@{esc(i['user'])}</a>{fol}: {esc(one_line(i['comment'], 90)) or '📷'}")
        self.say("\n".join(lines))
        self.flush()

    def hold_list(self):
        """Те, на що бот сам не відповідає: делікатне, негатив, фото, а без Claude ще й складне."""
        fresh = ago(days=4)
        ready = {i["code"] for i in self.auto_ready()}
        return [i for i in self.by_route("wait") + self.by_route("auto") if i["time"] > fresh and i["code"] not in ready]

    def wait_list(self):
        todo = self.hold_list()
        if not todo:
            self.say("🤍 Усе розібрано, на тебе нічого не чекає.")
            return
        plain = [i for i in todo if not i["human"]]
        self.cards(todo, CARDS, "morewait:")
        if plain and not ai.ready():
            self.say(f"Для {len(plain)} із них може написати Claude у чаті.", [[{"text": "🧠 Скласти список для Claude", "callback_data": "export:"}]])

    def status(self):
        ev = self.s.events(ago(days=7))
        n = lambda *w: sum(e["event"] in w for e in ev)
        usd = sum(e.get("usd", 0) for e in ev if e["event"] == "ai")
        try:
            queue_text = self.robot("status")[1].strip()
        except Exception as e:
            queue_text = f"не вдалося прочитати ({type(e).__name__})"
        last = self.s.d["last_ok"]
        last = datetime.fromisoformat(last).astimezone().strftime("%d.%m %H:%M") if last else "ще не було"
        cards = sum(i["route"] == "card" and i["status"] in OPEN for i in self.s.d["items"].values())
        on = lambda x: "увімк." if x else "вимк."
        text = (f"📊 <b>{esc(self.acc.name)}</b>\nКоментарі прочитано: {last}\nЗ тригерами чекає: {cards}\nНа тебе чекає іншого: {len(self.hold_list())}\n"
                f"Автовідповіді {on(self.s.d['auto_on'])}, підписка {on(self.s.d['follow_on'])}\n\n<b>За 7 днів</b>\nПідтверджених відповідей: {n('sent')}\n"
                f"Автовідповідей: {n('auto')}\nПідписок: {n('follow')}\nЛюди відписали назад: {n('replied_back')}\nClaude: {n('ai')} звернень, ${usd:.3f}\n\n"
                f"📅 <b>Черга тредів</b>\n{esc(queue_text)}")
        for what, err in ((BANK_FILE, self.bank.error), (TRIGGER_FILE, self.trig.error)):
            if err:
                text += f"\n\n⚠️ {what}: {esc(err)}. Працює попередня версія."
        self.say(text)

    def fill_queue(self, name):
        self.now = "заповнюю чергу тредів"
        self.say(f"📅 Заповнюю: {esc(name or 'обидва канали')}. Це може тривати до 15 хвилин, напишу, коли закінчу.")
        end = time.time() + BUSY_WAIT
        while True:
            code, out = self.robot("run", *([name] if name else []))
            busy = "робот уже працює" in out
            if not busy or time.time() > end or self.stop.is_set() or self.quit.is_set():
                break
            self.stop.wait(self.wait)                # другий бот зараз тримає браузер
        if busy:
            self.say("📅 Браузер зайнятий іншою роботою, чергу не чіпав. Спробуй ще раз за кілька хвилин.")
            return
        lines = [re.sub(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ", "", x) for x in out.splitlines() if re.match(r"\d{4}-\d\d-\d\d ", x)]
        added = sum("] + " in x for x in lines)
        rest = [x for x in lines if "] + " not in x][-8:]
        self.say(f"📅 {'Готово' if code == 0 else '⚠️ Софт завершився з помилкою'}. Додано тредів: {added}\n" + esc("\n".join(rest)[:3000]))

    def claude_export(self):
        """Стислий файл для чату з Claude: без посилань і службових даних."""
        its = [i for i in self.s.d["items"].values() if i["route"] in ("auto", "card") and i["status"] in OPEN and not i.get("draft") and i["comment"]
               and i["time"] > ago(days=4) and not i["human"]]
        text = "".join(f"{i['code']} | {i['lang']} | {one_line(i['parent'], 160)} | {one_line(i['comment'], 500)}\n" for i in sorted(its, key=lambda i: i["time"]))
        self.acc.file(FOR_CLAUDE).write_text("код | мова | до чого | коментар\n" + text, encoding="utf-8")
        self.say(f"🧠 У списку {len(its)}. Напиши Claude в чаті «напиши відповіді на складні для {self.acc.key}», і чернетки прийдуть сюди картками."
                 if its else "🧠 Складних без відповіді зараз немає.")

    def claude_import(self):
        f = self.acc.file(FROM_CLAUDE)
        if not f.exists() or f.stat().st_mtime == self.s.d["drafts_mtime"]:
            return
        self.s.d["drafts_mtime"] = f.stat().st_mtime
        n = 0
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            code, _, text = line.partition(" | ")
            it, text = self.s.item(code.strip()), text.strip()
            if it and it["status"] in OPEN and 0 < len(text) <= MAX_LEN:
                if it.get("msg"):
                    self.retire(it, "Нова чернетка нижче")
                it.update(draft=text, source="claude")
                self.send_card(it)
                n += 1
                time.sleep(self.cfg.get("pause", 1.1))
        self.s.save()
        self.log(f"бот: чернеток від Claude {n}")

    def make_draft(self, code):
        """Кнопка «Напиши через Claude» на картці."""
        it = self.s.item(code)
        if not it or it["status"] not in OPEN:
            return
        text = self.generate(it)
        if text:
            it.update(draft=text, source="claude")
            self.redraw(it)
        else:
            self.redraw(it, "🧠 Claude не дав відповіді: " + esc(it.get("ai_no") or "немає звʼязку або вичерпано денну межу"))
        self.s.save()

    def retire(self, it, why):
        """Стара картка лишається без кнопок."""
        self.change(it["msg"], self.card_text(it, why), [])

    # ---------- натискання ----------
    def on_message(self, m):
        if time.time() - m["date"] > LATE:
            return
        text = (m.get("text") or "").strip()
        ref = str((m.get("reply_to_message") or {}).get("message_id", ""))
        simple = {B_CHECK: "check", B_WARM: "warm", B_STATUS: "status", B_WAIT: "wait"}
        if text in simple:
            busy = self.now
            if self.add(simple[text]) and busy:
                self.say(f"Прийняв. Зараз {esc(busy)}, потім візьмусь за це.")
            elif text == B_CHECK:
                self.say("Дивлюся…")
        elif text == B_AUTO:
            self.say(self.panel_text(), self.panel_buttons())
        elif text == B_QUEUE:
            self.say("Яку чергу заповнити?", [[{"text": t, "callback_data": "fill:" + n} for t, n in QUEUES], [{"text": "Обидві", "callback_data": "fill:"}]])
        elif text == B_STOP:
            if self.now:
                self.stop.set()
            self.say(f"⛔ Зупиняю після поточної дії. Заповнення черги, якщо воно йде, доробить своє. Щоб бот більше не відповідав сам, вимкни це в «{B_AUTO}»."
                     if self.now else f"Зараз нічого не запущено. Автовідповіді вимикаються в «{B_AUTO}».")
        elif ref:
            code = self.s.d["prompts"].get(ref) or next((c for c, i in self.s.d["items"].items() if str(i.get("msg")) == ref), None)
            self.own_text(self.s.item(code) if code else None, text)
        else:
            self.say(f"Я на звʼязку, акаунт {esc(self.acc.name)}. Кнопки внизу 👇", reply_markup=MENU)

    def own_text(self, it, text):
        if not it or it["status"] not in OPEN:
            self.say("На цей коментар уже є відповідь або він застарів.")
        elif not text or len(text) > MAX_LEN:
            self.say(f"Потрібен текст до {MAX_LEN} символів" + (f", а тут {len(text)}." if text else "."))
        else:
            if it.get("msg"):
                self.retire(it, "Твій варіант нижче")
            it.update(draft=text, source="своя")
            self.send_card(it)

    def on_button(self, q):
        act, _, arg = q["data"].partition(":")
        toast = ""
        it = self.s.item(arg) if act in ("send", "next", "own", "skip", "gen") else None
        if act in ("send", "next", "own", "skip", "gen") and (not it or it["status"] not in OPEN):
            toast = "Цей коментар уже опрацьовано"
        elif act == "send":
            if it.get("draft"):
                it["status"] = "queued"
                self.add("send", arg)                # спершу в роботу, потім косметика: збій звʼязку не губить натискання
                self.redraw(it, "⏳ Надсилаю…")
        elif act == "next":
            shown = it.setdefault("shown", [])
            shown.append(it.get("draft"))
            new = self.draft(it, shown)
            if not new:                              # показали всі, починаємо коло
                it["shown"] = [it.get("draft")]
                new = self.draft(it, it["shown"])
            if new:
                it.update(draft=new, source="база")
            self.redraw(it)
        elif act == "gen":
            toast = "Пишу, кілька секунд" if self.add("gen", arg) else "Уже пишу"
        elif act == "own":
            mid = self.say(f"Напиши відповідь для @{esc(it['user'])}:", reply_markup={"force_reply": True, "input_field_placeholder": "Твоя відповідь"})
            self.s.d["prompts"][str(mid)] = arg
        elif act == "skip":
            it["status"] = "skipped"
            self.s.event(arg, "skipped", text=it.get("draft"))
            self.redraw(it, "⏭ Пропущено")
        elif act in ("auto", "follow") and arg in ("0", "1"):
            self.s.d[act + "_on"] = arg == "1"
            self.log(f"бот: {'автовідповіді' if act == 'auto' else 'підписка'} {'увімкнено' if arg == '1' else 'вимкнено'}")
            toast = "Увімкнено" if arg == "1" else "Вимкнено"
            self.change(q["message"]["message_id"], self.panel_text(), self.panel_buttons())
        elif act == "run":
            toast = "Поїхали" if self.add("run") else "Уже в роботі"
        elif act == "more":
            self.add("more")
        elif act == "morewait":
            self.add("wait")
        elif act == "export":
            self.add("export")
        elif act == "fill":
            toast = "Запускаю" if self.add("fill", arg) else "Уже в роботі"
        elif act in ("go", "no", "drop"):
            toast = f"Тепер це в кнопці «{B_AUTO}»"
        self.s.save()
        try:
            tg.call(self.cfg["token"], "answerCallbackQuery", callback_query_id=q["id"], text=toast)
        except tg.TelegramError:
            pass                                     # Telegram не приймає відповідь на дуже старе натискання

    def on_update(self, u):
        chat = self.cfg["chat_id"]
        if "message" in u:
            m = u["message"]
            if m["chat"]["id"] == chat and m["chat"]["type"] == "private":
                self.on_message(m)
        elif "callback_query" in u:
            q = u["callback_query"]
            if q["from"]["id"] == chat and q.get("data"):
                self.on_button(q)

    # ---------- цикли ----------
    def do(self, job):
        kind, *args = job
        if kind == "check":
            self.check(manual=True)
        elif kind == "send":
            codes = [args[0]]
            with self.s.lock:                        # усе, що натиснули поспіль, іде одним запуском браузера
                rest = []
                while not self.jobs.empty():
                    j = self.jobs.get_nowait()
                    if j[0] == "send":
                        codes.append(j[1])
                        self.waiting.discard(j)
                    else:
                        rest.append(j)
                for j in rest:
                    self.jobs.put(j)
            self.send_many(codes)
        elif kind == "fill":
            self.fill_queue(args[0])
        elif kind == "gen":
            self.make_draft(args[0])
        else:
            {"hourly": self.check, "run": self.run_now, "warm": self.warm_list, "wait": self.wait_list, "status": self.status, "export": self.claude_export,
             "more": self.flush, "drafts": self.claude_import}[kind]()

    def work_one(self, job):
        self.waiting.discard(job)
        self.stop.clear()
        self.now = "працюю"
        try:
            with reading.robot().keep_awake():
                self.do(job)
        except NeedsHuman as e:
            self.trouble(job, str(e))
        except tg.TelegramError as e:
            self.log(f"бот: {e}")
        except Exception as e:
            self.log(f"бот: помилка в {job[0]}: {type(e).__name__}: {str(e)[:300]}")
            if job[0] != "hourly":
                self.quietly(f"⚠️ Не вийшло: {esc(type(e).__name__)}. Подробиці в log.txt, покажи його Claude.")
        finally:
            self.now = ""

    def trouble(self, job, why):
        self.log(f"бот: СТОП: {why}")
        if "попередження" in why:
            self.s.d["auto_block"] = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(timespec="seconds")
        today = f"{datetime.now():%Y-%m-%d}"
        if job[0] != "hourly" or self.s.d["warned"] != today:
            self.s.d["warned"] = today
            self.quietly(f"⚠️ {esc(why)}. Я зупинився. Відкрий Threads і подивись, що там.")
        self.s.save()

    def worker(self):
        while not self.quit.is_set():
            try:
                job = self.jobs.get(timeout=1)
            except queue.Empty:
                continue
            self.work_one(job)

    def due(self, t):
        """Чи час для щогодинної перевірки: у кожного бота своя хвилина, щоб не чекати одне одного."""
        if not reading.allowed_now(t.time()):
            return False
        if self.retry_at:
            return time.time() >= self.retry_at
        slot = t.replace(minute=self.acc.minute, second=0, microsecond=0)
        slot -= timedelta(hours=t < slot)
        return self.s.d["last_check"] < slot.timestamp()

    def tick(self):
        """Щохвилинні дрібниці: перевірка щогодини, зміни у файлах, чернетки від Claude."""
        self.bank.refresh()
        self.trig.refresh()
        f = self.acc.file(FROM_CLAUDE)
        if f.exists() and f.stat().st_mtime != self.s.d["drafts_mtime"]:
            self.add("drafts")
        if self.due(datetime.now()):
            self.s.d["last_check"], self.retry_at = time.time(), 0
            self.add("hourly")

    def hello(self):
        """Після першого запуску нової версії пояснює, що вимкнено."""
        self.quietly("Кнопки внизу 👇", reply_markup=MENU, disable_notification=True)
        if self.s.d["hello"] < 2 and self.quietly(self.panel_text(), self.panel_buttons()):
            self.s.d["hello"] = 2
            self.s.save()

    def loop(self):
        threading.Thread(target=self.worker, daemon=True).start()
        self.hello()
        down = 0
        while not self.quit.is_set():
            try:
                self.tick()
                ups = tg.call(self.cfg["token"], "getUpdates", offset=self.s.d["offset"], timeout=25, allowed_updates=["message", "callback_query"])
            except tg.TelegramError as e:
                down += 1
                if down == 5:                        # поодинокі обриви не засмічують журнал
                    self.log(f"бот: {e}")
                self.quit.wait(min(30, 2 * down))
                continue
            down = 0
            for u in ups:
                self.s.d["offset"] = u["update_id"] + 1
                self.s.save()                        # спершу запамʼятати: після збою натискання не повториться
                try:
                    with self.s.lock:
                        self.on_update(u)
                except Exception as e:
                    self.log(f"бот: помилка в кнопці: {type(e).__name__}: {str(e)[:300]}")


def live_test(bot):
    """Справжній браузер і справжня сторінка, але без натискання «надіслати» чи «підписатися»."""
    acc = bot.acc
    langs = bot.acc.langs
    print(f"АКАУНТ: {acc.name} (@{acc.me})")
    print("1. Telegram:", "@" + tg.call(bot.cfg["token"], "getMe")["username"])
    print("2. База відповідей:", bot.bank.error or f"{sum(len(v[x]) for v in bot.bank.data.values() for x in langs)} відповідей, мови: {', '.join(langs)}")
    print("3. Слова-тригери:", bot.trig.error or len(bot.trig.yes))
    print("4. Claude:", "ключ є" if ai.ready() else "не підключено (не обовʼязково)")
    rows = bot.reader(acc, datetime.now(timezone.utc) - timedelta(hours=72))
    if rows is None:
        print("Браузер зайнятий софтом. Спробуй за кілька хвилин.")
        return 1
    print("5. Вхід у Threads правильний, коментарів прочитано:", len(rows))
    free = [r for r in rows if r["user"].lower() not in acc.own and not reading.answered(r) and brain.words(r["comment"])
            and r["comment"].strip().lower() not in ("вам ответили", "вам відповіли")]
    if not free:
        print("Немає коментаря без відповіді, на якому перевірити поле. Решта працює.")
        return 0
    result = []
    plain = [r for r in free if "http" not in r["comment"] and "@" not in r["comment"]]
    r = max(plain or free, key=reading.when)         # звичайний текст, а не посилання чи згадка
    job = {"code": r["code"], "url": r["url"], "user": r["user"], "comment": r["comment"], "text": "Перевірка, це не буде надіслано 🖤"}
    ok = bot.publisher(acc, [dict(job, kind="reply"), dict(job, kind="follow")], threading.Event(), lambda j: None, lambda j, *res: result.append(res), dry=True)
    if not ok:
        print("Браузер зайнятий софтом. Спробуй за кілька хвилин.")
        return 1
    print(f"6. Поле відповіді для @{r['user']}:", result[0][1])
    print(f"7. Підписка на @{r['user']}:", result[1][1] if len(result) > 1 else "не перевірено")
    good = result[0][0] == "dry" and len(result) > 1 and result[1][0] in ("dry", "already")
    print("\nУСЕ ПРАЦЮЄ. Можна вмикати бота." if good else "\nЩОСЬ НЕ ТАК. Зроби скриншот цього вікна й скинь Claude.")
    return 0 if good else 1


def main(argv):
    acc = account.load(argv[0] if argv else "")
    test = "--test" in argv
    account.bring_old(acc, ["telegram.json"])
    cfg = tg.settings(acc)
    lockfile = reading.robot().acquire_lock
    mine = lockfile(acc.file("bot.lock"))
    if mine is None:
        if sys.stdout:
            print(f"Бот {acc.name} уже працює. Якщо треба тест, спершу запусти «Зупинити бота.bat».")
        return 0
    old = None
    try:
        if test:
            with tempfile.TemporaryDirectory() as d:
                return live_test(Bot(acc, cfg, Store(d)))
        if acc.old and (acc.folder / acc.old).resolve().exists():       # попередня версія не має працювати одночасно
            old = lockfile((acc.folder / acc.old).resolve() / "bot.lock")
            if old is None:
                acc.log("бот: стара версія ще працює, запусти «3. Запустити бота.bat»")
                return 1
            moved = account.bring_old(acc, ["bot_state.json", "history.jsonl"])
            if moved:
                acc.log("бот: перенесено з попередньої версії: " + ", ".join(moved))
        acc.log("бот: старт")
        Bot(acc, cfg).loop()
        return 0
    finally:
        mine.close()
        if old:
            old.close()


if __name__ == "__main__":
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    key = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:
        try:
            account.load(key).log(f"бот: {type(e).__name__}: {str(e)[:300]}")
        except Exception:
            pass
        sys.exit(1)
