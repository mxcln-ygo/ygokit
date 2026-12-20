"""Single source of truth for YGOPro / WindBot / ocgcore paths."""
from __future__ import annotations

import os
from pathlib import Path

YGOKIT_ROOT = Path(__file__).resolve().parents[1]


def _resolve_third_party() -> Path:
    env = os.environ.get("YGOKIT_THIRD_PARTY")
    if env:
        return Path(env).expanduser().resolve()
    local = YGOKIT_ROOT / "third_party"
    if local.exists():
        return local
    sibling = YGOKIT_ROOT.parent / "third_party"
    if sibling.exists():
        return sibling
    return local


THIRD_PARTY_DIR = _resolve_third_party()
YGOPRO_DIR = THIRD_PARTY_DIR / "ygopro"
WINDBOT_DIR = THIRD_PARTY_DIR / "windbot"
CARDS_DB_PATH = YGOPRO_DIR / "cards.cdb"
STRINGS_PATH = YGOPRO_DIR / "strings.conf"
OFFICIAL_SCRIPTS_DIR = YGOPRO_DIR / "script"
OCGCORE_INC_DIR = YGOPRO_DIR / "ocgcore"
OCGCORE_LIB_PATH = YGOPRO_DIR / "bin/release/libocgcore.a"
YGOPRO_BIN_PATH = YGOPRO_DIR / "bin/release/ygopro"
WINDBOT_EXE_PATH = WINDBOT_DIR / "bin/Release/WindBot.exe"
WINDBOT_PATCH_PATH = YGOKIT_ROOT / "patches/windbot-mono.patch"
BRIDGE_SRC_PATH = YGOKIT_ROOT / "csrc/ocgcore_bridge.cpp"
BRIDGE_SO_PATH = YGOKIT_ROOT / "ygokit/libocgcore_bridge.so"
