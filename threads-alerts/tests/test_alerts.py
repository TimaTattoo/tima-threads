import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import alerts
import connect
import rules
import telegram as tg


def row(code, comment, hours=1, **kw):
    t = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
    return dict({"user": "olena", "code": code, "url": f"https://www.threads.com/@olena/post/{code}", "time": t,
                 "comment": comment, "row": f"olena\n1 ч.\n1 час назад\nТекст поста\n{comment}\n3", "svgs": []}, **kw)


class Rules(unittest.TestCase):
    def test_categories(self):
        for text, cat in [("Напишіть в приватні", rules.OFFER), ("Скільки коштує рукав?", rules.CLIENT),
                          ("Ile kosztuje mały tatuaż?", rules.CLIENT), ("Сколько стоит перекрыть старую?", rules.CLIENT),
                          ("Чи боляче бити тату на ребрах?", rules.EXPERT), ("Z jakiego miasta?", rules.QUESTION),
                          ("хочу ще тату 😹", rules.CLIENT), ("Zobaczyłam Warszawa i niestety :(", rules.CLIENT)]:
            self.assertEqual(rules.classify(text)[0], cat, text)

    def test_skips(self):
        for text in ["", "😂😂", "Круть))", "Вам ответили", "Тату недорого https://spam.example", "Маму?",
                     "Збір на авто, моно 4874 1000 0000 0000, хочу тату", "Я уже записалась к мастеру"]:
            self.assertIsNone(rules.classify(text)[0], text)


class Flow(unittest.TestCase):
    def setUp(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sent = []
        for p in (mock.patch.object(alerts, "STATE", d / "s.json"), mock.patch.object(alerts, "LOG", d / "l.txt"),
                  mock.patch.object(alerts, "allowed_now", lambda t: True),
                  mock.patch.object(tg, "settings", lambda: {"token": "T", "chat_id": 1}),
                  mock.patch.object(tg, "call", self.call)):
            self.enterContext(p)
        self.fail = False

    def call(self, token, method, **p):
        if self.fail:
            raise tg.TelegramError("x")
        self.sent.append(p)

    def run_with(self, rows):
        return alerts.main(collect=lambda since: rows, pause=0)

    def test_sends_once_and_skips_answered_and_old(self):
        rows = [row("a", "Скільки коштує <b>рукав</b>?"), row("b", "ок"), row("c", "Де ти працюєш?", 90),
                row("d", "Де ти працюєш?", svgs=["Вы уже ответили"])]
        self.run_with(rows)
        self.run_with(rows)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("&lt;b&gt;рукав", self.sent[0]["text"])
        self.assertIn("До: Текст поста", self.sent[0]["text"])
        self.assertTrue(self.sent[0]["reply_markup"]["inline_keyboard"][0][0]["url"].endswith("/post/a"))

    def test_failed_send_is_retried(self):
        self.fail = True
        with self.assertRaises(tg.TelegramError):
            self.run_with([row("a", "Скільки коштує рукав?")])
        self.fail = False
        self.run_with([row("a", "Скільки коштує рукав?")])
        self.assertEqual(len(self.sent), 1)

    def test_busy_robot_changes_nothing(self):
        self.run_with(None)
        self.assertFalse(alerts.STATE.exists())

    def test_login_problem_warns_once(self):
        def boom(since):
            raise alerts.NeedsHuman("вхід злетів")
        alerts.main(collect=boom, pause=0)
        alerts.main(collect=boom, pause=0)
        self.assertEqual(len(self.sent), 1)


class Misc(unittest.TestCase):
    def test_quiet_windows(self):
        t = alerts.clock
        self.assertEqual([alerts.allowed_now(x) for x in (t(9, 35), t(11, 0), t(21, 0), t(3, 0), t(22, 35))],
                         [True, False, False, False, True])

    def test_only_our_start_code(self):
        up = [{"message": {"text": "/start чужий", "chat": {"id": 5, "type": "private"}}},
              {"message": {"text": "/start abc", "chat": {"id": 7, "type": "private"}}}]
        self.assertEqual(connect.find_chat(up, "abc"), 7)
        self.assertIsNone(connect.find_chat(up[:1], "abc"))


class Connection(unittest.TestCase):
    def test_error_shows_reason_but_not_key(self):
        err = tg.urllib.error.URLError("CERTIFICATE_VERIFY_FAILED /bot123:SECRET/getMe")
        with mock.patch.object(tg.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(tg.TelegramError) as c:
                tg.call("123:SECRET", "getMe")
        self.assertIn("CERTIFICATE_VERIFY_FAILED", str(c.exception))
        self.assertNotIn("SECRET", str(c.exception))


if __name__ == "__main__":
    unittest.main()
