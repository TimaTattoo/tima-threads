"""Точний час і тема, збірки з номерами, довге завантаження відео, повтор без дублів."""
from datetime import datetime, timedelta
from pathlib import Path
import pytest
import robot.main as M
import robot.batches as B
from robot.planner import Account, dated_plan, final_text, plan_slots, read_csv
from robot.threads_ui import QueueFull, UIError, confirm_timeout, scheduled_items
from test_regression import UI, make_env, rows

NOW = datetime(2026, 12, 21, 7, 0)
HEAD = "№,дата,час,id,мова,категорія,тема_в_Threads,текст,фото,яке_фото,статус\n"


class Net(UI):
    """UI, що падає на заданих текстах; listed — що показує список запланованих."""
    bad, listed, attempts, submitted = {}, False, [], True

    def schedule_post(self, text, when, user, dry=False, media=None, topic="", location=""):
        Net.attempts.append((text, bool(media)))
        e = Net.bad.get(text)
        if e and (e != "media" or media):
            raise UIError("вікно не закрилося")
        return super().schedule_post(text, when, user, dry, media, topic, location)

    def is_scheduled(self, text, when, username=""):
        return Net.listed


@pytest.fixture
def net(monkeypatch):
    def go(rs, bad=None, listed=False, submitted=True, **over):
        import robot.threads_ui as T
        cfg, a, tmp = make_env(monkeypatch, rs, **over)
        monkeypatch.setattr(T, "ThreadsUI", Net)
        Net.bad, Net.listed, Net.attempts, Net.submitted = bad or {}, listed, [], submitted
        M.RESULTS.clear()
        return cfg, a, tmp
    return go


def dated(i, when, **k):
    return {"id": i, "theme": "t", "text": f"text {i}", "publish_at": when, "topic": "My Topic", **k}


def write_bank(a, rs):
    from robot.planner import BANK_FIELDS, write_csv
    write_csv(a.bank, [{"times_used": "0", "status": "ready", **r} for r in rs], BANK_FIELDS)


def media_env(net, n=1, folder="загальне", **k):
    cfg, a, tmp = net(rows(3), media_dir="../projects/A/M", media_folders=["загальне", "процес"],
                      media_general=["загальне"], media_share=1.0, max_scheduled=4, **k)
    d = Path(a.media_dir) / folder
    d.mkdir(parents=True)
    for i in range(n):
        (d / f"v{i}.mp4").write_bytes(b"x")
    return cfg, a


# ---------- помилка 28.12: відео вантажиться довше за 15 с ----------
def test_video_waits_up_to_5_minutes():
    assert confirm_timeout(["a.MP4"]) == 300 and confirm_timeout([Path("b.mov")]) == 300
    assert 15 < confirm_timeout([]) <= confirm_timeout(["a.jpg"]) < 300


def test_failed_media_post_retried_once_without_media(net):
    cfg, a = media_env(net, bad={"post 1": "media"})
    M.fill_account(None, cfg, a)
    assert Net.attempts[:2] == [("post 1", True), ("post 1", False)]
    assert [r["id"] for r in read_csv(a.log)] == ["X-001", "X-002", "X-003"]
    assert read_csv(a.log)[0]["media"] == ""


def test_no_retry_when_post_is_already_scheduled(net):
    cfg, a = media_env(net, bad={"post 1": "media"}, listed=True)
    M.fill_account(None, cfg, a)
    assert Net.attempts.count(("post 1", True)) == 1 and ("post 1", False) not in Net.attempts
    assert [r["id"] for r in read_csv(a.log)].count("X-001") == 1


def test_mandatory_media_is_not_dropped(net):
    cfg, a = media_env(net, folder="процес", bad={"text D": "media"})
    write_bank(a, [dated("D", "2026-12-21T09:00", media_type="процес", media_count="1"), dated("E", "2026-12-21T10:00")])
    M.fill_account(None, cfg, a)
    assert Net.attempts == [("text D", True), ("text E", False)]
    assert [r["id"] for r in read_csv(a.log)] == ["E"]


def test_error_continues_with_next_post(net):
    cfg, a, _ = net(rows(5), bad={"post 2": "x"})
    M.fill_account(None, cfg, a)
    lg = read_csv(a.log)
    assert [r["id"] for r in lg] == ["X-001", "X-003", "X-004", "X-005"]
    assert int({r["id"]: r for r in read_csv(a.bank)}["X-002"]["times_used"]) == 0


def test_unknown_state_is_never_repeated(net):
    cfg, a, _ = net(rows(3), bad={"post 1": "x"}, listed=None)
    M.fill_account(None, cfg, a)
    M.fill_account(None, cfg, a)
    assert [t for t, _ in Net.attempts].count("post 1") == 1
    assert [r["result"] for r in read_csv(a.log) if r["id"] == "X-001"] == ["check"]
    Net.listed = True                                               # наступного разу знайшли у списку
    M.fill_account(None, cfg, a)
    assert [r["result"] for r in read_csv(a.log) if r["id"] == "X-001"] == ["scheduled"]
    assert [t for t, _ in Net.attempts].count("post 1") == 1


