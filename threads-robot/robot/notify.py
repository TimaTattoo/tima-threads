"""Сповіщення Windows (спливає в правому нижньому куті). На інших системах нічого не робить."""
import base64
import os
import subprocess

APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"


def _ps_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def build_script(title, body):
    return (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
        "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$x = $t.GetElementsByTagName('text');"
        f"$x.Item(0).AppendChild($t.CreateTextNode({_ps_quote(title)})) > $null;"
        f"$x.Item(1).AppendChild($t.CreateTextNode({_ps_quote(body)})) > $null;"
        "$n = [Windows.UI.Notifications.ToastNotification]::new($t);"
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier({_ps_quote(APP_ID)}).Show($n)"
    )


def toast(title, body, enabled=True):
    """Показати сповіщення. Ніколи не кидає помилок і не зупиняє робота."""
    if not enabled or os.name != "nt":
        return False
    try:
        enc = base64.b64encode(build_script(title, body[:250]).encode("utf-16-le")).decode()
        subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                          "-WindowStyle", "Hidden", "-EncodedCommand", enc],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def summary_text(results):
    """results: {акаунт: {"added": n, "until": datetime|None, "problem": str}} -> (заголовок, текст)."""
    lines, bad = [], False
    for name, r in results.items():
        part = f"{name}: +{r.get('added', 0)}"
        if r.get("until"):
            part += f", черга до {r['until']:%d.%m %H:%M}"
        if r.get("problem"):
            part += f" — ⚠ {r['problem']}"
            bad = True
        lines.append(part)
    title = "Threads Robot: потрібна увага ⚠" if bad else "Threads Robot: готово ✓"
    return title, "\n".join(lines) or "нічого не робив"
