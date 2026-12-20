"""Semantic end-to-end duel testing framework over in-process ocgcore."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .cards import CardDB
from .ocgcore import DUEL_PSEUDO_SHUFFLE, PROCESSOR_END, OcgDuel
from .paths import CARDS_DB_PATH, OFFICIAL_SCRIPTS_DIR, STRINGS_PATH
from .protocol import (
    LOCATION_DECK,
    LOCATION_EXTRA,
    LOCATION_GRAVE,
    LOCATION_HAND,
    LOCATION_MZONE,
    LOCATION_OVERLAY,
    LOCATION_REMOVED,
    LOCATION_SZONE,
    POS_FACEDOWN,
    POS_FACEDOWN_ATTACK,
    POS_FACEDOWN_DEFENSE,
    POS_FACEUP,
    POS_FACEUP_ATTACK,
    POS_FACEUP_DEFENSE,
    STATUS_DISABLED,
    decode_event,
    decode_prompt,
    validate_response,
)

PHASE_CODES = {
    0x01: "DRAW",
    0x02: "STANDBY",
    0x04: "MAIN1",
    0x08: "BATTLE",
    0x10: "BATTLE_STEP",
    0x20: "DAMAGE",
    0x40: "DAMAGE_CAL",
    0x80: "BATTLE_END",
    0x100: "MAIN2",
    0x200: "END",
}

POS_ALIASES = {
    "atk": POS_FACEUP_ATTACK,
    "faceup_atk": POS_FACEUP_ATTACK,
    "faceup_attack": POS_FACEUP_ATTACK,
    "def": POS_FACEUP_DEFENSE,
    "faceup_def": POS_FACEUP_DEFENSE,
    "faceup_defense": POS_FACEUP_DEFENSE,
    "facedown": POS_FACEDOWN_DEFENSE,
    "facedown_def": POS_FACEDOWN_DEFENSE,
    "facedown_defense": POS_FACEDOWN_DEFENSE,
    "facedown_atk": POS_FACEDOWN_ATTACK,
    "faceup": POS_FACEUP,
}


@dataclass(frozen=True)
class CardView:
    code: int
    name: str
    player: int
    location: int
    sequence: int
    position: int
    atk: int
    defense: int
    level: int
    rank: int
    status: int
    overlay: tuple[int, ...]

    @property
    def is_disabled(self) -> bool:
        return bool(self.status & STATUS_DISABLED)

    @property
    def is_faceup(self) -> bool:
        return bool(self.position & POS_FACEUP)

    @property
    def is_facedown(self) -> bool:
        return bool(self.position & POS_FACEDOWN)


class ZoneView(list[CardView]):
    """Live snapshot of cards in one player's zone."""

    def __init__(self, cards: Iterable[CardView], db: CardDB) -> None:
        super().__init__(cards)
        self._db = db

    @property
    def codes(self) -> list[int]:
        return [c.code for c in self]

    @property
    def names(self) -> list[str]:
        return [c.name for c in self]

    def find(self, card: int | str) -> list[CardView]:
        code = self._db.find_code(card)
        return [c for c in self if c.code == code]

    def __contains__(self, item: object) -> bool:
        if isinstance(item, (int, str)):
            try:
                code = self._db.find_code(item)
            except KeyError:
                return False
            return any(c.code == code for c in self)
        return super().__contains__(item)

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, str):
            matches = self.find(key)
            if not matches:
                raise KeyError(f"{key!r} not in zone (have: {self.names})")
            return matches[0]
        return super().__getitem__(key)


