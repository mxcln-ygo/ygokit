"""Direct in-process ctypes binding for YGOPro's ocgcore engine."""
from __future__ import annotations

import ctypes
import struct
from pathlib import Path
from typing import Iterable

from .paths import BRIDGE_SO_PATH, CARDS_DB_PATH, OFFICIAL_SCRIPTS_DIR
from .protocol import (
    QUERY_ATTACK,
    QUERY_ATTRIBUTE,
    QUERY_BASE_ATTACK,
    QUERY_BASE_DEFENSE,
    QUERY_CODE,
    QUERY_COUNTERS,
    QUERY_DEFENSE,
    QUERY_LEVEL,
    QUERY_OVERLAY_CARD,
    QUERY_OWNER,
    QUERY_POSITION,
    QUERY_RACE,
    QUERY_RANK,
    QUERY_STATUS,
    QUERY_TYPE,
    Reader,
    parse_query_card,
)

PROCESSOR_BUFFER_LEN = 0x0001FFFF
PROCESSOR_WAITING = 0x10000000
PROCESSOR_END = 0x20000000

DUEL_PSEUDO_SHUFFLE = 0x10
DEFAULT_QUERY_FLAG = (
    QUERY_CODE
    | QUERY_POSITION
    | QUERY_TYPE
    | QUERY_LEVEL
    | QUERY_RANK
    | QUERY_ATTRIBUTE
    | QUERY_RACE
    | QUERY_ATTACK
    | QUERY_DEFENSE
    | QUERY_BASE_ATTACK
    | QUERY_BASE_DEFENSE
    | QUERY_OVERLAY_CARD
    | QUERY_COUNTERS
    | QUERY_OWNER
    | QUERY_STATUS
)

_LIB: ctypes.CDLL | None = None


def _get_lib() -> ctypes.CDLL:
    global _LIB
    if _LIB is not None:
        return _LIB
    if not BRIDGE_SO_PATH.exists():
        raise RuntimeError(
            f"ocgcore bridge not found at {BRIDGE_SO_PATH}. Run ygokit/scripts/bootstrap.sh first."
        )
    lib = ctypes.CDLL(str(BRIDGE_SO_PATH))
    lib.ygok_clear_config.argtypes = []
    lib.ygok_clear_config.restype = None

    lib.ygok_add_cdb.argtypes = [ctypes.c_char_p]
    lib.ygok_add_cdb.restype = ctypes.c_int32

    lib.ygok_add_script_dir.argtypes = [ctypes.c_char_p]
    lib.ygok_add_script_dir.restype = None

    lib.ygok_create_duel.argtypes = [ctypes.c_uint32]
    lib.ygok_create_duel.restype = ctypes.c_int64

    lib.ygok_end_duel.argtypes = [ctypes.c_int64]
    lib.ygok_end_duel.restype = None

    lib.ygok_set_player_info.argtypes = [ctypes.c_int64, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32]
    lib.ygok_set_player_info.restype = None

    lib.ygok_new_card.argtypes = [ctypes.c_int64, ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8]
    lib.ygok_new_card.restype = None

    lib.ygok_preload_script_str.argtypes = [ctypes.c_int64, ctypes.c_char_p]
    lib.ygok_preload_script_str.restype = ctypes.c_int32

    lib.ygok_start_duel.argtypes = [ctypes.c_int64, ctypes.c_uint32]
    lib.ygok_start_duel.restype = None

    lib.ygok_process.argtypes = [ctypes.c_int64]
    lib.ygok_process.restype = ctypes.c_uint32

    lib.ygok_get_message.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_int32]
    lib.ygok_get_message.restype = ctypes.c_int32

    lib.ygok_set_responsei.argtypes = [ctypes.c_int64, ctypes.c_int32]
    lib.ygok_set_responsei.restype = None

    lib.ygok_set_responseb.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_int32]
    lib.ygok_set_responseb.restype = None

    lib.ygok_query_field_count.argtypes = [ctypes.c_int64, ctypes.c_uint8, ctypes.c_uint8]
    lib.ygok_query_field_count.restype = ctypes.c_int32

    lib.ygok_query_field_card.argtypes = [ctypes.c_int64, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int32]
    lib.ygok_query_field_card.restype = ctypes.c_int32

    lib.ygok_get_error_count.argtypes = []
    lib.ygok_get_error_count.restype = ctypes.c_int32

    lib.ygok_get_error.argtypes = [ctypes.c_int32]
    lib.ygok_get_error.restype = ctypes.c_char_p

    lib.ygok_clear_errors.argtypes = []
    lib.ygok_clear_errors.restype = None

    _LIB = lib
    return lib


