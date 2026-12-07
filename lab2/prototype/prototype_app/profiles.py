"""Загрузка и сохранение JSON-профилей моделей оружия."""

from __future__ import annotations

import json
from pathlib import Path

from .models import Profile

BASE_DIR = Path(__file__).resolve().parent.parent
BUILTIN_PROFILES_DIR = BASE_DIR / "profiles"
USER_PROFILES_DIR = BASE_DIR / "user_profiles"


def load_profile(path: Path) -> Profile:
    """Прочитать один JSON-профиль с диска."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return Profile.from_dict(data, path=Path(path))


def load_profiles() -> dict[str, Profile]:
    """Загрузить встроенные профили и поверх них — пользовательские (переопределение по id)."""
    profiles: dict[str, Profile] = {}
    for directory in (BUILTIN_PROFILES_DIR, USER_PROFILES_DIR):
        if not directory.exists():
            continue
        for p in sorted(directory.glob("*.json")):
            prof = load_profile(p)
            profiles[prof.id] = prof
    return profiles


def save_user_profile(profile: Profile) -> Path:
    """Сохранить пользовательский профиль в папку user_profiles."""
    USER_PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    out = USER_PROFILES_DIR / f"{profile.id}.json"
    out.write_text(json.dumps(profile.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    profile.path = out
    return out
