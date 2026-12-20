"""Read-only access to YGOPro cards.cdb (with optional DIY CDB overlays) and strings.conf."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .paths import CARDS_DB_PATH, STRINGS_PATH

DEFAULT_DB_PATH = CARDS_DB_PATH
DEFAULT_STRINGS_PATH = STRINGS_PATH

# Card type bitmasks (ocgcore/common.h)
TYPE_MONSTER = 0x1
TYPE_SPELL = 0x2
TYPE_TRAP = 0x4
TYPE_NORMAL = 0x10
TYPE_EFFECT = 0x20
TYPE_FUSION = 0x40
TYPE_RITUAL = 0x80
TYPE_TRAPMONSTER = 0x100
TYPE_SPIRIT = 0x200
TYPE_UNION = 0x400
TYPE_DUAL = 0x800
TYPE_TUNER = 0x1000
TYPE_SYNCHRO = 0x2000
TYPE_TOKEN = 0x4000
TYPE_QUICKPLAY = 0x10000
TYPE_CONTINUOUS = 0x20000
TYPE_EQUIP = 0x40000
TYPE_FIELD = 0x80000
TYPE_COUNTER = 0x100000
TYPE_FLIP = 0x200000
TYPE_TOON = 0x400000
TYPE_XYZ = 0x800000
TYPE_PENDULUM = 0x1000000
TYPE_SPSUMMON = 0x2000000
TYPE_LINK = 0x4000000
TYPES_EXTRA_DECK = TYPE_FUSION | TYPE_SYNCHRO | TYPE_XYZ | TYPE_LINK

ATTRIBUTES = (
    (0x01, "地"),
    (0x02, "水"),
    (0x04, "炎"),
    (0x08, "风"),
    (0x10, "光"),
    (0x20, "暗"),
    (0x40, "神"),
)

RACES = (
    (0x1, "战士族"),
    (0x2, "魔法师族"),
    (0x4, "天使族"),
    (0x8, "恶魔族"),
    (0x10, "不死族"),
    (0x20, "机械族"),
    (0x40, "水族"),
    (0x80, "炎族"),
    (0x100, "岩石族"),
    (0x200, "鸟兽族"),
    (0x400, "植物族"),
    (0x800, "昆虫族"),
    (0x1000, "雷族"),
    (0x2000, "龙族"),
    (0x4000, "兽族"),
    (0x8000, "兽战士族"),
    (0x10000, "恐龙族"),
    (0x20000, "鱼族"),
    (0x40000, "海龙族"),
    (0x80000, "爬虫类族"),
    (0x100000, "念动力族"),
    (0x200000, "幻神兽族"),
    (0x400000, "创造神族"),
    (0x800000, "幻龙族"),
    (0x1000000, "电子界族"),
    (0x2000000, "幻想魔族"),
)

MONSTER_SUBTYPES = (
    (TYPE_FUSION, "融合"),
    (TYPE_SYNCHRO, "同调"),
    (TYPE_XYZ, "超量"),
    (TYPE_LINK, "连接"),
    (TYPE_RITUAL, "仪式"),
    (TYPE_PENDULUM, "灵摆"),
    (TYPE_TOKEN, "衍生物"),
    (TYPE_SPSUMMON, "特殊召唤"),
    (TYPE_TUNER, "调整"),
    (TYPE_FLIP, "反转"),
    (TYPE_TOON, "卡通"),
    (TYPE_SPIRIT, "灵魂"),
    (TYPE_UNION, "同盟"),
    (TYPE_DUAL, "二重"),
    (TYPE_NORMAL, "通常"),
    (TYPE_EFFECT, "效果"),
)

SPELL_TRAP_SUBTYPES = (
    (TYPE_QUICKPLAY, "速攻"),
    (TYPE_CONTINUOUS, "永续"),
    (TYPE_EQUIP, "装备"),
    (TYPE_FIELD, "场地"),
    (TYPE_RITUAL, "仪式"),
    (TYPE_COUNTER, "反击"),
)

LINK_MARKERS = (
    (0x040, "↖"),
    (0x080, "↑"),
    (0x100, "↗"),
    (0x008, "←"),
    (0x020, "→"),
    (0x001, "↙"),
    (0x002, "↓"),
    (0x004, "↘"),
)


def format_stat(value: int) -> str:
    return "?" if value < 0 else str(value)


def format_attribute(attr: int) -> str:
    names = [label for bit, label in ATTRIBUTES if attr & bit]
    return "/".join(names) if names else "无属性"


def format_race(race: int) -> str:
    names = [label for bit, label in RACES if race & bit]
    return "/".join(names) if names else "未知种族"


def format_link_markers(mask: int) -> str:
    return "".join(arrow for bit, arrow in LINK_MARKERS if mask & bit)


def format_card_type(card_type: int) -> str:
    if card_type & TYPE_MONSTER:
        parts = [label for bit, label in MONSTER_SUBTYPES if card_type & bit]
        return ("/".join(parts) + "怪兽") if parts else "怪兽"
    if card_type & TYPE_SPELL:
        parts = [label for bit, label in SPELL_TRAP_SUBTYPES if card_type & bit]
        return ("".join(parts) if parts else "通常") + "魔法"
    if card_type & TYPE_TRAP:
        parts = [label for bit, label in SPELL_TRAP_SUBTYPES if card_type & bit]
        return ("".join(parts) if parts else "通常") + "陷阱"
    return f"type=0x{card_type:x}"


@dataclass(frozen=True)
class CardData:
    code: int
    name: str
    desc: str
    type: int
    atk: int
    defense: int
    link_marker: int
    level: int
    lscale: int
    rscale: int
    race: int
    attribute: int
    strings: tuple[str, ...]
    alias: int = 0
    setcode: int = 0

    def is_setcode(self, target: int) -> bool:
        settype = target & 0xFFF
        setsubtype = target & 0xF000
        val = self.setcode
        for _ in range(4):
            sc = val & 0xFFFF
            if sc and (sc & 0xFFF) == settype and (sc & setsubtype) == setsubtype:
                return True
            val >>= 16
        return False

    @property
    def is_monster(self) -> bool:
        return bool(self.type & TYPE_MONSTER)

    @property
    def is_spell(self) -> bool:
        return bool(self.type & TYPE_SPELL)

    @property
    def is_trap(self) -> bool:
        return bool(self.type & TYPE_TRAP)

    @property
    def is_extra_deck(self) -> bool:
        return bool(self.type & TYPES_EXTRA_DECK)

    def format_header(self) -> str:
        type_str = format_card_type(self.type)
        if not self.is_monster:
            return f"{self.name} [{type_str}]"
        parts = [type_str, format_attribute(self.attribute), format_race(self.race)]
        if self.type & TYPE_LINK:
            arrows = format_link_markers(self.link_marker)
            parts.append(f"LINK-{self.level}({arrows})" if arrows else f"LINK-{self.level}")
            parts.append(f"ATK {format_stat(self.atk)}")
        else:
            if self.type & TYPE_XYZ:
                parts.append(f"☆{self.level}")
            else:
                parts.append(f"★{self.level}")
            if self.type & TYPE_PENDULUM:
                parts.append(f"刻度{self.lscale}/{self.rscale}")
            parts.append(f"ATK {format_stat(self.atk)} / DEF {format_stat(self.defense)}")
        return f"{self.name} [{' | '.join(parts)}]"

    def format_full(self) -> str:
        text = self.desc.strip()
        if not text:
            return self.format_header()
        return f"{self.format_header()}\n{text}"


def parse_ydk(path: str | Path) -> tuple[list[int], list[int], list[int]]:
    """Return (main, extra, side) card code lists from a .ydk file."""
    main: list[int] = []
    extra: list[int] = []
    side: list[int] = []
    section = "main"
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line == "#main":
            section = "main"
        elif line == "#extra":
            section = "extra"
        elif line == "!side":
            section = "side"
        elif line.isdecimal():
            code = int(line)
            if section == "main":
                main.append(code)
            elif section == "extra":
                extra.append(code)
            else:
                side.append(code)
    return main, extra, side


class CardDB:
    """Cached read-only query interface over cards.cdb (plus optional overlays) and strings.conf."""

    def __init__(
        self,
        db_path: str | Path = DEFAULT_DB_PATH,
        strings_path: str | Path = DEFAULT_STRINGS_PATH,
        *,
        extra_dbs: Iterable[str | Path] = (),
        extra_strings: Iterable[str | Path] = (),
    ) -> None:
        self.db_path = Path(db_path)
        self.strings_path = Path(strings_path)
        # Overlay order: extra_dbs (DIY) take precedence over base db_path.
        db_paths = [Path(p) for p in extra_dbs] + [self.db_path]
        self._conns = [
            sqlite3.connect(f"file:{p}?mode=ro", uri=True, check_same_thread=False)
            for p in db_paths
        ]
        self._cache: dict[int, CardData | None] = {}
        self._name_cache: dict[str, int] = {}
        self.system: dict[int, str] = {}
        self.counters: dict[int, str] = {}
        self.victory: dict[int, str] = {}
        self.setnames: dict[int, str] = {}
        self._load_strings(self.strings_path)
        for sp in extra_strings:
            self._load_strings(Path(sp))

    def close(self) -> None:
        for conn in self._conns:
            conn.close()

    def __enter__(self) -> CardDB:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _load_strings(self, path: Path) -> None:
        if not path.exists():
            return
        for raw in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            line = raw.strip()
            if not line.startswith("!"):
                continue
            parts = line.split(None, 2)
            if len(parts) < 3:
                continue
            tag, key_str, text = parts
            try:
                key = int(key_str, 0)
            except ValueError:
                continue
            if tag == "!system":
                self.system[key] = text
            elif tag == "!counter":
                self.counters[key] = text
            elif tag == "!victory":
                self.victory[key] = text
            elif tag == "!setname":
                self.setnames[key] = text

    def get(self, code: int) -> CardData | None:
        if code <= 0:
            return None
        if code in self._cache:
            return self._cache[code]
        row = None
        for conn in self._conns:
            row = conn.execute(
                """
                SELECT d.id, t.name, t.desc, d.type, d.atk, d.def, d.level, d.race, d.attribute,
                       d.alias, d.setcode,
                       t.str1, t.str2, t.str3, t.str4, t.str5, t.str6, t.str7, t.str8,
                       t.str9, t.str10, t.str11, t.str12, t.str13, t.str14, t.str15, t.str16
                FROM datas d
                JOIN texts t ON d.id = t.id
                WHERE d.id = ?
                """,
                (code,),
            ).fetchone()
            if row is not None:
                break
        if row is None:
            self._cache[code] = None
            return None
        card_type = int(row[3])
        atk = int(row[4])
        raw_def = int(row[5])
        raw_level = int(row[6])
        if card_type & TYPE_LINK:
            link_marker = raw_def
            defense = 0
        else:
            link_marker = 0
            defense = raw_def
        card = CardData(
            code=int(row[0]),
            name=(row[1] or "").strip(),
            desc=(row[2] or "").replace("\r\n", "\n").strip(),
            type=card_type,
            atk=atk,
            defense=defense,
            link_marker=link_marker,
            level=raw_level & 0xFF,
            lscale=(raw_level >> 24) & 0xFF,
            rscale=(raw_level >> 16) & 0xFF,
            race=int(row[7]),
            attribute=int(row[8]),
            alias=int(row[9] or 0),
            setcode=int(row[10] or 0),
            strings=tuple((s or "").replace("\r\n", "\n").strip() for s in row[11:27]),
        )
        self._cache[code] = card
        if card.name:
            self._name_cache.setdefault(card.name, card.code)
        return card

    def find_code(self, name_or_code: int | str) -> int:
        """Resolve an exact card name or numeric card code to its integer card ID."""
        if isinstance(name_or_code, int):
            return name_or_code
        if name_or_code in self._name_cache:
            return self._name_cache[name_or_code]
        for conn in self._conns:
            row = conn.execute(
                "SELECT id FROM texts WHERE name = ? LIMIT 1",
                (name_or_code,),
            ).fetchone()
            if row is not None:
                code = int(row[0])
                self._name_cache[name_or_code] = code
                return code
        raise KeyError(f"Card not found in CardDB: {name_or_code!r}")

    def name(self, code: int) -> str:
        if code <= 0:
            return "未知卡"
        card = self.get(code)
        return card.name if card else f"卡#{code}"

    def decode_description(self, desc: int) -> str:
        if desc == 0:
            return "默认效果"
        if 0 < desc <= 2047:
            return self.system.get(desc) or f"desc={desc}"
        card_code = (desc >> 4) & 0x0FFFFFFF
        str_idx = desc & 0xF
        card = self.get(card_code)
        if card:
            if str_idx < len(card.strings) and card.strings[str_idx]:
                return card.strings[str_idx]
            return f"效果#{str_idx + 1}"
        return f"desc={desc}"

    def decode_hint_selectmsg(self, value: int) -> str:
        if value <= 0:
            return ""
        if value <= 2047:
            return self.system.get(value) or f"hint={value}"
        return self.decode_description(value)

    def decode_counter(self, counter_id: int) -> str:
        return self.counters.get(counter_id) or f"指示物(0x{counter_id:x})"

    def decode_victory(self, reason: int) -> str:
        return self.victory.get(reason) or f"reason={reason}"
