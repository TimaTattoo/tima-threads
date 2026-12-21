"""Медіа для постів: беремо з папки ВІДІБРАНЕ, використані переносимо в 'використано'."""
import random
import shutil
from datetime import datetime
from pathlib import Path

IMAGE = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic"}
VIDEO = {".mp4", ".mov", ".m4v", ".webm"}
USED = "використано"
GENERAL = "загальне"
# тип_фото з бази -> підпапка
TYPE_MAP = [("вільний ескіз", "ескізи"), ("ескіз", "процес"), ("процес", "процес"),
            ("робот", "роботи"), ("blackwork", "роботи"), ("лерінг", "роботи")]
SUBFOLDERS = ["роботи", "ескізи", "процес", GENERAL]       # за замовчуванням (тату)


class Spec:
    """Налаштування медіа конкретного проєкту (з config.json)."""
    def __init__(self, folders=None, general=None, theme_map=None, reuse=None):
        self.folders = list(folders or SUBFOLDERS)
        self.reuse = set(reuse or [])      # папки, файли з яких не переносяться (лого, постер, мрія)
        self.general = list(general or [GENERAL])
        self.theme_map = {k.lower(): v for k, v in (theme_map or {}).items()}

    @classmethod
    def from_account(cls, acc):
        return cls(getattr(acc, "media_folders", None), getattr(acc, "media_general", None),
                   getattr(acc, "media_theme_map", None), getattr(acc, "media_reuse", None))

    def folder_for_theme(self, theme):
        t = (theme or "").lower()
        for key, sub in self.theme_map.items():
            if key in t:
                return sub
        return None


def folder_for_type(t):
    t = (t or "").lower()
    for key, sub in TYPE_MAP:
        if key in t:
            return sub
    return GENERAL


def ensure(media_dir, spec=None):
    spec = spec or Spec()
    for s in spec.folders + [USED]:
        (Path(media_dir) / s).mkdir(parents=True, exist_ok=True)


def available(media_dir, sub):
    d = Path(media_dir) / sub
    if not d.is_dir():
        return []
    files = [p for p in d.iterdir() if p.is_file() and p.suffix.lower() in IMAGE | VIDEO]
    return sorted(files, key=lambda p: p.stat().st_mtime)      # найстаріші першими


def choose(media_dir, row, share, rng=random, spec=None):
    """Повертає (список файлів, причина). None — пост вимагає медіа, а його немає.
    Пост без обов'язкового фото отримує медіа з імовірністю share: спершу з папки
    його теми (media_theme_map), інакше — найстаріший файл із загальних папок."""
    spec = spec or Spec()
    need_type = (row.get("media_type") or "").strip()
    if need_type:
        n = int(row.get("media_count") or 1)
        files = available(media_dir, need_type)
        if len(files) < n:
            return None, f"немає медіа в папці '{need_type}'"
        if need_type in spec.reuse:
            return rng.sample(files, n), need_type
        return files[:n], need_type
    if share > 0 and rng.random() < share:
        themed = spec.folder_for_theme(row.get("theme"))
        if themed:
            files = available(media_dir, themed)
            if files:
                return files[:1], themed
        pool = [(f, sub) for sub in spec.general for f in available(media_dir, sub)]
        if pool:
            f, sub = min(pool, key=lambda x: x[0].stat().st_mtime)
            return [f], sub
    return [], ""


def mark_used(media_dir, files, spec=None):
    spec = spec or Spec()
    dest = Path(media_dir) / USED / datetime.now().strftime("%Y-%m")
    moved = []
    for f in files:
        if f.parent.name in spec.reuse:          # багаторазові файли лишаються на місці
            moved.append(f.name)
            continue
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / f.name
        i = 1
        while target.exists():
            target = dest / f"{f.stem}_{i}{f.suffix}"
            i += 1
        shutil.move(str(f), str(target))
        moved.append(target.name)
    return moved
