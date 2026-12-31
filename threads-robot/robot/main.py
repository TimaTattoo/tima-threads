"""Threads Robot — заповнює рідну чергу Threads.

  python -m robot.main run              заповнити чергу (фоново)
  python -m robot.main status           показати стан черги
  python -m robot.main login "Tima Tattoo"   відкрити вікно для входу в акаунт
  python -m robot.main test "Tima Tattoo"    пройти всі кроки на 1 пості, НЕ публікуючи
  python -m robot.main run "Tima Tattoo" 3   заповнити чергу лише цього акаунта, не більше 3 постів
  python -m robot.main plan "Tima Tattoo"    показати розклад тредів з точним часом (без браузера)
  python -m robot.main check "Tima Tattoo" файл.csv    перевірити збірку, нічого не змінюючи
  python -m robot.main import "Tima Tattoo" файл.csv   додати збірку в базу (номер ставиться сам)
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .planner import (Account, BANK_FIELDS, LOG_FIELDS, choose_location, choose_topic, dated_plan, final_text,
                      fresh_left, is_dated, lang_off, mark_used, pick, pending, plan_slots, queue_end, ok_log, read_csv, write_csv)

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
PROFILES = ROOT / "profiles"


def log(msg):
    LOGS.mkdir(exist_ok=True)
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line)
    with open(LOGS / "robot.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


MAX_FAILS = 3         # стільки невдалих постів поспіль — і акаунт зупиняється
RESULTS = {}          # підсумок запуску для сповіщення


def note(acc, **kw):
    RESULTS.setdefault(acc.name, {"added": 0, "until": None, "problem": ""}).update(kw)


def add_problem(acc, text):
    old = RESULTS.get(acc.name, {}).get("problem", "")
    if text not in old:
        note(acc, problem=f"{old}; {text}" if old else text)


def load():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    known = set(Account.__dataclass_fields__)
    accs = []
    for a in cfg["accounts"]:
        a = dict(a)
        a["bank"] = str((ROOT / a["bank"]).resolve())
        a["log"] = str((ROOT / a["log"]).resolve())
        if a.get("media_dir"):
            a["media_dir"] = str((ROOT / a["media_dir"]).resolve())
        accs.append(Account(**{k: v for k, v in a.items() if k in known}))
    return cfg, accs


def now_local(cfg):
    return datetime.now(ZoneInfo(cfg.get("timezone", "Europe/Warsaw"))).replace(tzinfo=None)


def profile_dir(acc):
    return PROFILES / "".join(c if c.isalnum() else "_" for c in acc.name)


def profile_busy(acc):
    """Чи відкритий профіль акаунта в іншому браузері (Chrome на Windows тримає lockfile)."""
    p = profile_dir(acc) / "lockfile"
    if not p.exists():
        return False
    try:
        open(p, "r+b").close()
        return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def launch(pw, cfg, acc, headless):
    args = dict(user_data_dir=str(profile_dir(acc)), headless=headless, locale="ru-RU",
                timezone_id=cfg.get("timezone", "Europe/Warsaw"),
                ignore_default_args=["--no-sandbox"])
    if headless:
        args["viewport"] = {"width": 1280, "height": 900}
    else:
        args["no_viewport"] = True            # сторінка підлаштовується під розмір вікна
        args["args"] = ["--start-maximized"]
    ch = cfg.get("browser_channel")
    try:
        return pw.chromium.launch_persistent_context(channel=ch, **args) if ch else \
            pw.chromium.launch_persistent_context(**args)
    except Exception:
        return pw.chromium.launch_persistent_context(**args)


def cmd_status(cfg, accs):
    now = now_local(cfg)
    for acc in accs:
        lg, bank = read_csv(acc.log), read_csv(acc.bank)
        end = queue_end(lg)
        left = (end - now) if end and end > now else timedelta(0)
        print(f"{acc.name}: черга до {end:%d.%m %H:%M}" if end else f"{acc.name}: черга порожня",
              f"| у черзі {pending(lg, now)}/{acc.max_scheduled} | запас {left.total_seconds()/3600:.1f} год"
              f" | нових тредів у базі: {fresh_left(bank, acc)}")


def ids_of(pairs):
    return ", ".join(f"{r['id']} ({t:%d.%m %H:%M})" for t, r in pairs)


def report_dated(acc, plan):
    if plan["missed"]:
        log(f"[{acc.name}] ПРОПУЩЕНО, час уже минув (не публікую): {ids_of(plan['missed'])}")
        add_problem(acc, f"пропущено за часом: {len(plan['missed'])}")
    if plan["clash"]:
        log(f"[{acc.name}] ЧАС ЗАЙНЯТИЙ іншим постом (не ставлю): {ids_of(plan['clash'])}")
        add_problem(acc, f"час зайнятий: {len(plan['clash'])}")
    if plan["bad"]:
        log(f"[{acc.name}] НЕЗРОЗУМІЛИЙ publish_at: {', '.join(r['id'] for r in plan['bad'])}")
        add_problem(acc, f"незрозумілий час: {len(plan['bad'])}")


def try_post(ui, cfg, acc, row, when, files, topic, place, lead):
    """Ставить один пост. Повертає (стан, файли, тема, місце), стан:
    ok / full / late / failed (точно не заплановано) / unknown (не вдалося перевірити — не повторювати)."""
    text = final_text(row)
    tries = [files]
    if files and not (row.get("media_type") or "").strip():
        tries.append([])                                 # фото не обов'язкове -> ще одна спроба без нього
    for media in tries:
        if when < now_local(cfg) + timedelta(minutes=lead):
            return "late", [], "", ""
        try:
            res = ui.schedule_post(text, when, acc.expected_username, dry=False, media=media,
                                   topic=topic, location=place)
            got = res if isinstance(res, tuple) else ("", "")
            return "ok", media, got[0], got[1]
        except _queue_full():
            ui.discard()
            return "full", [], "", ""
        except Exception as e:
            submitted = getattr(ui, "submitted", True)
            ui.snap("error")
            ui.discard()
            log(f"[{acc.name}] ПОМИЛКА на {when:%d.%m %H:%M} ({row['id']}): {e}")
        state = ui.is_scheduled(text, when, acc.expected_username) if submitted else False
        if state:
            log(f"[{acc.name}] {row['id']} усе ж є у запланованих на {when:%d.%m %H:%M}, повтор не потрібен")
            return "ok", media, topic, place
        if state is None:
            return "unknown", [], "", ""
        if not submitted:
            try:
                ui.open_home()
            except Exception:
                pass
    return "failed", [], "", ""


def _queue_full():
    from .threads_ui import QueueFull
    return QueueFull


def settle_checks(ui, cfg, acc, lg, bank):
    """Пости, про які минулого разу не вдалося дізнатися, чи вони заплановані (result = check).
    Повертає id, які зараз чіпати не можна."""
    blocked, now = set(), now_local(cfg)
    by_id = {r["id"]: r for r in bank}
    for e in [r for r in lg if r.get("result") == "check"]:
        when, row = datetime.fromisoformat(e["scheduled_for"]), by_id.get(e["id"])
        state = ui.is_scheduled(final_text(row), when, acc.expected_username) if row and when > now else None
        if state is None:
            blocked.add(e["id"])
        elif state:
            e["result"] = "scheduled"
            mark_used(row, int(e["run_number"]))
        else:
            e["result"] = "failed"
        if state is not None:
            write_csv(acc.bank, bank, BANK_FIELDS)
            write_csv(acc.log, lg, LOG_FIELDS)
    if blocked:
        log(f"[{acc.name}] перевір у Threads вручну, чи заплановані (сам не повторюю): {', '.join(sorted(blocked))}")
        add_problem(acc, f"перевір вручну: {len(blocked)}")
    return blocked


def fill_account(pw, cfg, acc, dry=False, limit=None):
    from .threads_ui import QueueFull, ThreadsUI, UIError
    note(acc)
    now = now_local(cfg)
    lead = cfg.get("min_lead_minutes", 20)
    lg, bank = read_csv(acc.log), read_csv(acc.bank)
    free = acc.max_scheduled - pending(lg, now)
    need = cfg.get("min_free_slots_to_refill", 4)
    if not dry and free < need:
        log(f"[{acc.name}] у черзі {acc.max_scheduled - free}/{acc.max_scheduled}, поповнення поки не потрібне")
        return
    # спершу треди з точним часом, потім звичайні слоти
    plan = dated_plan(acc, bank, lg, now, lead)
    report_dated(acc, plan)
    dated = plan["ready"]
    slots = [] if acc.hold_undated else plan_slots(
        acc, lg, now, lead, dated_ids={r["id"] for r in bank if is_dated(r)}, reserved=[t for t, _ in dated])
    jobs = [(t, r) for t, r in dated[:max(0, free)]] + [(t, None) for t in slots]
    if limit:
        jobs = jobs[:limit]
    if not jobs:
        log(f"[{acc.name}] вільних слотів немає" + (" (треди без точного часу на паузі: hold_undated)"
                                                       if acc.hold_undated else ""))
        return
    if profile_busy(acc):
        log(f"[{acc.name}] БРАУЗЕР РОБОТА ЗАЙНЯТИЙ іншою роботою. Нічого не зроблено, запусти ще раз за 10 хвилин")
        add_problem(acc, "браузер зайнятий — запусти ще раз за 10 хвилин")
        return
    ctx = launch(pw, cfg, acc, cfg.get("headless", True))
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    LOGS.mkdir(exist_ok=True)
    ui = ThreadsUI(page, LOGS)
    added = 0
    try:
        try:
            ui.open_home()
        except UIError as e:
            log(f"[{acc.name}] {e}")
            add_problem(acc, "Threads не відкрився")
            return
        if not ui.is_logged_in():
            log(f"[{acc.name}] НЕ ЗАЛОГІНЕНО — запусти 'Вхід {acc.name}'")
            add_problem(acc, f"не залогінено — запусти «Вхід {acc.name}»")
            ui.snap("not-logged-in")
            return
        from . import media as M
        spec = M.Spec.from_account(acc)
        if acc.media_dir:
            M.ensure(acc.media_dir, spec)
        skipped = set() if dry else settle_checks(ui, cfg, acc, lg, bank)
        fails = 0
        for when, fixed in jobs:
            if fixed is not None and fixed["id"] in skipped:
                continue
            done = False
            while not done:                                # звичайний слот після помилки пробує наступний тред
                run_no = len(ok_log(lg)) + 1
                if fixed is not None:
                    row, kind = fixed, "точний час"
                    # випадкове медіа до тредів з точним часом не додаємо, лише обов'язкове
                    files, why = ([], "") if not acc.media_dir else M.choose(acc.media_dir, row, 0.0, spec=spec)
                    if files is None:
                        log(f"[{acc.name}] {row['id']} на {when:%d.%m %H:%M} пропущено: {why}")
                        add_problem(acc, "немає потрібного фото")
                        break
                else:
                    waiting = set()                        # чекають фото
                    while True:
                        row, kind = pick(acc, bank, run_no, exclude=skipped | waiting)
                        if row is None:
                            break
                        files, why = ([], "") if not acc.media_dir else M.choose(
                            acc.media_dir, row, 1.0 if dry else acc.media_share, spec=spec)
                        if files is None:                  # пост потребує фото, а його ще немає
                            waiting.add(row["id"])
                            continue
                        break
                    if row is None:
                        log(f"[{acc.name}] база тредів вичерпана — потрібні нові треди")
                        add_problem(acc, "закінчились треди — додай нові")
                        return
                topic = choose_topic(acc, row)
                place = (acc.location if acc.location_share > 0 else "") if dry else choose_location(acc)
                if dry:
                    try:
                        res = ui.schedule_post(final_text(row), when, acc.expected_username, dry=True, media=files,
                                               topic=topic, location=place)
                    except QueueFull:
                        ui.discard()
                        log(f"[{acc.name}] Threads каже, що черга повна (ліміт відкладених) — зупиняюсь")
                        return
                    except Exception as e:
                        ui.snap("error")
                        ui.discard()
                        log(f"[{acc.name}] ПОМИЛКА на {when:%d.%m %H:%M} ({row['id']}): {e}")
                        add_problem(acc, "помилка, деталі в logs/robot.log")
                        return
                    got_topic, got_loc = res if isinstance(res, tuple) else ("", "")
                    media_note = ", ".join(f.name for f in files)
                    log(f"[{acc.name}] ТЕСТ ок: {row['id']} пройшов усі кроки на {when:%d.%m %H:%M}"
                        f"{' з медіа: ' + media_note if files else ''}"
                        f" | тема: {got_topic or ('НЕ ВДАЛОСЬ (' + topic + ')' if topic else '—')}"
                        f" | місце: {got_loc or ('НЕ ВДАЛОСЬ (' + place + ')' if place else '—')} (не збережено)")
                    return
                state, files, got_topic, got_loc = try_post(ui, cfg, acc, row, when, files, topic, place,
                                                            lead if fixed is not None else 5)
                if state == "full":
                    log(f"[{acc.name}] Threads каже, що черга повна (ліміт відкладених) — зупиняюсь")
                    return
                if state == "late":
                    log(f"[{acc.name}] {row['id']}: до {when:%d.%m %H:%M} лишилось замало часу, пропускаю")
                    if fixed is not None:
                        add_problem(acc, "пропущено за часом")
                    break
                if state in ("failed", "unknown"):
                    add_problem(acc, "помилка, деталі в logs/robot.log")
                    skipped.add(row["id"])
                    if state == "unknown":
                        log(f"[{acc.name}] {row['id']}: не вдалося перевірити, чи пост заплановано — не повторюю")
                        lg.append({"scheduled_for": when.isoformat(timespec="minutes"), "id": row["id"],
                                   "run_number": run_no, "added_at": now_local(cfg).isoformat(timespec="seconds"),
                                   "result": "check"})
                        write_csv(acc.log, lg, LOG_FIELDS)
                    fails += 1
                    if fails >= MAX_FAILS:
                        log(f"[{acc.name}] {fails} невдалі пости поспіль — зупиняюсь")
                        return
                    if fixed is not None or state == "unknown":
                        break                              # слот може бути зайнятий -> наступний
                    continue
                fails, done = 0, True
                moved = M.mark_used(acc.media_dir, files, spec) if files else []
                mark_used(row, run_no)
                lg.append({"scheduled_for": when.isoformat(timespec="minutes"), "id": row["id"],
                           "run_number": run_no, "added_at": now_local(cfg).isoformat(timespec="seconds"),
                           "result": "scheduled", "media": "; ".join(moved),
                           "topic": got_topic, "location": got_loc})
                write_csv(acc.bank, bank, BANK_FIELDS)     # записуємо одразу, щоб не задублювати
                write_csv(acc.log, lg, LOG_FIELDS)
                added += 1
                note(acc, added=added, until=when)
                log(f"[{acc.name}] + {row['id']} ({kind}) на {when:%d.%m %H:%M}"
                    f"{' + медіа: ' + ', '.join(moved) if moved else ''}"
                    f"{' | тема: ' + got_topic if got_topic else ''}{' | місце: ' + got_loc if got_loc else ''}")
                if topic and got_topic.lower() != topic.lower():
                    log(f"[{acc.name}] УВАГА: {row['id']} просив тему «{topic}», Threads поставив «{got_topic or '—'}»")
                page.wait_for_timeout(1500)
    finally:
        ctx.close()
        if added:
            log(f"[{acc.name}] додано {added}, нових тредів у базі лишилось {fresh_left(bank, acc)}")


def cmd_plan(cfg, acc):
    """Розклад тредів з точним часом: лише читає файли, браузер не відкриває."""
    now, lg, bank = now_local(cfg), read_csv(acc.log), read_csv(acc.bank)
    plan = dated_plan(acc, bank, lg, now, cfg.get("min_lead_minutes", 20))
    for t, r in plan["ready"]:
        print(f"{t:%d.%m %H:%M} | {r['id']} | збірка {r.get('batch') or '—'} | {r.get('topic') or 'тема авто'}"
              f" | {r.get('theme')}{' | розіграш' if r.get('condition') == 'розіграш' else ''}")
    print(f"{acc.name}: з точним часом {len(plan['ready'])}, у черзі вже {pending(lg, now)}")
    if plan["ready"]:
        print(f"перший {plan['ready'][0][0]:%d.%m %H:%M}, останній {plan['ready'][-1][0]:%d.%m %H:%M}")
    print("пропущені за часом:", ids_of(plan["missed"]) or "немає")
    print("час зайнятий:", ids_of(plan["clash"]) or "немає")
    print("незрозумілий час:", ", ".join(r["id"] for r in plan["bad"]) or "немає")


def cmd_batch(cfg, acc, path, save):
    """check / import збірки. Помилки у файлі зупиняють імпорт, база не змінюється."""
    from . import batches as B
    bank, lg, now = read_csv(acc.bank), read_csv(acc.log), now_local(cfg)
    try:
        number = B.batch_number(acc, bank, path)
        rows, missing = B.read_batch(path)
    except (B.BatchError, OSError) as e:
        print(f"ПОМИЛКА: {e}")
        return 1
    taken = {t for t, _ in dated_plan(acc, bank, lg, now, 0)["ready"]} | {
        datetime.fromisoformat(r["scheduled_for"]) for r in ok_log(lg)}
    err, warn = B.check(rows, missing, bank, taken, now, cfg.get("min_lead_minutes", 20))
    off = [r for r in B.to_bank(rows, number, Path(path).name) if lang_off(acc, r)]
    if off:
        warn.append(f"мову вимкнено для цього акаунта (skip_langs), у чергу не підуть: {len(off)}")
    print(f"{acc.name}, збірка {number}: {len(rows)} тредів, помилок {len(err)}, попереджень {len(warn)}")
    for x in err:
        print("  ПОМИЛКА:", x)
    for x in warn:
        print("  увага:", x)
    if err:
        return 1
    if save:
        write_csv(acc.bank, bank + B.to_bank(rows, number, Path(path).name), BANK_FIELDS)
        log(f"[{acc.name}] збірку {number} додано в базу: {len(rows)} тредів ({Path(path).name})")
    return 0


def cmd_login(pw, cfg, acc):
    ctx = launch(pw, cfg, acc, headless=False)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto("https://www.threads.com/login")
    print(f"Увійди в акаунт {acc.name} у відкритому вікні, потім просто закрий вікно.")
    try:
        page.wait_for_event("close", timeout=0)
    except Exception:
        pass
    try:
        ctx.close()
    except Exception:
        pass


def acquire_lock(path):
    """Замок, який ОС знімає сама, коли процес закривається (навіть хрестиком)."""
    fh = open(path, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fh
    except OSError:
        fh.close()
        return None


class keep_awake:
    """Не дає Windows заснути, поки робот працює (інакше сон обриває заповнення посередині)."""
    def __enter__(self):
        self.ok = False
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
                self.ok = True
            except Exception:
                pass
        return self

    def __exit__(self, *a):
        if self.ok:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)


def by_emptiest_queue(cfg, accs):
    """Спершу акаунт, у якого черга закінчується найраніше: якщо ноут скоро засне, головне встигнути."""
    now = now_local(cfg)
    def key(a):
        try:
            end = queue_end(read_csv(a.log))
        except Exception:
            end = None
        return end.timestamp() if end and end > now else 0
    return sorted(accs, key=key)


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    cfg, accs = load()
    cmd = argv[0] if argv else "run"
    name = argv[1] if len(argv) > 1 else None
    sel = [a for a in accs if a.enabled and (name is None or a.name == name)]
    if cmd == "status":
        return cmd_status(cfg, accs)
    if cmd == "plan":
        for a in sel:
            cmd_plan(cfg, a)
        return 0
    if cmd in ("check", "import") and (len(sel) != 1 or len(argv) < 3):
        print(f'Напиши так: {cmd} "Назва акаунта" файл.csv')
        return 1
    if cmd == "check":
        return cmd_batch(cfg, sel[0], argv[2], save=False)
    if name and not sel:
        print(f"Немає акаунта «{name}»")
        return 1
    limit = int(argv[2]) if cmd == "run" and len(argv) > 2 else None
    LOGS.mkdir(exist_ok=True)
    lock_fh = acquire_lock(LOGS / ".lock")
    if lock_fh is None:
        log("робот уже працює в іншому вікні, вихід")
        return 0
    try:
        if cmd == "import":
            return cmd_batch(cfg, sel[0], argv[2], save=True)
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            log(f"ПОМИЛКА: Playwright не встановлено ({e}). Запусти install.bat")
            return 1
        if cmd == "run":
            sel = by_emptiest_queue(cfg, sel)
        from .notify import toast, summary_text
        notify_on = cfg.get("notify", True) and cmd in ("run", "test")
        RESULTS.clear()
        toast("Threads Robot працює…", "Заповнюю чергу: " + ", ".join(a.name for a in sel) +
              ". Не закривай ноут кілька хвилин.", notify_on)
        with keep_awake(), sync_playwright() as pw:
            for acc in sel:
                if cmd == "login":
                    cmd_login(pw, cfg, acc)
                elif cmd == "test":
                    fill_account(pw, cfg, acc, dry=True, limit=1)
                else:
                    fill_account(pw, cfg, acc, limit=limit)
        if notify_on:
            for acc in sel:
                r = RESULTS.get(acc.name)
                if r and not r.get("until"):
                    end = queue_end(read_csv(acc.log))
                    if end and end > now_local(cfg):
                        r["until"] = end
            toast(*summary_text(RESULTS), notify_on)
    finally:
        lock_fh.close()


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except Exception as e:
        import traceback
        log("КРИТИЧНА ПОМИЛКА: " + "".join(traceback.format_exception(e))[-1500:])
        sys.exit(1)
