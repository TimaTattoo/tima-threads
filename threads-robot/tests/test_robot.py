import json, shutil, tempfile
from datetime import datetime, timedelta
from pathlib import Path
import robot.main as M
from robot.planner import Account, plan_slots, pick, read_csv

def acc(**k):
    return Account(name="A", bank="", log="", **k)

def test_slots_grid_24h():
    now = datetime(2026, 12, 21, 7, 3)
    s = plan_slots(acc(), [], now, 20)
    assert s[0] == datetime(2026, 12, 21, 7, 30)          # 7:23 -> сітка 30 хв
    assert all(b - a == timedelta(minutes=30) for a, b in zip(s, s[1:]))
    assert s[-1] <= now + timedelta(hours=48) and len(s) == 25

def test_continue_after_queue_end_and_window():
    now = datetime(2026, 12, 21, 7, 0)
    lg = [{"scheduled_for": "2026-12-21T20:00", "result": "scheduled"}]
    a = acc(active_from="09:00", active_to="23:00", posts_per_day=5, step_minutes=60)
    s = plan_slots(a, lg, now, 20)
    assert s[0] == datetime(2026, 12, 21, 21, 0)
    assert all(datetime(2026,1,1,9).time() <= x.time() <= datetime(2026,1,1,23).time() for x in s)
    from collections import Counter
    c = Counter(x.date() for x in s); c[s[0].date()] += 1
    assert max(c.values()) <= 5

class FakeUI:
    calls = []
    def __init__(self, page, shots): pass
    def open_home(self): pass
    def is_logged_in(self): return True
    def snap(self, n): pass
    def discard(self): pass
    def schedule_post(self, text, when, user, dry=False, media=None, topic="", location=""):
        FakeUI.calls.append((when, text, media, topic, location)); return topic, location

class FakeCtx:
    pages = [type("P", (), {"wait_for_timeout": lambda s, ms: None})()]
    def close(self): pass

