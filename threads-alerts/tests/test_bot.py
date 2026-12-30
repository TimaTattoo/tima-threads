"""Бот без інтернету й без браузера: Telegram, читання й публікація підмінені."""
import json
import re
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import alerts
import bank
import bot
import brain
import publish
import rules
import telegram as tg
from store import Store, ago

POST = "Кава чи енергетик?"
TATTOO_POST = "Яке тату ти б набив?"


def row(code, comment, user=None, hours=1.0, parent=POST, svgs=()):
    t = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
    user = user or "u_" + code
    return {"user": user, "code": code, "url": f"https://www.threads.com/@{user}/post/{code}", "time": t, "comment": comment,
            "row": f"{user}\n1 ч.\n1 час назад\n{parent}\n{comment}\n3", "svgs": list(svgs)}


class BankFile(unittest.TestCase):
    def setUp(self):
        self.b = bank.Bank()

    def test_file_is_valid_and_complete(self):
        self.assertEqual(self.b.error, "")
        used = {s for s, _ in brain.SECTIONS} | {s for s, *_ in brain.TOPICS} | {s for s, _ in brain.SIMPLE} | {
            "місце", "мотив", "колега", "свій майстер", "коротка відповідь"}
        self.assertEqual(used, set(self.b.data))
        seen = set()
        for name, sec in self.b.data.items():
            for lang in ("uk", "pl", "ru"):
                self.assertGreaterEqual(len(sec[lang]), 2, name)
                for t in sec[lang]:
                    self.assertFalse(t in seen, t)
                    seen.add(t)

    def test_language_and_gender(self):
        for name, sec in self.b.data.items():
            for t in sec["uk"]:
                self.assertNotRegex(t.lower(), r"[ыэъё]", t)
            for t in sec["ru"]:
                self.assertNotRegex(t.lower(), r"[іїєґ]", t)
            for t in sec["pl"]:
                self.assertNotRegex(t.lower(), r"[а-яіїє]|łeś\b|łaś\b", t)
            for t in sum((sec[x] for x in ("uk", "pl", "ru")), []):
                self.assertNotRegex(t, r"—|–", t)

    def test_only_simple_sections_are_automatic(self):
        for s in ("ціна", "запис", "біль", "догляд", "ідея", "дірект", "гроші", "розіграш", "місце"):
            self.assertFalse(self.b.is_auto(s))

    def test_pick_rotates(self):
        used, n = {}, len(self.b.variants("згода", "uk"))
        got = []
        for i in range(n):
            t = self.b.pick("згода", "uk", used)
            used[t] = f"2026-12-30T10:00:{i:02}"
            got.append(t)
        self.assertEqual(len(set(got)), n)
        self.assertIsNone(self.b.pick("згода", "uk", used, fresh_after="2026-12-30T09:00:00"))

    def test_broken_edit_keeps_old_version(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory())) / "b.txt"
        d.write_text("## а [авто]\nУКР\n- раз\n", encoding="utf-8")
        b = bank.Bank(d)
        time.sleep(0.02)
        d.write_text("## а\nУКР\n- два\n", encoding="utf-8")
        b.mtime = None
        b.refresh()
        self.assertEqual(b.variants("а", "uk"), ["раз"])
        self.assertIn("рядок 1", b.error)


