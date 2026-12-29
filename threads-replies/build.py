"""context.json -> comments.json (чистий список для відповідей). Браузер не відкриває."""
import json, re, sys
from datetime import datetime, timezone
sys.stdout.reconfigure(encoding="utf-8")
rows = json.load(open("context.json", encoding="utf-8"))
FLAG = {26: "спам: реклама сервісу homfi.app", 67: "прохання про репост збору", 69: "легкий підкол",
        79: "вже неактуально: далі в цій гілці є новіші повідомлення (див. 78)",
        17: "гілка під чужим постом", 51: "гілка під чужим постом", 73: "гілка під чужим постом"}
MEDIA = {27: "окремою відповіддю додано скрин ескізу: чорно-біла фантастична рослина-хижак із шипами, павутиною й корінням",
         48: "фото грудей і живота з тату: кинджал, напис LOVE, капкан із ланцюгом; тут треба вмістити напис",
         57: "без тексту, 5 картинок: Вай з «Аркейн», велике механічне тату на всю спину",
         60: "без тексту, фото литки: чорне симетричне тату з переплетеними зміями/драконами"}
def clean(t):
    ls = [l.strip() for l in t.split("\n")[1:]]
    if "Ответов пока нет" in ls: ls = ls[:ls.index("Ответов пока нет")]
    return "\n".join(l for l in ls if l and l not in ("Автор", "Перевести", "Смотреть действия", "/")
                     and not re.fullmatch(r"[\d\s.,]+|\d+\s*(ч|мин|дн)\.|\d\d\.\d\d\.\d{4}", l))
out = []
for i, r in enumerate(rows, 1):
    ch = r.get("chain") or []
    pos = next((n for n, x in enumerate(ch) if x["code"] == r["code"]), None)
    before = [{"user": x["user"], "text": clean(x["text"])} for x in ch[:pos]] if pos else [{"user": "_tima.tattoo_", "text": r["parent"]}]
    h = (datetime.now(timezone.utc) - datetime.fromisoformat(r["time"].replace("Z", "+00:00"))).total_seconds() / 3600
    txt = "" if r["comment"].strip() == "Вам ответили" or i in (57, 60) else r["comment"].strip()
    out.append({"n": i, "url": r["url"], "user": r["user"], "time": r["time"], "age": f"{h:.0f} год" if h < 48 else f"{h/24:.0f} дн",
                "post": before[0], "earlier": before[1:], "comment": txt, "media": MEDIA.get(i, ""), "flag": FLAG.get(i, "")})
json.dump(out, open("comments.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(len(out), "порожні без медіа:", [o["n"] for o in out if not o["comment"] and not o["media"]])
for o in out: print(o["n"], o["age"], end="; ")
for n in (3, 27, 54): print("\n", json.dumps(out[n-1], ensure_ascii=False)[:1800])
