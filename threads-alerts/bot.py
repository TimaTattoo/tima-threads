"""Бот у Telegram: показує теплі коментарі з чернетками, надсилає відповіді, запускає автовідповіді й чергу постів.

py bot.py                працювати постійно (так його запускає «3. Увімкнути сповіщення.bat»)
py bot.py --once         один раз перевірити коментарі й вийти
py bot.py --test         живий тест без публікації: набрати чернетку в Threads, нічого не надсилати
"""
import csv
import html
import os
import queue
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

import alerts
import brain
import publish
import telegram as tg
from alerts import HERE, ME, ROBOT, NeedsHuman, log
from bank import MAX_LEN, Bank
from store import Store, ago, now_iso

B_CHECK, B_WARM, B_AUTO, B_QUEUE, B_STATUS, B_CLAUDE, B_STOP = (
    "🔍 Перевірити зараз", "🔥 Теплі клієнти", "🤖 Автовідповіді", "📅 Заповнити чергу", "📊 Статус", "🧠 Складні для Claude", "⛔ Стоп")
MENU = {"keyboard": [[{"text": B_CHECK}, {"text": B_WARM}], [{"text": B_AUTO}, {"text": B_QUEUE}],
                     [{"text": B_STATUS}, {"text": B_CLAUDE}, {"text": B_STOP}]], "resize_keyboard": True, "is_persistent": True}
EVERY = 60 * 60               # перевірка коментарів, секунд
FIRST_HOURS = 72
CARDS = 10                    # стільки карток за раз
AUTO_RUN, AUTO_DAY = 10, 30   # автовідповідей за запуск і за добу
AUTO_HOURS = 48               # на старіші коментарі автоматично не відповідаємо
REPEAT_HOURS = 20             # той самий текст не раніше ніж через стільки годин
STALE = 180                   # натискання, що чекали довше (ноут спав), не виконуємо
BUSY_WAIT = 15 * 60
OPEN = ("new", "card")
FOR_CLAUDE, FROM_CLAUDE = "for_claude.txt", "from_claude.txt"
esc = html.escape


def own_posts():
    """Тексти наших тредів із бази софту: за ними видно, що коментар стоїть прямо під постом."""
    sys.path.insert(0, str(ROBOT))
    from robot.main import load
    acc = next(a for a in load()[1] if a.expected_username == ME)
    with open(acc.bank, encoding="utf-8-sig", newline="") as f:
        return {publish.key(r["text"]) for r in csv.DictReader(f) if len(publish.key(r["text"])) > 12}