def split_messages(data: bytes) -> list[bytes]:
    """Split a raw ocgcore get_message() byte buffer into individual MSG_* frames.

    Byte layouts mirror ygopro/gframe/single_duel.cpp::Analyze exactly.
    """
    messages: list[bytes] = []
    r = Reader(data)
    while r.remaining > 0:
        start = r.offset
        msg = r.read("B")
        if msg == 1:  # MSG_RETRY
            pass
        elif msg == 2:  # MSG_HINT
            r.read_bytes(6)
        elif msg == 5:  # MSG_WIN
            r.read_bytes(2)
        elif msg == 10:  # MSG_SELECT_BATTLECMD
            r.read("B")
            r.read_bytes(r.read("B") * 11)
            r.read_bytes(r.read("B") * 8 + 2)
        elif msg == 11:  # MSG_SELECT_IDLECMD
            r.read("B")
            for _ in range(5):
                r.read_bytes(r.read("B") * 7)
            r.read_bytes(r.read("B") * 11 + 3)
        elif msg == 12:  # MSG_SELECT_EFFECTYN
            r.read_bytes(13)
        elif msg == 13:  # MSG_SELECT_YESNO
            r.read_bytes(5)
        elif msg == 14:  # MSG_SELECT_OPTION
            r.read("B")
            r.read_bytes(r.read("B") * 4)
        elif msg in (15, 20):  # MSG_SELECT_CARD, MSG_SELECT_TRIBUTE
            r.read_bytes(4)
            r.read_bytes(r.read("B") * 8)
        elif msg == 16:  # MSG_SELECT_CHAIN
            r.read("B")
            count = r.read("B")
            r.read_bytes(9 + count * 14)
        elif msg in (18, 24):  # MSG_SELECT_PLACE, MSG_SELECT_DISFIELD
            r.read_bytes(6)
        elif msg == 19:  # MSG_SELECT_POSITION
            r.read_bytes(6)
        elif msg == 22:  # MSG_SELECT_COUNTER
            r.read_bytes(5)
            r.read_bytes(r.read("B") * 9)
        elif msg == 23:  # MSG_SELECT_SUM
            r.read_bytes(8)
            r.read_bytes(r.read("B") * 11)
            r.read_bytes(r.read("B") * 11)
        elif msg == 25:  # MSG_SORT_CARD
            r.read("B")
            r.read_bytes(r.read("B") * 7)
        elif msg == 26:  # MSG_SELECT_UNSELECT_CARD
            r.read_bytes(5)
            r.read_bytes(r.read("B") * 8)
            r.read_bytes(r.read("B") * 8)
        elif msg in (30, 42):  # MSG_CONFIRM_DECKTOP, MSG_CONFIRM_EXTRATOP
            r.read("B")
            r.read_bytes(r.read("B") * 7)
        elif msg == 31:  # MSG_CONFIRM_CARDS
            r.read_bytes(2)
            r.read_bytes(r.read("B") * 7)
        elif msg in (32, 34, 35, 40):  # SHUFFLE_DECK, REFRESH_DECK, SWAP_GRAVE_DECK, NEW_TURN
            r.read("B")
        elif msg in (33, 39):  # SHUFFLE_HAND, SHUFFLE_EXTRA
            r.read("B")
            r.read_bytes(r.read("B") * 4)
        elif msg == 36:  # MSG_SHUFFLE_SET_CARD
            r.read("B")
            r.read_bytes(r.read("B") * 8)
        elif msg == 37:  # MSG_REVERSE_DECK
            pass
        elif msg == 38:  # MSG_DECK_TOP
            r.read_bytes(6)
        elif msg == 41:  # MSG_NEW_PHASE
            r.read_bytes(2)
        elif msg == 50:  # MSG_MOVE
            r.read_bytes(16)
        elif msg == 53:  # MSG_POS_CHANGE
            r.read_bytes(9)
        elif msg in (54, 60, 62, 64):  # SET, SUMMONING, SPSUMMONING, FLIPSUMMONING
            r.read_bytes(8)
        elif msg == 55:  # MSG_SWAP
            r.read_bytes(16)
        elif msg == 56:  # MSG_FIELD_DISABLED
            r.read_bytes(4)
        elif msg in (61, 63, 65, 74, 112, 113, 114):  # 0-byte notifications
            pass
        elif msg == 70:  # MSG_CHAINING
            r.read_bytes(16)
        elif msg in (71, 72, 73, 75, 76):  # CHAINED, SOLVING, SOLVED, NEGATED, DISABLED
            r.read("B")
        elif msg in (80, 81):  # CARD_SELECTED, RANDOM_SELECTED
            r.read("B")
            r.read_bytes(r.read("B") * 4)
        elif msg == 83:  # MSG_BECOME_TARGET
            r.read_bytes(r.read("B") * 4)
        elif msg == 90:  # MSG_DRAW
            r.read("B")
            r.read_bytes(r.read("B") * 4)
        elif msg in (91, 92, 94, 100):  # DAMAGE, RECOVER, LPUPDATE, PAY_LPCOST
            r.read_bytes(5)
        elif msg in (93, 96, 97, 110):  # EQUIP, CARD_TARGET, CANCEL_TARGET, ATTACK
            r.read_bytes(8)
        elif msg == 95:  # MSG_UNEQUIP
            r.read_bytes(4)
        elif msg in (101, 102):  # ADD_COUNTER, REMOVE_COUNTER
            r.read_bytes(7)
        elif msg == 111:  # MSG_BATTLE
            r.read_bytes(26)
        elif msg == 120:  # MSG_MISSED_EFFECT
            r.read_bytes(8)
        elif msg in (130, 131):  # TOSS_COIN, TOSS_DICE
            r.read("B")
            r.read_bytes(r.read("B"))
        elif msg in (132, 133):  # ROCK_PAPER_SCISSORS, HAND_RES
            r.read("B")
        elif msg in (140, 141):  # ANNOUNCE_RACE, ANNOUNCE_ATTRIB
            r.read_bytes(6)
        elif msg in (142, 143):  # ANNOUNCE_CARD, ANNOUNCE_NUMBER
            r.read("B")
            r.read_bytes(r.read("B") * 4)
        elif msg == 160:  # MSG_CARD_HINT
            r.read_bytes(9)
        elif msg == 162:  # MSG_RELOAD_FIELD
            r.read("B")  # duel_rule
            for _ in range(2):
                r.read_bytes(4)  # lp
                for _ in range(7):  # list_mzone (always 7)
                    if r.read("B"):
                        r.read_bytes(2)
                for _ in range(8):  # list_szone (always 8)
                    if r.read("B"):
                        r.read("B")
                r.read_bytes(6)  # main, hand, grave, remove, extra, extra_p_count
            chain_count = r.read("B")
            r.read_bytes(chain_count * 15)
        elif msg in (163, 164):  # MSG_AI_NAME, MSG_SHOW_HINT
            slen = r.read("H")
            r.read_bytes(slen + 1)
        elif msg == 165:  # MSG_PLAYER_HINT
            r.read_bytes(6)
        elif msg == 170:  # MSG_MATCH_KILL
            r.read_bytes(4)
        else:
            raise ValueError(f"Unknown ocgcore message type: {msg} at offset {start}")
        messages.append(data[start : r.offset])
    return messages