def test_scheduled_list_ignores_plain_drafts():
    body = ("Черновики\nБудет опубликовано сегодня в 14:00 GMT+1\nme\nTopic\n8 мин.\nДругий\nпост\n"
            "me\n2 ч.\nЧернетка без дати\nБудет опубликовано завтра в 9:15 GMT+1\nme\n1 ч.\nТретій")
    got = scheduled_items(body, "me")
    assert [h for h, _ in got] == ["14:00", "09:15"]
    assert "Другий пост" in got[0][1] and all("Чернетка" not in t for _, t in got)


# ---------- точний час ----------
def test_exact_time_topic_and_addition(net):
    cfg, a, _ = net([])
    write_bank(a, [dated("B", "2026-12-21T11:07", addition="Дописка"), dated("A", "2026-12-21T09:00")])
    M.fill_account(None, cfg, a)
    assert [(c["when"], c["text"], c["topic"]) for c in UI.calls] == [
        (datetime(2026, 12, 21, 9, 0), "text A", "My Topic"),
        (datetime(2026, 12, 21, 11, 7), "text B\n\nДописка", "My Topic")]
    assert {r["id"]: r["text"] for r in read_csv(a.bank)}["B"] == "text B"      # оригінал не змінено
    n = len(UI.calls)
    M.fill_account(None, cfg, a)
    assert len(UI.calls) == n                                       # той самий id вдруге не ставиться


def test_missed_time_reported_not_published(net):
    cfg, a, _ = net([])
    write_bank(a, [dated("OLD", "2026-12-21T06:00"), dated("SOON", "2026-12-21T07:19"), dated("OK", "2026-12-21T07:20")])
    M.fill_account(None, cfg, a)
    assert [c["text"] for c in UI.calls] == ["text OK"]
    assert "пропущено за часом: 2" in M.RESULTS["A"]["problem"]


def test_time_running_out_during_retry(net, monkeypatch):
    cfg, a, _ = net([])
    write_bank(a, [dated("A", "2026-12-21T07:30"), dated("B", "2026-12-21T09:00")])
    clock = iter([NOW] + [NOW + timedelta(minutes=15)] * 50)
    monkeypatch.setattr(M, "now_local", lambda c: next(clock))
    M.fill_account(None, cfg, a)
    assert [c["text"] for c in UI.calls] == ["text B"]


def test_dated_never_repeats_even_if_bank_lost():
    a = Account(name="A", bank="", log="", max_repeats=5)
    lg = [{"scheduled_for": "2026-12-21T09:00", "id": "A", "result": "scheduled"}]
    p = dated_plan(a, [dated("A", "2026-12-22T09:00", times_used="0"), dated("C", "2026-12-21T09:00"),
                       dated("X", "завтра")], lg, NOW)
    assert not p["ready"] and [r["id"] for _, r in p["clash"]] == ["C"] and [r["id"] for r in p["bad"]] == ["X"]


def test_undated_flow_around_dated(net):
    cfg, a, _ = net([], max_scheduled=6)
    write_bank(a, [dated("D", "2026-12-21T08:00"), dated("E", "2026-12-23T20:00")] + rows(10))
    M.fill_account(None, cfg, a)
    t = {c["text"]: c["when"] for c in UI.calls}
    assert t["text D"].hour == 8 and len(t) == 6
    und = sorted(v for k, v in t.items() if k.startswith("post"))
    assert und[0] == datetime(2026, 12, 21, 7, 30) and datetime(2026, 12, 21, 8, 0) not in und
    assert und[-1] < datetime(2026, 12, 21, 12, 0)                  # далекий пост не зсуває звичайні


def test_hold_undated_keeps_statuses(net):
    cfg, a, _ = net([], hold_undated=True)
    write_bank(a, [dated("D", "2026-12-21T08:00")] + rows(3))
    M.fill_account(None, cfg, a)
    assert [c["text"] for c in UI.calls] == ["text D"]
    assert all(r["status"] == "ready" for r in read_csv(a.bank) if r["id"] != "D")


def test_busy_profile_does_nothing(net, monkeypatch):
    cfg, a, tmp = net(rows(2))
    monkeypatch.setattr(M, "PROFILES", tmp)
    lock = M.profile_dir(a) / "lockfile"
    assert not M.profile_busy(a)
    lock.parent.mkdir(parents=True)
    lock.write_bytes(b"")
    assert not M.profile_busy(a)                                    # файл лишився, але браузер закритий
    monkeypatch.setattr(M, "open", lambda *x, **k: (_ for _ in ()).throw(PermissionError()), raising=False)
    assert M.profile_busy(a)
    monkeypatch.delattr(M, "open")
    monkeypatch.setattr(M, "profile_busy", lambda acc: True)
    M.fill_account(None, cfg, a)
    assert not Net.attempts and not read_csv(a.log) and "зайнятий" in M.RESULTS["A"]["problem"]