def robot_command(*args):
    """Запускає софт черги окремим процесом. -> (код, текст)"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    p = subprocess.run([sys.executable, "-m", "robot.main", *args], cwd=str(ROBOT), env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60 * 60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p.returncode, p.stdout.decode("utf-8", "replace")


class Bot:
    def __init__(self, cfg, store=None, bank=None, reader=alerts.collect, publisher=publish.run, robot=robot_command,
                 posts=own_posts, folder=HERE, wait=30):
        self.cfg, self.s, self.bank = cfg, store or Store(folder), bank or Bank()
        self.reader, self.publisher, self.robot, self.posts = reader, publisher, robot, posts
        self.folder, self.wait = folder, wait
        self.jobs, self.stop, self.quit = queue.Queue(), threading.Event(), threading.Event()
        self.waiting, self.now = set(), ""
        self.seed()
        for it in self.s.d["items"].values():       # ноут вимкнувся посеред надсилання
            if it["status"] in ("sending", "queued"):
                it["status"] = "card" if it.get("msg") else "new"
        self.s.save()

    # ---------- дрібниці ----------
    def say(self, text, buttons=None, **kw):
        return tg.post(self.cfg, text, buttons, **kw)

    def seed(self):
        """Люди, яким уже відповідали раніше: їхні нові коментарі важливіші."""
        old = HERE.parent / "threads-replies" / "posted.json"
        if self.s.d["seeded"] or not old.exists():
            return
        import json
        for x in json.loads(old.read_text(encoding="utf-8")):
            if x["status"] == "posted":
                at = datetime.strptime(x["at"], "%Y-%m-%d %H:%M:%S").astimezone(timezone.utc).isoformat(timespec="seconds")
                self.s.d["talked"][x["user"].lower()] = {"at": at, "code": x["code"], "back": False}
                self.s.d["used"][x["text"]] = at
        self.s.d["seeded"] = True

    def add(self, kind, *args):
        """Ставить роботу в чергу; однакову двічі не ставить."""
        k = (kind, *args)
        with self.s.lock:
            if k in self.waiting:
                return False
            self.waiting.add(k)
        self.jobs.put(k)
        return True

    def draft(self, it, avoid=()):
        if not it.get("sit"):
            return None
        return self.bank.pick(it["sit"], it["lang"], self.s.d["used"], avoid)

    # ---------- картка ----------
    def card_text(self, it, tail=""):
        parts = [f"<b>{esc(it['cat'] or 'Коментар')}</b>", f"@{esc(it['user'])}:",
                 f"<blockquote>{esc(tg.short(it['comment'] or '📷 фото або відео без тексту', 900))}</blockquote>"]
        if it["parent"]:
            parts.append(f"<i>До: {esc(tg.short(' '.join(it['parent'].split()), 200))}</i>")
        if it.get("draft"):
            parts.append(f"\n✍️ <b>Відповідь:</b>\n{esc(it['draft'])}")
        elif it["status"] in OPEN:
            parts.append("\n✍️ Готової відповіді немає, натисни «Своя»")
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
        if it.get("sit") and len(self.bank.variants(it["sit"], it["lang"])) > 1:
            second.insert(0, {"text": "🔄 Інша", "callback_data": f"next:{c}"})
        return rows + [second, [{"text": "Відкрити в Threads", "url": it["url"]}]]

    def redraw(self, it, tail=""):
        if it.get("msg"):
            tg.edit(self.cfg, it["msg"], self.card_text(it, tail), self.card_buttons(it))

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
        n = 0
        for r in sorted(rows, key=alerts.when):
            code, user, text = r["code"], r["user"], r["comment"].strip()
            if user.lower() == ME:
                continue
            answered = "Вы уже ответили" in r["svgs"]
            it = self.s.item(code)
            if it:
                if answered and it["status"] in OPEN:
                    was = it["status"]
                    it["status"] = "answered"
                    if was == "card":
                        self.redraw(it, "☑️ Відповідь уже є в Threads")
                continue
            if alerts.when(r) < since:
                continue
            if text.lower() in ("вам ответили", "вам відповіли"):
                text = ""
            parent = alerts.parent_of(r)
            t = self.s.d["talked"].get(user.lower())
            at = alerts.when(r).isoformat(timespec="seconds")
            talk = bool(t and at > t["at"])
            if talk and not t["back"]:
                t["back"] = True
                self.s.event(t["code"], "replied_back", by=user)
            pk = publish.key(parent)
            direct = not talk and any(p in pk for p in posts)
            info = brain.analyse(text, parent, user, talk, direct)
            if talk and not text:                    # фото у відповідь, найчастіше ескіз
                info.update(cat=brain.TALK, why="надіслали фото", sit=None)
            it = {"code": code, "user": user, "url": r["url"], "time": at, "comment": text, "parent": parent, **info,
                  "auto": brain.can_auto(info, text, self.bank, direct), "status": "answered" if answered else "new", "msg": None, "draft": None}
            self.s.d["items"][code] = it
            n += not answered
        return n

    def check(self, manual=False):
        """-> True, якщо коментарі прочитано"""
        now = datetime.now(timezone.utc)
        last = self.s.d["last_ok"]
        since = now - timedelta(hours=FIRST_HOURS) if not last else max(
            datetime.fromisoformat(last) - timedelta(hours=3), now - timedelta(days=7))
        self.now = "читаю коментарі"
        rows = self.when_free(lambda: self.reader(since), manual)
        if rows is None:
            return False
        fresh = self.ingest(rows, self.posts(), since)
        self.s.d["last_ok"], self.s.d["warned"] = now.isoformat(), ""
        self.s.save()
        sent = self.flush()
        log(f"бот: прочитано {len(rows)}, нових {fresh}, карток {sent}")
        if manual and not sent:
            self.say(f"Перевірив: нових теплих коментарів немає. Простих, на які можна відповісти кнопкою «{B_AUTO}»: {len(self.auto_ready())}.")
        return True

    def when_free(self, fn, patient):
        """Чекає, поки софт звільнить браузер. fn повертає None/False, якщо зайнято."""
        end, told = time.time() + BUSY_WAIT, False
        while True:
            res = fn()
            if res is not None and res is not False:
                return res
            if not patient:
                log("бот: браузер зайнятий, спробую пізніше")
                return None
            if time.time() > end or self.stop.is_set() or self.quit.is_set():
                self.say("Браузер софту досі зайнятий, нічого не зроблено. Спробуй ще раз пізніше.")
                return None
            if not told:
                told = True
                self.say("Браузер зараз зайнятий софтом. Почекаю до 15 хвилин і продовжу.")
            self.stop.wait(self.wait)

    def warm(self):
        """Невідповіджені коментарі, які варто показати: найтепліші й найновіші першими."""
        its = [i for i in self.s.d["items"].values() if i["cat"] and i["status"] == "new"]
        return sorted(sorted(its, key=lambda i: i["time"], reverse=True), key=lambda i: brain.HEAT[i["cat"]])

    def flush(self, limit=CARDS):
        todo = self.warm()
        for it in todo[:limit]:
            it["draft"] = it.get("draft") or self.draft(it)
            self.send_card(it)
            time.sleep(self.cfg.get("pause", 1.1))
        if len(todo) > limit:
            self.say(f"Є ще {len(todo) - limit}.", [[{"text": "Показати ще", "callback_data": "more:"}]])
        return min(len(todo), limit)

    # ---------- надсилання ----------
    def start_job(self, job):
        it = self.s.item(job["code"])
        it["status"] = "sending"
        self.s.save()

    def finish_job(self, job, state, why, url):
        with self.s.lock:
            self._finish(job, state, why, url)

    def _finish(self, job, state, why, url):
        it = self.s.item(job["code"])
        it["reply_url"] = url
        if state == "posted":
            it["status"], it["sent_at"] = "sent", now_iso()
            self.s.d["used"][job["text"]] = it["sent_at"]
            self.s.d["talked"][it["user"].lower()] = {"at": it["sent_at"], "code": it["code"], "back": False}
            self.s.event(it["code"], "auto" if job["auto"] else "sent", text=job["text"], source=it.get("source", "база"))
            tail = "✅ Надіслано"
        elif state in ("already", "gone"):
            it["status"] = "answered" if state == "already" else "gone"
            tail = f"☑️ Не надсилав: {why}"
        elif state == "unverified":
            it["status"] = "check"
            tail = f"⚠️ {why}. Відкрий і перевір, сам повторювати не буду"
        else:
            it["status"] = "card" if it.get("msg") else "new"
            tail = f"⚠️ Не вийшло: {esc(why)}. Нічого не надіслано"
        if state != "posted":
            self.s.event(it["code"], "failed", state=state, why=why)
        self.s.save()
        job["result"] = state
        self.redraw(it, tail)

    def publish(self, jobs):
        """-> True, якщо браузер відкрився і роботу зроблено (хоч частково)"""
        res = self.when_free(lambda: self.publisher(jobs, self.stop, self.start_job, self.finish_job), True)
        return bool(res)

    def send_many(self, codes):
        jobs = []
        for c in codes:
            it = self.s.item(c)
            if it and it["status"] == "queued" and it.get("draft"):
                jobs.append({"code": c, "url": it["url"], "user": it["user"], "comment": it["comment"], "text": it["draft"], "auto": False})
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

    # ---------- автовідповіді ----------
    def auto_today(self):
        return sum(e["event"] == "auto" for e in self.s.events(ago(hours=24)))

    def auto_ready(self):
        old = ago(hours=AUTO_HOURS)
        its = [i for i in self.s.d["items"].values() if i["status"] == "new" and i["auto"] and i["time"] > old]
        return sorted(its, key=lambda i: i["time"], reverse=True)

    def auto_plan(self):
        if self.s.d["auto_block"] > now_iso():
            self.say("Автовідповіді на паузі добу, бо Threads показував попередження. Відповіді з карток працюють.")
            return
        if not self.refresh():
            return
        left = AUTO_DAY - self.auto_today()
        if left <= 0:
            self.say(f"Сьогодні вже {AUTO_DAY} автовідповідей, це денна межа. Далі завтра.")
            return
        plan, texts, users = [], [], set()
        for it in self.auto_ready():
            if len(plan) >= min(AUTO_RUN, left):
                break
            text = None if it["user"] in users else self.bank.pick(
                it["sit"], it["lang"], self.s.d["used"], texts, fresh_after=ago(hours=REPEAT_HOURS))
            if text:
                plan.append({"code": it["code"], "text": text})
                texts.append(text)
                users.add(it["user"])
        if not plan:
            self.say("Простих коментарів, на які можна відповісти автоматично, зараз немає.")
            return
        old = self.s.d["plan"]
        self.s.d["plan"] = p = {"id": str(int(time.time())), "at": now_iso(), "jobs": plan}
        if old and old.get("msg"):
            tg.edit(self.cfg, old["msg"], "Цей список застарів, дивись новий нижче.")
        p["msg"] = self.say(self.plan_text(p), self.plan_buttons(p))
        self.s.save()

    def refresh(self):
        """Оновити коментарі перед автовідповідями, щоб не відповісти двічі."""
        last = self.s.d["last_ok"]
        if last and last > (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat():
            return True
        self.say("Читаю свіжі коментарі, це до двох хвилин…")
        now = datetime.now(timezone.utc)
        since = now - timedelta(hours=FIRST_HOURS) if not last else datetime.fromisoformat(last) - timedelta(hours=3)
        rows = self.when_free(lambda: self.reader(since), True)
        if rows is None:
            return False
        self.ingest(rows, self.posts(), since)
        self.s.d["last_ok"] = now.isoformat()
        self.s.save()
        return True

    def plan_text(self, p):
        out = [f"🤖 <b>Автовідповіді: {len(p['jobs'])}</b>\nЗайві прибери кнопкою з номером. Без «Запустити» нічого не піде.\n"]
        for n, j in enumerate(p["jobs"], 1):
            it = self.s.item(j["code"])
            out.append(f"<b>{n}.</b> @{esc(it['user'])}: {esc(tg.short(' '.join(it['comment'].split()), 110))}\n→ {esc(j['text'])}\n")
        return "\n".join(out)

    def plan_buttons(self, p):
        nums = [{"text": f"✖ {n}", "callback_data": f"drop:{p['id']}:{j['code']}"} for n, j in enumerate(p["jobs"], 1)]
        return [[{"text": f"✅ Запустити ({len(p['jobs'])})", "callback_data": f"go:{p['id']}"}]] + \
               [nums[i:i + 5] for i in range(0, len(nums), 5)] + [[{"text": "Скасувати", "callback_data": f"no:{p['id']}"}]]

    def auto_run(self, pid):
        p = self.s.d["plan"]
        if not p or p["id"] != pid:
            return
        self.s.d["plan"] = None
        jobs = []
        for j in p["jobs"]:
            it = self.s.item(j["code"])
            if it and it["status"] == "new":
                it["draft"] = j["text"]
                jobs.append({"code": j["code"], "url": it["url"], "user": it["user"], "comment": it["comment"], "text": j["text"], "auto": True})
        self.s.save()
        self.now = f"автовідповіді: {len(jobs)}"
        tg.edit(self.cfg, p["msg"], f"🤖 Надсилаю {len(jobs)}, приблизно {max(1, round(len(jobs) * 50 / 60))} хв. «{B_STOP}» зупинить після поточної.")
        try:
            self.publish(jobs)
        finally:
            for j in jobs:
                it = self.s.item(j["code"])
                if it["status"] == "sending":
                    it["status"] = "new"
                if it["status"] == "new":
                    it["draft"] = None
            self.s.save()
            ok = [j for j in jobs if j.get("result") == "posted"]
            lines = [f"🤖 Надіслано {len(ok)} з {len(jobs)}."]
            lines += [f"• <a href=\"{esc(self.s.item(j['code'])['reply_url'])}\">@{esc(j['user'])}</a>: {esc(j['text'])}" for j in ok]
            bad = [j for j in jobs if j.get("result") == "unverified"]
            lines += [f"⚠️ @{esc(j['user'])}: перевір сам, чи є відповідь: {esc(j['url'])}" for j in bad]
            tg.edit(self.cfg, p["msg"], "\n".join(lines))

    # ---------- решта кнопок ----------
    def warm_list(self):
        hot = [i for i in self.s.d["items"].values() if i["cat"] in (brain.CLIENT, brain.TALK, brain.OFFER) and i["time"] > ago(days=14)]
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
            lines.append(f"{mark[i['status']]} <a href=\"{esc(i['url'])}\">@{esc(i['user'])}</a>: {esc(tg.short(' '.join(i['comment'].split()), 90)) or '📷'}")
        self.say("\n".join(lines))
        self.flush()

    def status(self):
        ev = self.s.events(ago(days=7))
        sent = [e for e in ev if e["event"] in ("sent", "auto")]
        back = sum(e["event"] == "replied_back" for e in ev)
        try:
            queue_text = self.robot("status")[1].strip()
        except Exception as e:
            queue_text = f"не вдалося прочитати ({type(e).__name__})"
        last = self.s.d["last_ok"]
        last = datetime.fromisoformat(last).astimezone().strftime("%d.%m %H:%M") if last else "ще не було"
        text = (f"📊 <b>Статус</b>\nКоментарі прочитано: {last}\nТеплих чекає: {sum(i['cat'] is not None and i['status'] in OPEN for i in self.s.d['items'].values())}"
                f"\nГотові до автовідповіді: {len(self.auto_ready())}\nЗа 7 днів надіслано: {len(sent)} (з них авто {sum(e['event'] == 'auto' for e in sent)})"
                f"\nЛюди відписали назад: {back}\n\n📅 <b>Черга постів</b>\n{esc(queue_text)}")
        if self.bank.error:
            text += f"\n\n⚠️ У базі відповідей помилка, працює попередня версія: {esc(self.bank.error)}"
        self.say(text)

    def fill_queue(self, name):
        self.now = "заповнюю чергу постів"
        self.say("📅 Запустив софт. Це може тривати до 15 хвилин, напишу, коли закінчить.")
        code, out = self.robot("run", *([name] if name else []))
        lines = [re.sub(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ", "", x) for x in out.splitlines() if re.match(r"\d{4}-\d\d-\d\d ", x)]
        added = sum("] + " in x for x in lines)
        rest = [x for x in lines if "] + " not in x][-8:]
        self.say(f"📅 {'Готово' if code == 0 else '⚠️ Софт завершився з помилкою'}. Додано постів: {added}\n" + esc("\n".join(rest))[:3000])

    def claude_export(self):
        """Стислий файл лише з тим, що потрібно для відповіді: без посилань і службових даних."""
        its = [i for i in self.s.d["items"].values() if i["status"] in OPEN and not i.get("draft") and i["comment"]
               and i["time"] > ago(days=4) and i["why"] not in ("схоже на рекламу або збір", "лише емодзі") and not i["auto"]
               and not (i["cat"] and i.get("sit"))]
        one = lambda t, n: tg.short(" ".join(t.split()), n)
        text = "".join(f"{i['code']} | {i['lang']} | {one(i['parent'], 160)} | {one(i['comment'], 500)}\n" for i in sorted(its, key=lambda i: i["time"]))
        (self.folder / FOR_CLAUDE).write_text("код | мова | до чого | коментар\n" + text, encoding="utf-8")
        self.say(f"🧠 Без готової відповіді: {len(its)}. Список уже у файлі. Напиши Claude в чаті «напиши відповіді на складні», "
                 "і чернетки прийдуть сюди картками." if its else "🧠 Складних без відповіді зараз немає.")

    def claude_import(self):
        f = self.folder / FROM_CLAUDE
        if not f.exists() or f.stat().st_mtime == self.s.d["drafts_mtime"]:
            return
        self.s.d["drafts_mtime"] = f.stat().st_mtime
        n = 0
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            code, _, text = line.partition(" | ")
            it, text = self.s.item(code.strip()), text.strip()
            if it and it["status"] in OPEN and 0 < len(text) <= MAX_LEN:
                it.update(draft=text, source="claude", cat=it["cat"] or "🧠 Чернетка від Claude")
                if it.get("msg"):
                    self.retire(it, "Нова чернетка нижче")
                self.send_card(it)
                n += 1
                time.sleep(self.cfg.get("pause", 1.1))
        self.s.save()
        log(f"бот: чернеток від Claude {n}")

    def retire(self, it, why):
        """Стара картка лишається без кнопок."""
        tg.edit(self.cfg, it["msg"], self.card_text(it, why), [])

    # ---------- натискання ----------
    def on_message(self, m):
        if time.time() - m["date"] > STALE:
            if m.get("text") in (B_CHECK, B_AUTO, B_QUEUE):
                self.say("Ноут був офлайн, тому це натискання я не виконав. Натисни ще раз.")
            return
        text = (m.get("text") or "").strip()
        ref = str((m.get("reply_to_message") or {}).get("message_id", ""))
        simple = {B_CHECK: "check", B_WARM: "warm", B_AUTO: "autoplan", B_STATUS: "status", B_CLAUDE: "claude"}
        if text in simple:
            if self.add(simple[text]) and self.now:
                self.say(f"Прийняв. Зараз {self.now}, потім візьмусь за це.")
            elif text == B_CHECK:
                self.say("Дивлюся…")
        elif text == B_QUEUE:
            self.say("Яку чергу заповнити?", [[{"text": "Tima Tattoo", "callback_data": "fill:Tima Tattoo"},
                                              {"text": "Urban", "callback_data": "fill:Urban Street Club"}],
                                             [{"text": "Обидві", "callback_data": "fill:"}]])
        elif text == B_STOP:
            self.stop.set()
            self.say("⛔ Зупиняю відповіді після поточної. Заповнення черги постів не перериваю." if self.now else "Зараз нічого не запущено.")
            if not self.now:
                self.stop.clear()
        elif ref:
            code = self.s.d["prompts"].get(ref) or next((c for c, i in self.s.d["items"].items() if str(i.get("msg")) == ref), None)
            self.own_text(self.s.item(code) if code else None, text)
        else:
            self.say("Я на звʼязку. Кнопки внизу 👇", reply_markup=MENU)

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

    def on_button(self, q, stale):
        act, _, arg = q["data"].partition(":")
        toast = ""
        it = self.s.item(arg) if act in ("send", "next", "own", "skip") else None
        if stale and act in ("send", "go", "fill"):
            toast = "Ноут був офлайн. Натисни ще раз"
        elif act in ("send", "next", "own", "skip") and (not it or it["status"] not in OPEN):
            toast = "Цей коментар уже опрацьовано"
        elif act == "send":
            it["status"] = "queued"
            self.redraw(it, "⏳ Надсилаю…")
            self.add("send", arg)
        elif act == "next":
            shown = it.setdefault("shown", [])
            shown.append(it["draft"])
            new = self.draft(it, shown)
            if not new:                              # показали всі, починаємо коло
                it["shown"] = [it["draft"]]
                new = self.draft(it, it["shown"])
            it.update(draft=new or it["draft"], source="база")
            self.redraw(it)
        elif act == "own":
            mid = self.say(f"Напиши відповідь для @{esc(it['user'])}:", reply_markup={"force_reply": True, "input_field_placeholder": "Твоя відповідь"})
            self.s.d["prompts"][str(mid)] = arg
        elif act == "skip":
            it["status"] = "skipped"
            self.s.event(arg, "skipped", text=it.get("draft"))
            self.redraw(it, "⏭ Пропущено")
        elif act == "more":
            self.add("more")
        elif act == "fill":
            toast = "Запускаю" if self.add("fill", arg) else "Уже в роботі"
        elif act in ("go", "no", "drop"):
            pid, _, code = arg.partition(":")
            p = self.s.d["plan"]
            if not p or p["id"] != pid or p["at"] < ago(hours=3):
                toast = f"Список застарів, натисни «{B_AUTO}»"
            elif act == "go":
                toast = "Поїхали" if self.add("auto", pid) else "Уже в роботі"
            else:
                p["jobs"] = [] if act == "no" else [j for j in p["jobs"] if j["code"] != code]
                if act == "drop":
                    self.s.item(code)["auto"] = False
                if p["jobs"]:
                    tg.edit(self.cfg, p["msg"], self.plan_text(p), self.plan_buttons(p))
                else:
                    self.s.d["plan"] = None
                    tg.edit(self.cfg, p["msg"], "Скасовано, нічого не надіслано.")
        self.s.save()
        try:
            tg.call(self.cfg["token"], "answerCallbackQuery", callback_query_id=q["id"], text=toast)
        except tg.TelegramError:
            pass                                     # Telegram не приймає відповідь на дуже старе натискання

    def on_update(self, u, stale):
        chat = self.cfg["chat_id"]
        if "message" in u:
            m = u["message"]
            if m["chat"]["id"] == chat and m["chat"]["type"] == "private":
                self.on_message(m)
        elif "callback_query" in u:
            q = u["callback_query"]
            if q["from"]["id"] == chat and q.get("data"):
                self.on_button(q, stale)

    # ---------- цикли ----------
    def do(self, job):
        kind, *args = job
        if kind == "check":
            self.check(manual=True)
        elif kind == "hourly":
            self.check()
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
        elif kind == "autoplan":
            self.auto_plan()
        elif kind == "auto":
            self.auto_run(args[0])
        elif kind == "fill":
            self.fill_queue(args[0])
        else:
            {"warm": self.warm_list, "status": self.status, "claude": self.claude_export, "more": self.flush,
             "drafts": self.claude_import}[kind]()

    def work_one(self, job):
        self.waiting.discard(job)
        self.stop.clear()
        self.now = "працюю"
        try:
            self.do(job)
        except NeedsHuman as e:
            self.trouble(job, str(e))
        except tg.TelegramError as e:
            log(f"бот: {e}")
        except Exception as e:
            log(f"бот: помилка в {job[0]}: {type(e).__name__}: {str(e)[:300]}")
            if job[0] != "hourly":
                self.quietly(f"⚠️ Не вийшло: {esc(type(e).__name__)}. Подробиці в log.txt, покажи його Claude.")
        finally:
            self.now = ""

    def quietly(self, text):
        try:
            self.say(text)
        except tg.TelegramError as e:
            log(f"бот: {e}")

    def trouble(self, job, why):
        log(f"бот: СТОП: {why}")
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

    def tick(self):
        """Щохвилинні дрібниці: перевірка щогодини, зміни в базі, чернетки від Claude."""
        self.bank.refresh()
        f = self.folder / FROM_CLAUDE
        if f.exists() and f.stat().st_mtime != self.s.d["drafts_mtime"]:
            self.add("drafts")
        if time.time() - self.s.d["last_check"] > EVERY and alerts.allowed_now(datetime.now().time()):
            self.s.d["last_check"] = time.time()
            self.add("hourly")

    def loop(self):
        threading.Thread(target=self.worker, daemon=True).start()
        last, down = 0, False
        self.quietly("Бот увімкнено.") if not self.s.d["last_check"] else None
        try:
            self.say("Кнопки внизу 👇", reply_markup=MENU, disable_notification=True)
        except tg.TelegramError as e:
            log(f"бот: {e}")
        while not self.quit.is_set():
            try:
                self.tick()
                ups = tg.call(self.cfg["token"], "getUpdates", offset=self.s.d["offset"], timeout=25,
                              allowed_updates=["message", "callback_query"])
            except tg.TelegramError as e:
                if not down:
                    log(f"бот: {e}")
                down = True
                time.sleep(10)
                continue
            down, stale = False, time.time() - last > STALE
            last = time.time()
            for u in ups:
                self.s.d["offset"] = u["update_id"] + 1
                self.s.save()                        # спершу запамʼятати: після збою натискання не повториться
                try:
                    with self.s.lock:
                        self.on_update(u, stale)
                except Exception as e:
                    log(f"бот: помилка в кнопці: {type(e).__name__}: {str(e)[:300]}")


def live_test(bot):
    """Справжній браузер і справжня сторінка, але без натискання «надіслати»."""
    print("1. Telegram:", "@" + tg.call(bot.cfg["token"], "getMe")["username"])
    print("2. База відповідей:", bot.bank.error or f"{sum(len(v[x]) for v in bot.bank.data.values() for x in ('uk', 'pl', 'ru'))} відповідей")
    now = datetime.now(timezone.utc)
    rows = bot.reader(now - timedelta(hours=48))
    if rows is None:
        print("Браузер зайнятий софтом. Спробуй за кілька хвилин.")
        return 1
    print("3. Коментарі прочитано:", len(rows))
    free = [r for r in rows if r["user"].lower() != ME and "Вы уже ответили" not in r["svgs"] and brain.words(r["comment"])
            and r["comment"].strip().lower() != "вам ответили"]
    if not free:
        print("Немає коментаря без відповіді, на якому перевірити поле. Решта працює.")
        return 0
    result = []
    r = max(free, key=alerts.when)
    job = {"code": r["code"], "url": r["url"], "user": r["user"], "comment": r["comment"], "text": "Перевірка, це не буде надіслано 🖤"}
    ok = bot.publisher([job], threading.Event(), lambda j: None, lambda j, *res: result.append(res), dry=True)
    if not ok:
        print("Браузер зайнятий софтом. Спробуй за кілька хвилин.")
        return 1
    print(f"4. Поле відповіді для @{r['user']}:", result[0][1])
    print("\nУСЕ ПРАЦЮЄ. Можна вмикати бота." if result[0][0] == "dry" else "\nЩОСЬ НЕ ТАК. Зроби скриншот цього вікна й скинь Claude.")
    return 0 if result[0][0] == "dry" else 1


def main():
    sys.path.insert(0, str(ROBOT))
    from robot.main import acquire_lock
    mine = acquire_lock(HERE / "bot.lock")
    if mine is None:
        if sys.stdout:
            print(f"Бот уже працює. Користуйся кнопками в Telegram, наприклад «{B_CHECK}».")
        return 0
    try:
        bot = Bot(tg.settings())
        if "--test" in sys.argv:
            return live_test(bot)
        if "--once" in sys.argv:
            bot.work_one(("check",))
            return 0
        log("бот: старт")
        bot.loop()
        return 0
    finally:
        mine.close()


if __name__ == "__main__":
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except (tg.TelegramError, NeedsHuman) as e:
        log(f"бот: {e}")
        sys.exit(1)
    except Exception as e:
        log(f"бот: помилка: {type(e).__name__}: {str(e)[:300]}")
        sys.exit(1)