class OcgDuel:
    """Low-level Python wrapper over a live ocgcore duel instance."""

    def __init__(
        self,
        *,
        extra_dbs: Iterable[str | Path] = (),
        extra_script_dirs: Iterable[str | Path] = (),
        base_db: str | Path = CARDS_DB_PATH,
        base_script_dir: str | Path = OFFICIAL_SCRIPTS_DIR,
        seed: int = 42,
    ) -> None:
        self._lib = _get_lib()
        self._lib.ygok_clear_config()
        # Load official CDB first, then DIY CDBs so DIY entries override if IDs overlap.
        if self._lib.ygok_add_cdb(str(base_db).encode()) < 0:
            raise RuntimeError(f"Failed to load base CDB: {base_db}")
        for db in extra_dbs:
            if self._lib.ygok_add_cdb(str(db).encode()) < 0:
                raise RuntimeError(f"Failed to load extra CDB: {db}")
        # Script search order: DIY script dirs first, official script dir fallback.
        for sdir in extra_script_dirs:
            self._lib.ygok_add_script_dir(str(sdir).encode())
        self._lib.ygok_add_script_dir(str(base_script_dir).encode())
        self._pduel = self._lib.ygok_create_duel(seed & 0xFFFFFFFF)
        if not self._pduel:
            raise RuntimeError("ygok_create_duel failed")
        self._buf = ctypes.create_string_buffer(131072)

    def close(self) -> None:
        if getattr(self, "_pduel", 0):
            self._lib.ygok_end_duel(self._pduel)
            self._pduel = 0

    def __del__(self) -> None:
        self.close()

    def set_player_info(self, player: int, lp: int = 8000, start_hand: int = 0, draw_count: int = 1) -> None:
        self._lib.ygok_set_player_info(self._pduel, player, lp, start_hand, draw_count)

    def preload_lua(self, lua_code: str) -> bool:
        return bool(self._lib.ygok_preload_script_str(self._pduel, lua_code.encode("utf-8")))

    def start(self, options: int = (5 << 16) | DUEL_PSEUDO_SHUFFLE) -> None:
        self._lib.ygok_start_duel(self._pduel, options)

    def step(self) -> tuple[int, list[bytes]]:
        res = self._lib.ygok_process(self._pduel)
        length = res & PROCESSOR_BUFFER_LEN
        flags = res & ~PROCESSOR_BUFFER_LEN
        if length <= 0:
            return flags, []
        if length > len(self._buf):
            self._buf = ctypes.create_string_buffer(length + 4096)
        actual = self._lib.ygok_get_message(self._pduel, self._buf, len(self._buf))
        raw = self._buf.raw[:actual]
        return flags, split_messages(raw)

    def respond_bytes(self, data: bytes) -> None:
        self._lib.ygok_set_responseb(self._pduel, data, len(data))

    def respond_int(self, value: int) -> None:
        self._lib.ygok_set_responsei(self._pduel, value)

    def query_zone(self, player: int, location: int, flag: int = DEFAULT_QUERY_FLAG) -> list[dict | None]:
        length = self._lib.ygok_query_field_card(
            self._pduel, player, location, flag, self._buf, len(self._buf)
        )
        raw = self._buf.raw[:length]
        cards: list[dict | None] = []
        off = 0
        while off + 4 <= len(raw):
            chunk_len = struct.unpack_from("<I", raw, off)[0]
            off += 4
            if chunk_len <= 4:
                cards.append(None)
                continue
            body = raw[off : off + chunk_len - 4]
            off += chunk_len - 4
            cards.append(parse_query_card(body) if len(body) >= 4 else None)
        return cards

    @property
    def errors(self) -> list[str]:
        n = self._lib.ygok_get_error_count()
        return [self._lib.ygok_get_error(i).decode("utf-8", errors="replace") for i in range(n)]

    def clear_errors(self) -> None:
        self._lib.ygok_clear_errors()
