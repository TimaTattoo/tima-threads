"""Перевірка РЕАЛЬНИХ налаштувань і баз тредів (config.json + projects/*/threads/bank.csv)."""
import csv
from pathlib import Path
import pytest
import robot.main as M
from robot.planner import final_text, is_dated, parse_when

REQ = {"id", "theme", "text", "status"}


def accounts():
    cfg, accs = M.load()
    return cfg, accs


def test_config_loads_and_sane():
    cfg, accs = accounts()
    assert accs, "у config.json немає акаунтів"
    names = [a.name for a in accs]
    assert len(names) == len(set(names)), "однакові назви акаунтів"
    for a in accs:
        assert a.step_minutes > 0 and a.posts_per_day > 0 and a.max_scheduled > 0, a.name
        assert a.location_share == 0, (f"{a.name}: location_share має бути 0 — "
                                       "з місцем Threads не дає планувати пост")
        assert 0 <= a.media_share <= 1 and 0 <= a.topic_share <= 1, a.name
        if a.night_step_minutes:
            assert a.night_step_minutes >= a.step_minutes, f"{a.name}: нічний крок менший за денний"
        h1, m1 = map(int, a.active_from.split(":")); h2, m2 = map(int, a.active_to.split(":"))
        assert (h1, m1) <= (h2, m2), f"{a.name}: active_from пізніше за active_to"


def test_login_buttons_exist():
    cfg, accs = accounts()
    for a in accs:
        assert (M.ROOT / f"Вхід {a.name}.bat").exists(), f"немає 'Вхід {a.name}.bat'"


def _bank(a):
    p = Path(a.bank)
    assert p.exists(), f"{a.name}: немає бази {p}"
    with open(p, encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        return r.fieldnames or [], list(r)


def test_banks_valid():
    cfg, accs = accounts()
    for a in accs:
        cols, rows = _bank(a)
        assert REQ <= set(cols), f"{a.name}: у bank.csv бракує колонок {REQ - set(cols)}"
        ids = [r["id"] for r in rows]
        dup = {i for i in ids if ids.count(i) > 1}
        assert not dup, f"{a.name}: повторені id {sorted(dup)[:10]}"
        known = set(ids)
        folders = set(a.media_folders or [])
        for r in rows:
            if (r.get("status") or "").strip() in ("off", "skip"):
                continue
            t = (r.get("text") or "").strip()
            assert t, f"{a.name} {r['id']}: порожній текст"
            full = final_text(r)
            assert len(full) <= 500, f"{a.name} {r['id']}: текст {len(full)} символів (ліміт Threads 500)"
            if is_dated(r):
                parse_when(r["publish_at"])
            v = (r.get("variant_of") or "").strip()
            assert not v or v in known, f"{a.name} {r['id']}: variant_of={v} не існує"
            mt = (r.get("media_type") or "").strip()
            if mt:
                assert (r.get("media_count") or "1").strip().isdigit(), f"{a.name} {r['id']}: media_count"
                if folders:
                    assert mt in folders, f"{a.name} {r['id']}: папки '{mt}' немає в media_folders"