class Brain(unittest.TestCase):
    def test_real_comments(self):
        for text, parent, cat, sit, lang in [
            ("Скільки коштує рукав?", "", rules.CLIENT, "ціна", "uk"),
            ("В якому стилі працюєте?)", "", rules.EXPERT, "стиль", "uk"),
            ("Z jakiego miasta?", TATTOO_POST, rules.QUESTION, "місто", "pl"),
            ("Вайб присутній, гроші-ні🥲", TATTOO_POST, rules.CLIENT, "гроші", "uk"),
            ("Рукав в стилі чікано", TATTOO_POST, rules.CLIENT, "рукав", "uk"),
            ("Череп", "Череп, роза, змея или надпись? Какое тату?", rules.TATTOO_TALK, "мотив", "ru"),
            ("Знаю!", "Хто знає, що наб'є, пиши «знаю»", rules.CLIENT, "хоче", "uk"),
            ("А я все Боюсь", "Сколько лет ты хочешь тату?", rules.CLIENT, "біль", "ru"),
            ("Згодна 👌🏼", POST, None, "згода", "uk"),
            ("Зелений чай", POST, None, "кава", "uk"),
        ]:
            i = brain.analyse(text, parent)
            self.assertEqual((i["sit"], i["lang"]), (sit, lang), text)
            self.assertEqual(i["cat"], cat, text)

    def test_delicate_gets_no_template(self):
        for t in ("Тату рідної людинки, якої вже немає в цьому світі", "Я весь год болею сильно, все деньги на лечение",
                  "Я з інвалідністю і привʼязаний до аптек"):
            i = brain.analyse(t, TATTOO_POST, direct=True)
            self.assertEqual((i["cat"], i["sit"]), (rules.DELICATE, None), t)

    def test_auto_is_narrow(self):
        b = bank.Bank()
        def auto(t, parent=POST, direct=True):
            return brain.can_auto(brain.analyse(t, parent, direct=direct), t, b, direct)
        self.assertTrue(auto("Зелений чай"))
        self.assertTrue(auto("Згодна"))
        for t in ("Скільки коштує рукав?", "Круто, а де ви?", "Ти бот?", "це спам", "Клас, глянь https://x.example", "хочу тату",
                  "Мастер на час: сантехника, электрика", "😂😂", "Мій тато помер", "@friend", "Как это работает", "Где именно"):
            self.assertFalse(auto(t), t)
        self.assertFalse(auto("Згодна", direct=False))
        for t in ("Гном", "Морду колишньому 😉"):
            self.assertFalse(auto(t, "Що б ти набив, якби точно знав, що не пошкодуєш?"), t)
        self.assertFalse(auto("Было бы славно", "Кто-то получит от меня тату. Почему не ты?"))