class PlayerProxy:
    """Per-player view and semantic action helper bound to a DuelSession."""

    def __init__(self, session: DuelSession, player: int) -> None:
        self.session = session
        self.player = player

    def _zone(self, location: int, *, fzone_only: bool = False, exclude_fzone: bool = False) -> ZoneView:
        raw = self.session._engine.query_zone(self.player, location)
        views: list[CardView] = []
        for seq, item in enumerate(raw):
            if item is None or not item.get("code"):
                continue
            if fzone_only and seq != 5:
                continue
            if exclude_fzone and seq == 5:
                continue
            code = int(item["code"])
            views.append(
                CardView(
                    code=code,
                    name=self.session.db.name(code),
                    player=self.player,
                    location=location,
                    sequence=seq,
                    position=int(item.get("position", 0)),
                    atk=int(item.get("attack", 0)),
                    defense=int(item.get("defense", 0)),
                    level=int(item.get("level", 0)),
                    rank=int(item.get("rank", 0)),
                    status=int(item.get("status", 0)),
                    overlay=tuple(item.get("overlays", ())),
                )
            )
        return ZoneView(views, self.session.db)

    @property
    def hand(self) -> ZoneView:
        return self._zone(LOCATION_HAND)

    @property
    def mzone(self) -> ZoneView:
        return self._zone(LOCATION_MZONE)

    @property
    def szone(self) -> ZoneView:
        return self._zone(LOCATION_SZONE, exclude_fzone=True)

    @property
    def fzone(self) -> ZoneView:
        return self._zone(LOCATION_SZONE, fzone_only=True)

    @property
    def grave(self) -> ZoneView:
        return self._zone(LOCATION_GRAVE)

    @property
    def removed(self) -> ZoneView:
        return self._zone(LOCATION_REMOVED)

    @property
    def deck(self) -> ZoneView:
        return self._zone(LOCATION_DECK)

    @property
    def extra(self) -> ZoneView:
        return self._zone(LOCATION_EXTRA)

    # --- Idle / Battle phase actions ---

    def _do_idle_card(self, action: str, card: int | str, option: str | int | None = None, location: int | None = None) -> None:
        self.session._ensure_idle(self.player)
        code = self.session.db.find_code(card)
        matches = self.session._match_idle_options(action, code, option=option, location=location)
        if not matches:
            self.session._fail(f"P{self.player} cannot {action} {self.session.db.name(code)!r} (option={option!r})")
        self.session._answer_option(matches[0]["id"])

    def summon(self, card: int | str) -> None:
        self._do_idle_card("summon", card)

    def special_summon(self, card: int | str, option: str | int | None = None) -> None:
        self._do_idle_card("special_summon", card, option=option)

    def set_monster(self, card: int | str) -> None:
        self._do_idle_card("set_monster", card)

    def set_spell(self, card: int | str) -> None:
        self._do_idle_card("set_spell", card)

    def change_position(self, card: int | str) -> None:
        self._do_idle_card("change_position", card)

    def activate(self, card: int | str, option: str | int | None = None, location: int | None = None) -> None:
        self._do_idle_card("activate", card, option=option, location=location)

    def to_battle_phase(self) -> None:
        self.session._ensure_idle(self.player)
        self.session._pick_idle_phase_action("battle_phase")

    def to_end_phase(self) -> None:
        self.session._ensure_idle_or_battle(self.player)
        self.session._pick_idle_phase_action("end_phase")

    def end_turn(self) -> None:
        self.to_end_phase()
        self.session.resolve()

    # --- Chain & sub-prompt actions ---

    def chain(self, card: int | str, option: str | int | None = None, location: int | None = None) -> None:
        """Activate a card in SELECT_CHAIN or SELECT_EFFECTYN for this player."""
        self.session.wait_for_chain(self.player)
        p = self.session.prompt
        code = self.session.db.find_code(card)
        if p and p["semantic"] == "effect_yes_no" and p["player"] == self.player:
            if p["card"]["code"] == code:
                self.yes()
                return
            self.session._fail(f"Expected effect_yes_no for {self.session.db.name(code)!r}")
        if not p or p["semantic"] != "chain" or p["player"] != self.player:
            self.session._fail(f"No chain prompt for P{self.player} to chain {self.session.db.name(code)!r}")
        matches = self.session._match_chain_options(code, option=option, location=location)
        if not matches:
            self.session._fail(f"P{self.player} cannot chain {self.session.db.name(code)!r} (option={option!r})")
        self.session._answer_option(matches[0]["id"])

    def has_chain(self, card: int | str, option: str | int | None = None, location: int | None = None) -> bool:
        self.session.wait_for_chain(self.player)
        p = self.session.prompt
        code = self.session.db.find_code(card)
        if not p or p["player"] != self.player:
            return False
        if p["semantic"] == "effect_yes_no":
            return p["card"]["code"] == code
        if p["semantic"] != "chain":
            return False
        return bool(self.session._match_chain_options(code, option=option, location=location))

    def pass_chain(self) -> None:
        p = self.session.prompt
        if not p or p["player"] != self.player:
            return
        if p["semantic"] == "chain":
            pass_opts = [o for o in p["options"] if o.get("action") == "pass"]
            if not pass_opts:
                self.session._fail(f"P{self.player} has forced chain and cannot pass")
            self.session._answer_option(pass_opts[0]["id"])
        elif p["semantic"] == "effect_yes_no":
            self.no()

    def select(self, *cards: int | str, location: int | None = None) -> None:
        """Select one or more cards in select_cards / tribute / select_unselect / select_sum / sort_card."""
        self.session.resolve()
        p = self.session.prompt
        if not p or p["player"] != self.player:
            self.session._fail(f"No card selection prompt for P{self.player}")
        sem = p["semantic"]
        if sem == "select_unselect":
            for target in cards:
                code = self.session.db.find_code(target)
                cur = self.session.prompt
                opt = next(
                    (
                        o
                        for o in cur["options"]
                        if o.get("action") == "select"
                        and o.get("card", {}).get("code") == code
                        and (location is None or o["card"]["location"] == location)
                    ),
                    None,
                )
                if opt is None:
                    self.session._fail(f"P{self.player} cannot select {self.session.db.name(code)!r} in select_unselect")
                self.session._answer_option(opt["id"])
            if self.session.prompt and self.session.prompt["semantic"] == "select_unselect":
                fin = next((o for o in self.session.prompt["options"] if o.get("action") == "finish"), None)
                if fin is not None:
                    self.session._answer_option(fin["id"])
            return

        if sem not in ("select_cards", "tribute", "select_sum", "sort_card"):
            self.session._fail(f"Expected card selection prompt for P{self.player}, got {sem!r}")
        chosen_ids: list[int] = []
        used: set[int] = set()
        for target in cards:
            code = self.session.db.find_code(target)
            opt = next(
                (
                    o
                    for o in p["options"]
                    if o["id"] not in used
                    and o.get("card", {}).get("code") == code
                    and (location is None or o["card"]["location"] == location)
                ),
                None,
            )
            if opt is None:
                self.session._fail(f"P{self.player} cannot select {self.session.db.name(code)!r}")
            used.add(opt["id"])
            chosen_ids.append(opt["id"])
        self.session._submit({"option_ids": chosen_ids})

    def choose_option(self, option: str | int) -> None:
        self.session.resolve()
        p = self.session.prompt
        if not p or p["player"] != self.player or p["semantic"] != "effect_option":
            self.session._fail(f"Expected effect_option prompt for P{self.player}")
        if isinstance(option, int):
            self.session._answer_option(option)
            return
        for o in p["options"]:
            text = self.session.db.decode_description(o["description"])
            if option == text or option.lower() in text.lower():
                self.session._answer_option(o["id"])
                return
        self.session._fail(f"Option {option!r} not found in effect_option")

    def yes(self) -> None:
        self.session._drain_auto_prompts()
        if self.session.prompt and self.session.prompt["semantic"] == "chain":
            self.session.resolve()
        p = self.session.prompt
        if not p or p["player"] != self.player or p["semantic"] not in ("yes_no", "effect_yes_no"):
            self.session._fail(f"Expected yes_no prompt for P{self.player}")
        opt = next(o for o in p["options"] if o.get("answer") is True)
        self.session._answer_option(opt["id"])

    def no(self) -> None:
        self.session._drain_auto_prompts()
        if self.session.prompt and self.session.prompt["semantic"] == "chain":
            self.session.resolve()
        p = self.session.prompt
        if not p or p["player"] != self.player or p["semantic"] not in ("yes_no", "effect_yes_no"):
            self.session._fail(f"Expected yes_no prompt for P{self.player}")
        opt = next(o for o in p["options"] if o.get("answer") is False)
        self.session._answer_option(opt["id"])

    def select_position(self, pos: str | int) -> None:
        p = self.session.prompt
        if not p or p["player"] != self.player or p["semantic"] != "position":
            self.session._fail(f"Expected position prompt for P{self.player}")
        target = POS_ALIASES[pos] if isinstance(pos, str) else pos
        opt = next((o for o in p["options"] if o.get("position") == target), None)
        if opt is None:
            self.session._fail(f"Position {pos!r} not offered")
        self.session._answer_option(opt["id"])


