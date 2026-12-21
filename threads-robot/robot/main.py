"""Threads Robot — заповнює рідну чергу Threads.

  python -m robot.main run              заповнити чергу (фоново)
  python -m robot.main status           показати стан черги
  python -m robot.main login "Tima Tattoo"   відкрити вікно для входу в акаунт
  python -m robot.main test "Tima Tattoo"    пройти всі кроки на 1 пості, НЕ публікуючи
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .planner import (Account, BANK_FIELDS, LOG_FIELDS, fresh_left, mark_used, pick,
                      pending, plan_slots, queue_end, ok_log, read_csv, write_csv)

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
PROFILES = ROOT / "profiles"


def log(msg):
    LOGS.mkdir(exist_ok=True)
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line)
    with open(LOGS / "robot.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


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
              f" | нових тредів у базі: {fresh_left(bank)}")


def fill_account(pw, cfg, acc, dry=False, limit=None):
    from .threads_ui import QueueFull, ThreadsUI, UIError
    now = now_local(cfg)
    lg, bank = read_csv(acc.log), read_csv(acc.bank)
    free = acc.max_scheduled - pending(lg, now)
    need = cfg.get("min_free_slots_to_refill", 4)
    if not dry and free < need:
        log(f"[{acc.name}] у черзі {acc.max_scheduled - free}/{acc.max_scheduled}, поповнення поки не потрібне")
        return
    slots = plan_slots(acc, lg, now, cfg.get("min_lead_minutes", 20))
    if limit:
        slots = slots[:limit]
    if not slots:
        log(f"[{acc.name}] вільних слотів немає")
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
            return
        if not ui.is_logged_in():
            log(f"[{acc.name}] НЕ ЗАЛОГІНЕНО — запусти 'Вхід {acc.name}'")
            ui.snap("not-logged-in")
            return
        from . import media as M
        spec = M.Spec.from_account(acc)
        if acc.media_dir:
            M.ensure(acc.media_dir, spec)
        run_no = len(ok_log(lg))
        for when in slots:
            run_no += 1
            skipped = set()
            while True:
                row, kind = pick(acc, bank, run_no, exclude=skipped)
                if row is None:
                    break
                files, why = ([], "") if not acc.media_dir else M.choose(acc.media_dir, row, 1.0 if dry else acc.media_share, spec=spec)
                if files is None:                 # пост потребує фото, а його ще немає
                    skipped.add(row["id"])
                    continue
                break
            if row is None:
                log(f"[{acc.name}] база тредів вичерпана — потрібні нові треди")
                break
            try:
                ui.schedule_post(row["text"], when, acc.expected_username, dry=dry, media=files)
            except QueueFull:
                ui.discard()
                log(f"[{acc.name}] Threads каже, що черга повна (ліміт відкладених) — зупиняюсь")
                break
            except (UIError, Exception) as e:
                ui.snap("error")
                ui.discard()
                log(f"[{acc.name}] ПОМИЛКА на {when:%d.%m %H:%M} ({row['id']}): {e}")
                break
            media_note = ", ".join(f.name for f in files)
            if dry:
                log(f"[{acc.name}] ТЕСТ ок: {row['id']} пройшов усі кроки на {when:%d.%m %H:%M}"
                    f"{' з медіа: ' + media_note if files else ''} (не збережено)")
                break
            moved = M.mark_used(acc.media_dir, files, spec) if files else []
            mark_used(row, run_no)
            lg.append({"scheduled_for": when.isoformat(timespec="minutes"), "id": row["id"],
                       "run_number": run_no, "added_at": now_local(cfg).isoformat(timespec="seconds"),
                       "result": "scheduled", "media": "; ".join(moved)})
            write_csv(acc.bank, bank, BANK_FIELDS)     # записуємо одразу, щоб не задублювати
            write_csv(acc.log, lg, LOG_FIELDS)
            added += 1
            log(f"[{acc.name}] + {row['id']} ({kind}) на {when:%d.%m %H:%M}"
                f"{' + медіа: ' + ', '.join(moved) if moved else ''}")
            page.wait_for_timeout(1500)
    finally:
        ctx.close()
    if added:
        log(f"[{acc.name}] додано {added}, нових тредів у базі лишилось {fresh_left(bank)}")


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


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    cfg, accs = load()
    cmd = argv[0] if argv else "run"
    name = argv[1] if len(argv) > 1 else None
    sel = [a for a in accs if a.enabled and (name is None or a.name == name)]
    if cmd == "status":
        return cmd_status(cfg, accs)
    LOGS.mkdir(exist_ok=True)
    lock_fh = acquire_lock(LOGS / ".lock")
    if lock_fh is None:
        log("робот уже працює в іншому вікні, вихід")
        return 0
    try:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            log(f"ПОМИЛКА: Playwright не встановлено ({e}). Запусти install.bat")
            return 1
        with sync_playwright() as pw:
            for acc in sel:
                if cmd == "login":
                    cmd_login(pw, cfg, acc)
                elif cmd == "test":
                    fill_account(pw, cfg, acc, dry=True, limit=1)
                else:
                    fill_account(pw, cfg, acc)
    finally:
        lock_fh.close()


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except Exception as e:
        import traceback
        log("КРИТИЧНА ПОМИЛКА: " + "".join(traceback.format_exception(e))[-1500:])
        sys.exit(1)
