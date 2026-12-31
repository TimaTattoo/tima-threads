"""Регресійні тести: старі баги й важлива поведінка, яка не має зламатися."""
import csv, json, shutil, tempfile
from datetime import datetime
from pathlib import Path
import pytest
import robot.main as M
from robot.planner import read_csv

HDR = ["id", "theme", "text", "variant_of", "times_used", "last_run", "status", "lang",
       "condition", "note", "media_type", "media_count"]


class UI:
    """Імітація Threads: можна задати, на якому пості буде 'черга повна' або помилка."""
    calls, fail_at, error = [], None, None

    def __init__(self, page, shots): pass
    def open_home(self): pass
    def is_logged_in(self): return True
    def snap(self, n): pass
    def discard(self): UI.discarded += 1
    def is_scheduled(self, text, when, username=""): return False

    def schedule_post(self, text, when, user, dry=False, media=None, topic="", location=""):
        from robot.threads_ui import QueueFull
        if UI.fail_at is not None and len(UI.calls) == UI.fail_at:
            raise UI.error or QueueFull("full")
        UI.calls.append(dict(when=when, text=text, media=media, topic=topic, location=location, dry=dry))
        return topic, location


class Ctx:
    pages = [type("P", (), {"wait_for_timeout": lambda s, ms: None})()]
    def close(self): pass