def test_fill_end_to_end(monkeypatch):
    import robot.threads_ui as T
    tmp = Path(tempfile.mkdtemp()); root = tmp / "threads-robot"; root.mkdir()
    shutil.copy(Path(M.ROOT) / "config.json", root / "config.json")
    import json, csv
    name = json.load(open(root / "config.json", encoding="utf-8"))["accounts"][0]["name"]
    d = tmp / "projects" / name / "threads"; d.mkdir(parents=True)
    with open(d / "bank.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, ["id", "theme", "text", "variant_of", "times_used", "status"]); w.writeheader()
        for i in range(1, 21):
            w.writerow({"id": f"TT-{i:03d}", "theme": "t", "text": f"post {i}", "times_used": 0, "status": "ready"})
    monkeypatch.setattr(M, "ROOT", root); monkeypatch.setattr(M, "LOGS", root / "logs")
    monkeypatch.setattr(T, "ThreadsUI", FakeUI)
    monkeypatch.setattr(M, "launch", lambda *a: FakeCtx())
    monkeypatch.setattr(M, "now_local", lambda cfg: datetime(2026, 12, 21, 7, 0))
    cfg, accs = M.load()
    tima = accs[0]
    tima.max_scheduled, tima.step_minutes, tima.media_dir = 25, 30, ""   # сценарій ліміту Threads
    tima.hold_undated = False                               # пауза з реального config.json тут не потрібна
    M.fill_account(None, cfg, tima)
    lg = read_csv(tima.log)
    ids = [r["id"] for r in lg]
    assert ids[:20] == [f"TT-{i:03d}" for i in range(1, 21)]
    for i, x in enumerate(ids):
        prev = [j for j in range(i) if ids[j] == x]
        assert not prev or i - prev[-1] >= 7
    assert len(ids) == 25                                   # ліміт Threads: 25 відкладених
    # другий запуск: черга є -> нічого не робить
    n = len(FakeUI.calls); M.fill_account(None, cfg, tima); assert len(FakeUI.calls) == n

def test_cap_25_pending():
    now = datetime(2026, 12, 21, 11, 0)
    lg = [{"scheduled_for": (now + timedelta(minutes=30*i)).isoformat(timespec="minutes"),
           "result": "scheduled"} for i in range(1, 26)]
    assert plan_slots(acc(), lg, now, 20) == []                       # 25/25 — нічого
    later = now + timedelta(hours=2, minutes=5)                         # 4 вже вийшли
    s = plan_slots(acc(), lg, later, 20)
    assert len(s) == 4 and s[0] == now + timedelta(minutes=30*26)

def test_media_choose_and_move(tmp_path):
    import robot.media as MD, random
    MD.ensure(tmp_path)
    for n in ["a.jpg", "b.mp4", "c.png"]:
        (tmp_path / "загальне" / n).write_bytes(b"x")
    (tmp_path / "ескізи" / "e1.jpg").write_bytes(b"x")
    # пост, що вимагає 3 роботи, а їх нема -> None
    assert MD.choose(tmp_path, {"media_type": "роботи", "media_count": "3"}, 0)[0] is None
    f, _ = MD.choose(tmp_path, {"media_type": "ескізи", "media_count": "1"}, 0)
    assert [x.name for x in f] == ["e1.jpg"]
    f, _ = MD.choose(tmp_path, {}, 1.0)
    assert len(f) == 1
    moved = MD.mark_used(tmp_path, f)
    assert not f[0].exists() and len(MD.available(tmp_path, "загальне")) == 2
    assert MD.choose(tmp_path, {}, 0.0)[0] == []
    assert MD.folder_for_type("конкретний вільний ескіз") == "ескізи"
    assert MD.folder_for_type("процес роботи над ескізом") == "процес"
    assert MD.folder_for_type("2–3 найкращі роботи") == "роботи"


def test_media_project_spec(tmp_path):
    import robot.media as MD, random
    spec = MD.Spec(["машини", "івенти", "урбан", "андерграунд", "бренд"],
                   ["машини", "урбан", "андерграунд", "івенти"],
                   {"дискусія-авто": "машини", "заходи": "івенти"})
    MD.ensure(tmp_path, spec)
    assert (tmp_path / "машини").is_dir() and not (tmp_path / "роботи").exists()
    assert (tmp_path / "використано").is_dir()
    (tmp_path / "івенти" / "ev.jpg").write_bytes(b"x")
    (tmp_path / "урбан" / "ur.jpg").write_bytes(b"x")
    (tmp_path / "бренд" / "logo.jpg").write_bytes(b"x")
    f, why = MD.choose(tmp_path, {"theme": "заходи"}, 1.0, spec=spec)
    assert why == "івенти" and f[0].name == "ev.jpg"
    # тема без своєї папки з файлами -> з загальних, але ніколи не з "бренд"
    seen = set()
    for _ in range(20):
        f, why = MD.choose(tmp_path, {"theme": "гумор"}, 1.0, spec=spec)
        seen.add(f[0].name)
    assert "logo.jpg" not in seen
    f, why = MD.choose(tmp_path, {"theme": "дискусія-авто"}, 1.0, spec=spec)  # машини порожні -> fallback
    assert f and why in spec.general


def test_media_reuse(tmp_path):
    import robot.media as MD
    spec = MD.Spec(["клуб"], ["клуб"], {}, ["клуб"])
    MD.ensure(tmp_path, spec)
    (tmp_path / "клуб" / "poster.jpg").write_bytes(b"x")
    for _ in range(3):
        f, _ = MD.choose(tmp_path, {"media_type": "клуб", "media_count": "1"}, 0, spec=spec)
        MD.mark_used(tmp_path, f, spec)
        assert (tmp_path / "клуб" / "poster.jpg").exists()


def test_topic_location_choice():
    import random
    from robot.planner import Account, choose_topic, choose_location
    a = Account(name="x", bank="", log="", topics={"Warszawa Tattoo": 5, "Tattoo Threads": 3},
                topic_by_theme={"клуб-промо": "Warszawa"}, location="Warszawa", location_share=0.8)
    rng = random.Random(1)
    got = [choose_topic(a, {"theme": "роботи"}, rng) for _ in range(200)]
    assert set(got) == {"Warszawa Tattoo", "Tattoo Threads"} and got.count("Warszawa Tattoo") > got.count("Tattoo Threads")
    assert choose_topic(a, {"theme": "клуб-промо"}, rng) == "Warszawa"
    locs = [choose_location(a, rng) for _ in range(200)]
    assert 130 < locs.count("Warszawa") < 190