def test_queue_full_stops_dated(net):
    cfg, a, _ = net([])
    write_bank(a, [dated(f"D{i}", f"2026-12-21T{9 + i:02d}:00") for i in range(5)])
    UI.fail_at, UI.error = 2, QueueFull("full")
    M.fill_account(None, cfg, a)
    assert len(read_csv(a.log)) == 2 and len(Net.attempts) == 3


# ---------- збірки ----------
def batch_file(a, name, body):
    p = Path(a.bank).parent / name
    p.write_text(HEAD + body, encoding="utf-8-sig")
    return p


GOOD = '1,2026-12-22,09:00,N-1,UA,Питання,Tattoo Threads,"Перший\n\nтекст",ні,,готово\n' \
       '2,2026-12-22,10:00,N-2,PL,Заявки,Warszawa,Zupełnie inny tekst,бажано,робота,готово\n'


def test_import_numbers_and_refuses_twice(net):
    cfg, a, _ = net([{**r, "batch": "001"} for r in []], batch_prefix="AAA")
    write_bank(a, [{**r, "batch": "001"} for r in rows(2)])
    p = batch_file(a, "нова.csv", GOOD)
    assert M.cmd_batch(cfg, a, p, save=False) == 0 and len(read_csv(a.bank)) == 2      # перевірка не змінює базу
    assert M.cmd_batch(cfg, a, p, save=True) == 0
    new = read_csv(a.bank)[2:]
    assert [r["batch"] for r in new] == ["002", "002"] and new[0]["publish_at"] == "2026-12-22T09:00"
    assert new[0]["text"] == "Перший\n\nтекст" and new[1]["topic"] == "Warszawa" and new[1]["media_type"] == ""
    assert M.cmd_batch(cfg, a, p, save=True) == 1                   # ті самі id
    assert M.cmd_batch(cfg, a, batch_file(a, "AAA_zbirka_002_x.csv", GOOD), save=True) == 1
    assert M.cmd_batch(cfg, a, batch_file(a, "BBB_zbirka_003_x.csv", GOOD), save=True) == 1   # чужий проєкт
    assert len(read_csv(a.bank)) == 4


def test_number_counts_files_not_yet_imported(net):
    cfg, a, _ = net([], batch_prefix="AAA")
    write_bank(a, [{**r, "batch": "001"} for r in rows(1)])
    batch_file(a, "AAA_zbirka_002_x.csv", GOOD)
    assert B.batch_number(a, read_csv(a.bank), "нова.csv") == "003"


@pytest.mark.parametrize("line,why", [
    ("1,2026-12-22,09:00,,UA,П,T,текст,ні,,готово\n", "немає id"),
    ("1,2026-12-22,09:00,Z,UA,П,T,,ні,,готово\n", "порожній текст"),
    ("1,2026-12-22,09:00,Z,UA,П,T," + "я" * 501 + ",ні,,готово\n", "501 символів"),
    ("1,2026-12-22,,Z,UA,П,T,текст,ні,,готово\n", "незрозумілі дата/час"),
    ("1,2026-12-22,09:00,X-001,UA,П,T,текст,ні,,готово\n", "id уже є"),
    ("1,2026-12-22,09:00,Z,UA,П,T,post 1,ні,,готово\n", "однаковий текст"),
    ("1,2026-12-22,09:00,Z,UA,П,T,текст,ні,,підтвердити\n", "невідомий статус"),
    ("1,2026-12-22,09:00,Z,UA,П,T,один,ні,,готово\n2,2026-12-22,09:00,Y,UA,П,T,зовсім інше,ні,,готово\n", "той самий час"),
])
def test_bad_rows_block_import(net, line, why):
    cfg, a, _ = net([])
    write_bank(a, rows(1))
    rs, miss = B.read_batch(batch_file(a, "x.csv", line))
    err, _ = B.check(rs, miss, read_csv(a.bank), now=NOW)
    assert any(why in e for e in err), err


def test_past_dates_and_near_duplicates_warn(net):
    cfg, a, _ = net([])
    write_bank(a, [{"id": "Q", "text": "Яке твоє перше тату і чи досі воно тобі подобається?"}])
    p = batch_file(a, "x.csv", "1,2026-12-20,09:00,Z,UA,П,T,Яке твоє перше тату і чи досі воно тобі подобаєтся?,ні,,готово\n")
    err, warn = B.check(*B.read_batch(p), read_csv(a.bank), now=NOW)
    assert not err and any("минув" in w for w in warn) and any("майже однаковий" in w for w in warn)