def make_env(monkeypatch, rows, **acc_over):
    import robot.threads_ui as T
    tmp = Path(tempfile.mkdtemp()); root = tmp / "threads-robot"; root.mkdir()
    cfg = {"timezone": "Europe/Warsaw", "headless": True, "min_lead_minutes": 20,
           "min_free_slots_to_refill": 4,
           "accounts": [dict(dict(name="A", enabled=True, expected_username="a",
                                  bank="../projects/A/threads/bank.csv", log="../projects/A/threads/queue_log.csv",
                                  step_minutes=30, active_from="00:00", active_to="23:59", posts_per_day=48,
                                  horizon_hours=48, repeat_after_runs=7, max_repeats=0, max_scheduled=25,
                                  giveaway_active=False, media_dir="", media_share=0.0,
                                  topics={"Topic": 1}, location="City", location_share=0.0), **acc_over)]}
    (root / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    d = tmp / "projects" / "A" / "threads"; d.mkdir(parents=True)
    with open(d / "bank.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, HDR); w.writeheader()
        for r in rows:
            w.writerow({**{k: "" for k in HDR}, "times_used": 0, "status": "ready", **r})
    monkeypatch.setattr(M, "ROOT", root); monkeypatch.setattr(M, "LOGS", root / "logs")
    monkeypatch.setattr(T, "ThreadsUI", UI)
    monkeypatch.setattr(M, "launch", lambda *a: Ctx())
    monkeypatch.setattr(M, "now_local", lambda c: datetime(2026, 12, 21, 7, 0))
    UI.calls, UI.fail_at, UI.error, UI.discarded = [], None, None, 0
    c, accs = M.load()
    return c, accs[0], tmp


def rows(n, **extra):
    return [{"id": f"X-{i:03d}", "theme": "t", "text": f"post {i}", **extra} for i in range(1, n + 1)]


def test_queue_full_stops_and_keeps_done_posts(monkeypatch):
    cfg, a, tmp = make_env(monkeypatch, rows(30))
    UI.fail_at = 10
    M.fill_account(None, cfg, a)
    log = read_csv(a.log); bank = read_csv(a.bank)
    assert len(log) == 10 and len(UI.calls) == 10
    assert sum(int(r["times_used"]) for r in bank) == 10          # використані позначені рівно 10
    assert UI.discarded == 1                                        # незбережений пост закрито


def test_error_does_not_mark_thread_used(monkeypatch):
    cfg, a, tmp = make_env(monkeypatch, rows(5))
    UI.fail_at, UI.error = 2, RuntimeError("Locator.click: Timeout")
    M.fill_account(None, cfg, a)
    bank = {r["id"]: r for r in read_csv(a.bank)}
    assert [int(bank[f"X-00{i}"]["times_used"]) for i in range(1, 6)] == [1, 1, 0, 0, 0]


def test_no_location_when_share_zero(monkeypatch):
    """Баг 22.12: місце блокує 'Запланировать…'. При location_share=0 місце не передається ніколи."""
    cfg, a, tmp = make_env(monkeypatch, rows(25))
    M.fill_account(None, cfg, a)
    assert UI.calls and all(c["location"] == "" for c in UI.calls)
    cfg, a, tmp = make_env(monkeypatch, rows(3))
    M.fill_account(None, cfg, a, dry=True, limit=1)                # і в тесті без публікації
    assert len(UI.calls) == 1 and UI.calls[0]["dry"] and UI.calls[0]["location"] == ""


def test_topic_is_passed(monkeypatch):
    cfg, a, tmp = make_env(monkeypatch, rows(3))
    M.fill_account(None, cfg, a)
    assert all(c["topic"] == "Topic" for c in UI.calls)


def test_giveaway_skipped_when_inactive(monkeypatch):
    rs = rows(4); rs[0]["condition"] = "розіграш"; rs[2]["condition"] = "розіграш"
    cfg, a, tmp = make_env(monkeypatch, rs)
    M.fill_account(None, cfg, a)
    assert [c["text"] for c in UI.calls] == ["post 2", "post 4"]


def test_media_required_waits(monkeypatch):
    rs = rows(3); rs[0].update(media_type="процес", media_count="1")
    cfg, a, tmp = make_env(monkeypatch, rs, media_dir="../projects/A/ВІДІБРАНЕ",
                           media_folders=["процес", "загальне"])
    M.fill_account(None, cfg, a)
    assert [c["text"] for c in UI.calls] == ["post 2", "post 3"]   # пост без фото чекає, не падає
    assert int({r["id"]: r for r in read_csv(a.bank)}["X-001"]["times_used"]) == 0


def test_no_duplicates_on_second_run(monkeypatch):
    cfg, a, tmp = make_env(monkeypatch, rows(40))
    M.fill_account(None, cfg, a)
    first = len(UI.calls)
    M.fill_account(None, cfg, a)                                    # черга повна -> нічого
    assert len(UI.calls) == first
    ids = [r["id"] for r in read_csv(a.log)]
    assert len(ids) == len(set(ids))


def test_lock_blocks_second_instance(tmp_path):
    p = tmp_path / ".lock"
    a = M.acquire_lock(p); assert a
    assert M.acquire_lock(p) is None
    a.close()
    b = M.acquire_lock(p); assert b; b.close()


def test_night_mode_stretches_queue():
    """23.12: черга з 25 постів з кроком 15 хв закінчувалась о 22:00, а вночі ноут спав.
    Нічний режим (рідші пости 23:00–08:00) має дотягнути ту саму чергу до ранку."""
    from robot.planner import Account, plan_slots
    a = Account(name="A", bank="", log="", step_minutes=15, posts_per_day=96, horizon_hours=96,
                max_scheduled=25, night_from="23:00", night_to="08:00", night_step_minutes=90)
    s = plan_slots(a, [], datetime(2026, 12, 22, 19, 40), 20)
    assert len(s) == 25
    night = [x for x in s if x.hour >= 23 or x.hour < 8]
    assert all((b - a_).seconds // 60 == 90 for a_, b in zip(night, night[1:]))
    assert s[-1] >= datetime(2026, 12, 23, 8, 0)                  # дотягує до ранку
    day = [x for x in s if 8 <= x.hour < 23]
    assert all((b - a_).seconds // 60 == 15 for a_, b in zip(day[:5], day[1:5]))


def test_night_mode_off_by_default():
    from robot.planner import Account, plan_slots
    a = Account(name="A", bank="", log="", step_minutes=15, horizon_hours=96, posts_per_day=96, max_scheduled=25)
    s = plan_slots(a, [], datetime(2026, 12, 22, 19, 40), 20)
    assert all((b - a_).seconds // 60 == 15 for a_, b in zip(s, s[1:]))


def test_emptiest_queue_first(monkeypatch):
    from robot.planner import Account
    tmp = Path(tempfile.mkdtemp())
    def mk(name, last):
        p = tmp / f"{name}.csv"
        with open(p, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f); w.writerow(["scheduled_for", "id", "result"]); w.writerow([last, "x", "scheduled"])
        return Account(name=name, bank="", log=str(p))
    monkeypatch.setattr(M, "now_local", lambda c: datetime(2026, 12, 22, 16, 0))
    a = mk("Acc1", "2026-12-22T22:15"); b = mk("Acc2", "2026-12-22T21:30")
    assert [x.name for x in M.by_emptiest_queue({}, [a, b])] == ["Acc2", "Acc1"]


def test_keep_awake_is_safe_everywhere():
    with M.keep_awake():
        pass


def test_notify_summary_and_safety():
    from robot.notify import summary_text, build_script, toast
    t, b = summary_text({"A": {"added": 3, "until": datetime(2026, 12, 24, 10, 30), "problem": ""},
                         "B": {"added": 0, "until": None, "problem": "не залогінено"}})
    assert "увага" in t and "A: +3, черга до 24.12 10:30" in b and "B: +0 — ⚠ не залогінено" in b
    t, b = summary_text({"A": {"added": 2, "until": None, "problem": ""}})
    assert "готово" in t
    assert "''" in build_script("it's", "ok")                     # апостроф не ламає PowerShell
    assert toast("x", "y", enabled=False) is False


def test_results_collected_for_notification(monkeypatch):
    cfg, a, tmp = make_env(monkeypatch, rows(30))
    M.RESULTS.clear(); UI.fail_at = 4
    M.fill_account(None, cfg, a)
    r = M.RESULTS["A"]
    assert r["added"] == 4 and r["until"] == UI.calls[-1]["when"] and r["problem"] == ""
    cfg, a, tmp = make_env(monkeypatch, rows(5))
    M.RESULTS.clear(); UI.fail_at, UI.error = 1, RuntimeError("boom")
    M.fill_account(None, cfg, a)
    assert M.RESULTS["A"]["added"] == 1 and "помилка" in M.RESULTS["A"]["problem"]


def test_switched_off_language_is_never_queued(monkeypatch):
    """Tima 30.12: російські треди не йдуть у чергу, ні звичайні, ні з точним часом."""
    from robot.planner import dated_plan, fresh_left, pick
    data = [{"id": "R1", "text": "по-русски", "lang": "російська"}, {"id": "U1", "text": "українською", "lang": "українська"},
            {"id": "P1", "text": "po polsku", "lang": "польська"}]
    cfg, acc, tmp = make_env(monkeypatch, data, skip_langs=["російська"])
    M.fill_account(None, cfg, acc)
    assert sorted(c["text"] for c in UI.calls) == ["po polsku", "українською"]
    dated = [dict(r, publish_at="2026-12-22 12:0%d" % n, times_used="0", status="ready") for n, r in enumerate(data)]
    assert [r["id"] for _, r in dated_plan(acc, dated, [], datetime(2026, 12, 21, 7, 0))["ready"]] == ["U1", "P1"]
    fresh = [dict(r, times_used="0", status="ready") for r in data]
    assert fresh_left(fresh, acc) == 2 and fresh_left(fresh) == 3
    acc.skip_langs = []                              # без налаштування все як раніше
    assert pick(acc, fresh, 1)[0]["id"] == "R1"