class DuelSession:
    """High-level deterministic E2E duel runner over in-process ocgcore."""

    def __init__(
        self,
        *,
        extra_dbs: Iterable[str | Path] = (),
        extra_script_dirs: Iterable[str | Path] = (),
        extra_strings: Iterable[str | Path] = (),
        base_db: str | Path = CARDS_DB_PATH,
        base_strings: str | Path = STRINGS_PATH,
        base_script_dir: str | Path = OFFICIAL_SCRIPTS_DIR,
        seed: int = 42,
        auto_place: bool = True,
        auto_position: bool = True,
    ) -> None:
        self._extra_dbs = [Path(p) for p in extra_dbs]
        self._extra_script_dirs = [Path(p) for p in extra_script_dirs]
        self._base_db = Path(base_db)
        self._base_script_dir = Path(base_script_dir)
        self._seed = seed
        self.auto_place = auto_place
        self.auto_position = auto_position

        self.db = CardDB(
            base_db,
            base_strings,
            extra_dbs=self._extra_dbs,
            extra_strings=extra_strings,
        )
        self._engine = OcgDuel(
            extra_dbs=self._extra_dbs,
            extra_script_dirs=self._extra_script_dirs,
            base_db=self._base_db,
            base_script_dir=self._base_script_dir,
            seed=seed,
        )
        self.p0 = PlayerProxy(self, 0)
        self.p1 = PlayerProxy(self, 1)

        self.turn: int = 0
        self.turn_player: int = 0
        self.phase: int = 0
        self.ended: bool = False
        self.winner: int | None = None
        self.events: list[dict[str, Any]] = []
        self.prompt: dict[str, Any] | None = None
        self._encoder: Any = None
        self._decision_seq: int = 0

    @classmethod
    def for_deck(cls, deck_dir: str | Path, **kwargs: Any) -> DuelSession:
        """Convenience constructor that auto-discovers *.cdb, script/, strings.conf in a DIY deck folder."""
        root = Path(deck_dir)
        cdbs = sorted(root.glob("*.cdb"))
        script_dirs = [root / "script"] if (root / "script").is_dir() else []
        strings = [root / "strings.conf"] if (root / "strings.conf").is_file() else []
        return cls(extra_dbs=cdbs, extra_script_dirs=script_dirs, extra_strings=strings, **kwargs)

    def close(self) -> None:
        self._engine.close()
        self.db.close()

    def __enter__(self) -> DuelSession:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    @property
    def phase_name(self) -> str:
        return PHASE_CODES.get(self.phase, f"0x{self.phase:x}")

    @property
    def errors(self) -> list[str]:
        return self._engine.errors

    def assert_no_errors(self) -> None:
        errs = self.errors
        assert not errs, f"ocgcore reported Lua/engine errors:\n" + "\n".join(errs)

    def _parse_spec(self, spec: Any, default_pos: int) -> tuple[int, int, list[int]]:
        overlay: list[int] = []
        if isinstance(spec, dict):
            code = self.db.find_code(spec["card"])
            pos_raw = spec.get("pos", default_pos)
            pos = POS_ALIASES[pos_raw] if isinstance(pos_raw, str) else int(pos_raw)
            overlay = [self.db.find_code(x) for x in spec.get("overlay", ())]
            return code, pos, overlay
        if isinstance(spec, tuple):
            code = self.db.find_code(spec[0])
            pos_raw = spec[1]
            pos = POS_ALIASES[pos_raw] if isinstance(pos_raw, str) else int(pos_raw)
            return code, pos, []
        return self.db.find_code(spec), default_pos, []

    def setup(
        self,
        *,
        p0: dict[str, list[Any]] | None = None,
        p1: dict[str, list[Any]] | None = None,
        p0_lp: int = 8000,
        p1_lp: int = 8000,
        draw_count: int = 1,
        extra_lua: str = "",
    ) -> None:
        """Populate an exact board state via Debug.ReloadField* and advance to Turn 1 MAIN1."""
        lines = [
            f"Debug.ReloadFieldBegin({DUEL_PSEUDO_SHUFFLE}, 5)",
            f"Debug.SetPlayerInfo(0, {p0_lp}, 0, {draw_count})",
            f"Debug.SetPlayerInfo(1, {p1_lp}, 0, {draw_count})",
        ]

        def emit_player(pid: int, zones: dict[str, list[Any]] | None) -> None:
            if not zones:
                return
            # Deck: reverse so zones["deck"][0] is on top of Deck.
            for spec in reversed(zones.get("deck", [])):
                code, pos, _ = self._parse_spec(spec, POS_FACEDOWN)
                lines.append(f"Debug.AddCard({code}, {pid}, {pid}, LOCATION_DECK, 0, {pos})")
            for spec in zones.get("hand", []):
                code, pos, _ = self._parse_spec(spec, POS_FACEUP)
                lines.append(f"Debug.AddCard({code}, {pid}, {pid}, LOCATION_HAND, 0, {pos})")
            for seq, spec in enumerate(zones.get("mzone", [])):
                if spec is None:
                    continue
                code, pos, overlay = self._parse_spec(spec, POS_FACEUP_ATTACK)
                lines.append(f"Debug.AddCard({code}, {pid}, {pid}, LOCATION_MZONE, {seq}, {pos})")
                for ov_code in overlay:
                    lines.append(f"Debug.AddCard({ov_code}, {pid}, {pid}, LOCATION_OVERLAY, {seq}, POS_FACEUP)")
            for seq, spec in enumerate(zones.get("szone", [])):
                if spec is None:
                    continue
                code, pos, _ = self._parse_spec(spec, POS_FACEUP)
                lines.append(f"Debug.AddCard({code}, {pid}, {pid}, LOCATION_SZONE, {seq}, {pos})")
            for spec in zones.get("fzone", []):
                code, pos, _ = self._parse_spec(spec, POS_FACEUP)
                lines.append(f"Debug.AddCard({code}, {pid}, {pid}, LOCATION_SZONE, 5, {pos})")
            for spec in zones.get("grave", []):
                code, pos, _ = self._parse_spec(spec, POS_FACEUP)
                lines.append(f"Debug.AddCard({code}, {pid}, {pid}, LOCATION_GRAVE, 0, {pos})")
            for spec in zones.get("removed", []):
                code, pos, _ = self._parse_spec(spec, POS_FACEUP)
                lines.append(f"Debug.AddCard({code}, {pid}, {pid}, LOCATION_REMOVED, 0, {pos})")
            for spec in zones.get("extra", []):
                code, pos, _ = self._parse_spec(spec, POS_FACEDOWN)
                lines.append(f"Debug.AddCard({code}, {pid}, {pid}, LOCATION_EXTRA, 0, {pos})")

        emit_player(0, p0)
        emit_player(1, p1)
        if extra_lua:
            lines.append(extra_lua)
        lines.append("Debug.ReloadFieldEnd()")

        ok = self._engine.preload_lua("\n".join(lines))
        if not ok or self.errors:
            raise RuntimeError(f"Setup Lua failed: {self.errors}")
        self._engine.start((5 << 16) | DUEL_PSEUDO_SHUFFLE)
        self._pump()
        self.resolve()

    def _pump(self) -> None:
        """Advance ocgcore until the next decision prompt or duel end."""
        self.prompt = None
        self._encoder = None
        for _ in range(500):
            if self.ended:
                return
            flags, frames = self._engine.step()
            for raw in frames:
                msg_type = raw[0]
                if msg_type == 1:  # MSG_RETRY
                    self._fail("ocgcore returned MSG_RETRY (invalid response sent)")
                if msg_type == 5:  # MSG_WIN
                    self.ended = True
                    self.winner = raw[1]
                    self.events.append({"type": "win", "winner": raw[1], "reason": raw[2]})
                    continue
                decoded = decode_prompt(raw, self._decision_seq)
                if decoded is not None:
                    self._decision_seq += 1
                    self.prompt, self._encoder = decoded
                    continue
                ev = decode_event(raw)
                if ev["type"] == "new_turn":
                    self.turn += 1
                    self.turn_player = ev["player"]
                elif ev["type"] == "new_phase":
                    self.phase = ev["phase"]
                if ev["type"] != "ignored":
                    self.events.append(ev)
            if self.prompt is not None:
                self._drain_auto_prompts()
                return
            if flags & PROCESSOR_END:
                self.ended = True
                return

    def _drain_auto_prompts(self) -> None:
        """Auto-answer empty chain windows and trivial placement/position prompts."""
        while self.prompt is not None and not self.ended:
            sem = self.prompt["semantic"]
            if sem == "chain" and self.prompt.get("chain_count", 0) == 0:
                pass_opt = next((o for o in self.prompt["options"] if o.get("action") == "pass"), None)
                if pass_opt is not None:
                    self._submit({"option_id": pass_opt["id"]})
                    continue
                return
            if sem == "select_place" and self.auto_place:
                self._submit({"option_ids": [self.prompt["options"][0]["id"]]})
            elif sem == "position" and self.auto_position:
                pref = next(
                    (o for o in self.prompt["options"] if o["position"] == POS_FACEUP_ATTACK),
                    self.prompt["options"][0],
                )
                self._submit({"option_id": pref["id"]})
            else:
                return

    def _submit(self, response: dict[str, Any]) -> None:
        if self.prompt is None or self._encoder is None:
            self._fail("Attempted to submit response with no active prompt")
        payload = {"decision_id": self.prompt["decision_id"], **response}
        raw = self._encoder(payload)
        self._engine.respond_bytes(raw)
        self._pump()

    def _answer_option(self, option_id: int) -> None:
        self._submit({"option_id": option_id})

    def wait_for_chain(self, player: int) -> None:
        """Pass opponent's optional chain prompts until `player` gets a chain prompt or another state."""
        for _ in range(100):
            self._drain_auto_prompts()
            p = self.prompt
            if p is None or self.ended:
                return
            if p["semantic"] == "chain" and p["player"] != player:
                pass_opt = next((o for o in p["options"] if o.get("action") == "pass"), None)
                if pass_opt is None:
                    return
                self._answer_option(pass_opt["id"])
                continue
            return

    def resolve(self, *, stop_on_chain_for: int | None = None) -> None:
        """Auto-pass optional chains until reaching idle/battle, a non-chain prompt, or stop_on_chain_for."""
        for _ in range(200):
            self._drain_auto_prompts()
            p = self.prompt
            if p is None or self.ended:
                return
            if p["semantic"] == "chain":
                if stop_on_chain_for is not None and p["player"] == stop_on_chain_for:
                    return
                pass_opt = next((o for o in p["options"] if o.get("action") == "pass"), None)
                if pass_opt is None:
                    return
                self._answer_option(pass_opt["id"])
            elif p["semantic"] == "effect_yes_no":
                if stop_on_chain_for is not None and p["player"] == stop_on_chain_for:
                    return
                no_opt = next(o for o in p["options"] if o.get("answer") is False)
                self._answer_option(no_opt["id"])
            else:
                return

    def advance_to(self, *, turn: int | None = None, phase: str | None = None, stop_on_chain_for: int | None = None) -> None:
        """Advance phases/turns by passing optional chains and ending phases until target (turn, phase)."""
        target_turn = turn if turn is not None else self.turn
        for _ in range(200):
            self.resolve(stop_on_chain_for=stop_on_chain_for)
            if self.ended:
                return
            if stop_on_chain_for is not None and self.prompt and self.prompt["semantic"] in ("chain", "effect_yes_no") and self.prompt["player"] == stop_on_chain_for:
                if (turn is None or self.turn >= target_turn) and (phase is None or self.phase_name == phase):
                    return
            if self.turn >= target_turn and (phase is None or self.phase_name == phase):
                return
            p = self.prompt
            if p is None:
                return
            if p["semantic"] in ("idle", "battle"):
                if self.turn == target_turn and phase == "BATTLE":
                    bp = next((o for o in p["options"] if o.get("action") == "battle_phase"), None)
                    if bp is not None:
                        self._answer_option(bp["id"])
                        continue
                if self.turn == target_turn and phase == "MAIN2" and p["semantic"] == "battle":
                    mp2 = next((o for o in p["options"] if o.get("action") == "main_phase_2"), None)
                    if mp2 is not None:
                        self._answer_option(mp2["id"])
                        continue
                ep = next((o for o in p["options"] if o.get("action") == "end_phase"), None)
                if ep is not None:
                    self._answer_option(ep["id"])
                    continue
            self._fail(f"Stuck while advancing to turn={target_turn}, phase={phase}")

    def _ensure_idle(self, player: int) -> None:
        self.resolve()
        p = self.prompt
        if not p or p["semantic"] != "idle" or p["player"] != player:
            self._fail(f"Expected idle prompt for P{player}")

    def _ensure_idle_or_battle(self, player: int) -> None:
        self.resolve()
        p = self.prompt
        if not p or p["semantic"] not in ("idle", "battle") or p["player"] != player:
            self._fail(f"Expected idle/battle prompt for P{player}")

    def _pick_idle_phase_action(self, action_name: str) -> None:
        opt = next((o for o in self.prompt["options"] if o.get("action") == action_name), None)
        if opt is None:
            self._fail(f"Phase action {action_name!r} not available")
        self._answer_option(opt["id"])

    def _desc_matches(self, desc_id: int, option: str | int | None) -> bool:
        if option is None:
            return True
        if isinstance(option, int):
            return (desc_id & 0xF) == option
        text = self.db.decode_description(desc_id)
        return option == text or option.lower() in text.lower()

    def _match_idle_options(self, action: str, code: int, *, option: str | int | None = None, location: int | None = None) -> list[dict[str, Any]]:
        res = []
        for o in self.prompt["options"]:
            if o.get("action") != action:
                continue
            card = o.get("card")
            if not card or card["code"] != code:
                continue
            if location is not None and card["location"] != location:
                continue
            if option is not None and not self._desc_matches(card.get("description", 0), option):
                continue
            res.append(o)
        return res

    def _match_chain_options(self, code: int, *, option: str | int | None = None, location: int | None = None) -> list[dict[str, Any]]:
        res = []
        for o in self.prompt["options"]:
            card = o.get("card")
            if not card or card["code"] != code:
                continue
            if location is not None and card["location"] != location:
                continue
            if option is not None and not self._desc_matches(card.get("description", 0), option):
                continue
            res.append(o)
        return res

    # --- Introspection helpers for tests & diagnostics ---

    def available_actions(self, player: int | None = None) -> list[tuple[str, str, str]]:
        p = self.prompt
        if not p or p["semantic"] not in ("idle", "battle"):
            return []
        if player is not None and p["player"] != player:
            return []
        out = []
        for o in p["options"]:
            act = o.get("action", "")
            card = o.get("card")
            if card:
                desc = self.db.decode_description(card["description"]) if "description" in card else ""
                out.append((act, self.db.name(card["code"]), desc))
            else:
                out.append((act, "", ""))
        return out

    def available_chains(self, player: int | None = None) -> list[tuple[str, str]]:
        p = self.prompt
        if not p or p["semantic"] != "chain":
            return []
        if player is not None and p["player"] != player:
            return []
        out = []
        for o in p["options"]:
            card = o.get("card")
            if card:
                out.append((self.db.name(card["code"]), self.db.decode_description(card.get("description", 0))))
        return out

    def available_targets(self) -> list[str]:
        p = self.prompt
        if not p or p["semantic"] not in ("select_cards", "tribute", "select_unselect", "select_sum", "sort_card"):
            return []
        return [self.db.name(o["card"]["code"]) for o in p["options"] if "card" in o]

    def available_options(self) -> list[str]:
        p = self.prompt
        if not p or p["semantic"] != "effect_option":
            return []
        return [self.db.decode_description(o["description"]) for o in p["options"]]

    def _format_prompt_debug(self) -> str:
        p = self.prompt
        if p is None:
            return f"<no prompt> (ended={self.ended}, winner={self.winner})"
        lines = [f"Turn {self.turn} ({self.phase_name}) | P{p['player']} {p['semantic']}"]
        for o in p["options"]:
            card = o.get("card")
            if card:
                desc = f" desc={self.db.decode_description(card['description'])!r}" if "description" in card else ""
                lines.append(
                    f"  [{o['id']}] {o.get('action', '')} {self.db.name(card['code'])} (code={card['code']}, loc=0x{card['location']:x}, seq={card['sequence']}){desc}"
                )
            elif "description" in o:
                lines.append(f"  [{o['id']}] option={self.db.decode_description(o['description'])!r}")
            else:
                lines.append(f"  [{o['id']}] {o}")
        recent = [e["type"] for e in self.events[-10:]]
        lines.append(f"Recent events: {recent}")
        if self.errors:
            lines.append(f"ocgcore errors: {self.errors}")
        return "\n".join(lines)

    def _fail(self, message: str) -> None:
        raise AssertionError(f"{message}\n--- Current Duel Prompt ---\n{self._format_prompt_debug()}")