class Flow(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.calls, self.rows, self.pub, self.states, self.busy, self.boom = [], [], [], {}, 0, None
        for p in (mock.patch.object(tg, "call", self.tg_call), mock.patch.object(alerts, "LOG", self.dir / "l.txt"),
                  mock.patch.object(bot, "HERE", self.dir / "x")):
            self.enterContext(p)
        self.b = self.make()

    def make(self):
        return bot.Bot({"token": "T", "chat_id": 1, "pause": 0}, Store(self.dir), reader=lambda since: self.rows,
                       publisher=self.publisher, robot=self.robot, posts=lambda: {publish.key(POST), publish.key(TATTOO_POST)},
                       folder=self.dir, wait=0)

    def tg_call(self, token, method, **p):
        self.calls.append((method, p))
        return {"message_id": len(self.calls)}

    def robot(self, *a):
        self.robot_args = a
        return 0, "2026-12-30 10:00:00 [Tima Tattoo] + N1 (точний час) на 31.12\n2026-12-30 10:00:01 [Tima Tattoo] додано 1"

    def publisher(self, jobs, stop, start, done):
        if self.busy:
            self.busy -= 1
            return False
        for j in jobs:
            if stop.is_set():
                break
            start(j)
            if self.boom:
                done(j, "error", str(self.boom), "")
                raise self.boom
            self.pub.append((j["user"], j["text"]))
            done(j, *self.states.get(j["code"], ("posted", "", "https://www.threads.com/@_tima.tattoo_/post/R" + j["code"])))
        return True

    def run_all(self):
        while not self.b.jobs.empty():
            self.b.work_one(self.b.jobs.get_nowait())

    def press(self, data, stale=False, user=1):
        self.b.on_update({"callback_query": {"id": "q", "from": {"id": user}, "data": data}}, stale)
        self.run_all()

    def type(self, text, reply=None, age=0, chat=1):
        m = {"chat": {"id": chat, "type": "private"}, "date": time.time() - age, "text": text}
        if reply:
            m["reply_to_message"] = {"message_id": reply}
        self.b.on_update({"message": m}, False)
        self.run_all()

    def texts(self, method="sendMessage"):
        return [p["text"] for m, p in self.calls if m == method]

    def test_warm_card_then_send(self):
        self.rows = [row("a", "Скільки коштує <b>рукав</b>?"), row("b", "Зелений чай"), row("c", "Скільки коштує?", svgs=["Вы уже ответили"])]
        self.type(bot.B_CHECK)
        cards = [t for t in self.texts() if "u_a" in t]
        self.assertEqual(len(cards), 1)
        self.assertIn("&lt;b&gt;", cards[0])
        self.assertFalse(any("u_b" in t or "u_c" in t for t in self.texts()))
        self.assertEqual(self.pub, [])
        draft = self.b.s.item("a")["draft"]
        self.press("send:a")
        self.press("send:a")
        self.assertEqual(self.pub, [("u_a", draft)])
        self.assertEqual(self.b.s.item("a")["status"], "sent")
        self.assertIn("Надіслано", self.texts("editMessageText")[-1])
        self.type(bot.B_CHECK)
        self.assertEqual(len([t for t in self.texts() if "u_a" in t]), 1)

    def test_next_cycles_and_own_text(self):
        self.rows = [row("a", "Скільки коштує рукав?")]
        self.type(bot.B_CHECK)
        n, seen = len(self.b.bank.variants("ціна", "uk")), {self.b.s.item("a")["draft"]}
        for _ in range(n - 1):
            self.press("next:a")
            seen.add(self.b.s.item("a")["draft"])
        self.assertEqual(len(seen), n)
        self.press("next:a")
        self.assertIn(self.b.s.item("a")["draft"], seen)
        self.press("own:a")
        prompt = int(next(iter(self.b.s.d["prompts"])))
        self.type("мій текст", reply=prompt)
        self.assertEqual(self.pub, [])
        self.press("send:a")
        self.assertEqual(self.pub, [("u_a", "мій текст")])

    def test_auto_needs_two_presses_and_skips_warm(self):
        self.rows = [row("a", "Скільки коштує рукав?"), row("b", "Зелений чай"), row("c", "Згодна"), row("d", "Кава", hours=60), row("e", "Так", user="u_b")]
        self.type(bot.B_AUTO)
        self.assertEqual(self.pub, [])
        p = self.b.s.d["plan"]
        self.assertEqual(len({self.b.s.item(j["code"])["user"] for j in p["jobs"]}), 2)
        self.press(f"drop:{p['id']}:c")
        self.press(f"go:{p['id']}")
        self.press(f"go:{p['id']}")
        self.assertEqual([u for u, _ in self.pub], ["u_b"])
        self.assertEqual(self.b.auto_today(), 1)

    def test_auto_limits(self):
        self.rows = [row(f"k{i}", "Згодна" if i % 2 else "Зелений чай") for i in range(40)]
        self.type(bot.B_AUTO)
        jobs = self.b.s.d["plan"]["jobs"]
        self.assertLessEqual(len(jobs), bot.AUTO_RUN)
        self.assertEqual(len({j["text"] for j in jobs}), len(jobs))
        with mock.patch.object(self.b, "auto_today", lambda: bot.AUTO_DAY):
            self.type(bot.B_AUTO)
        self.assertIn("денна межа", self.texts()[-1])

    def test_strangers_and_stale_presses_do_nothing(self):
        self.rows = [row("a", "Скільки коштує рукав?")]
        self.type(bot.B_CHECK)
        n = len(self.calls)
        self.press("send:a", user=2)
        self.type(bot.B_CHECK, chat=2)
        self.assertEqual(len(self.calls), n)
        self.press("send:a", stale=True)
        self.press("fill:", stale=True)
        self.type(bot.B_AUTO, age=4000)
        self.assertEqual(self.pub, [])
        self.assertFalse(hasattr(self, "robot_args"))
        self.assertEqual(self.b.s.item("a")["status"], "card")

    def test_conversation_and_photo_reply_become_warm(self):
        self.b.s.d["talked"]["anna"] = {"at": ago(hours=5), "code": "old", "back": False}
        self.rows = [row("a", "Небольшой браслет на плече «Кельтское сердце»", user="anna", parent="Что за старая?"),
                     row("b", "Вам ответили", user="anna", hours=0.5, parent="Кидай"), row("z", "Дякую", user="anna", hours=9)]
        self.type(bot.B_CHECK)
        self.assertEqual({self.b.s.item(c)["cat"] for c in "ab"}, {brain.TALK})
        self.assertIn('"replied_back"', (self.dir / "history.jsonl").read_text(encoding="utf-8"))

    def test_warning_stops_and_blocks_auto(self):
        self.rows = [row("a", "Згодна"), row("b", "Зелений чай")]
        self.type(bot.B_AUTO)
        self.boom = alerts.NeedsHuman("Threads показав попередження: спробуйте пізніше")
        self.press(f"go:{self.b.s.d['plan']['id']}")
        self.assertEqual(self.pub, [])
        self.type(bot.B_AUTO)
        self.assertIn("на паузі", self.texts()[-1])

    def test_unverified_is_not_retried(self):
        self.rows = [row("a", "Скільки коштує рукав?")]
        self.type(bot.B_CHECK)
        self.states["a"] = ("unverified", "не видно", "")
        self.press("send:a")
        self.press("send:a")
        self.assertEqual(len(self.pub), 1)

    def test_busy_browser_waits_then_sends(self):
        self.rows = [row("a", "Скільки коштує рукав?")]
        self.type(bot.B_CHECK)
        self.busy = 2
        self.press("send:a")
        self.assertEqual(len(self.pub), 1)

    def test_restart_restores_buttons(self):
        self.rows = [row("a", "Скільки коштує рукав?")]
        self.type(bot.B_CHECK)
        self.b.s.item("a")["status"] = "sending"
        self.b.s.save()
        self.assertEqual(self.make().s.item("a")["status"], "card")

    def test_failed_card_is_sent_next_time(self):
        self.rows = [row("a", "Скільки коштує рукав?")]
        with mock.patch.object(tg, "post", side_effect=tg.TelegramError("немає звʼязку")):
            self.b.work_one(("hourly",))
        self.assertEqual(self.b.s.item("a")["status"], "new")
        self.type(bot.B_CHECK)
        self.assertEqual(self.b.s.item("a")["status"], "card")

    def test_queue_button(self):
        self.type(bot.B_QUEUE)
        self.assertFalse(hasattr(self, "robot_args"))
        self.press("fill:Tima Tattoo")
        self.assertEqual(self.robot_args, ("run", "Tima Tattoo"))
        self.assertIn("Додано постів: 1", self.texts()[-1])
        self.type(bot.B_STATUS)
        self.type(bot.B_WARM)

    def test_claude_round_trip(self):
        self.rows = [row("a", "Я довго думав про те, як виглядає місто вночі, і зрозумів одну дивну штуку")]
        self.type(bot.B_CHECK)
        self.type(bot.B_CLAUDE)
        text = (self.dir / "for_claude.txt").read_text(encoding="utf-8")
        self.assertIn("a | uk | ", text)
        self.assertNotIn("http", text)
        (self.dir / "from_claude.txt").write_text("a | О, і яку саме?\nнема | х\n", encoding="utf-8")
        self.b.tick()
        self.run_all()
        self.assertEqual(self.pub, [])
        self.press("send:a")
        self.assertEqual(self.pub, [("u_a", "О, і яку саме?")])


if __name__ == "__main__":
    unittest.main()
