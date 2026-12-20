import struct
from pathlib import Path

from .decision import DecisionError

# Locations (ocgcore/common.h)
LOCATION_DECK = 0x01
LOCATION_HAND = 0x02
LOCATION_MZONE = 0x04
LOCATION_SZONE = 0x08
LOCATION_GRAVE = 0x10
LOCATION_REMOVED = 0x20
LOCATION_EXTRA = 0x40
LOCATION_OVERLAY = 0x80

# Positions
POS_FACEUP_ATTACK = 0x1
POS_FACEDOWN_ATTACK = 0x2
POS_FACEUP_DEFENSE = 0x4
POS_FACEDOWN_DEFENSE = 0x8
POS_FACEUP = 0x5
POS_FACEDOWN = 0xA

# Query bitmasks (MSG_UPDATE_DATA / MSG_UPDATE_CARD)
QUERY_CODE = 0x1
QUERY_POSITION = 0x2
QUERY_ALIAS = 0x4
QUERY_TYPE = 0x8
QUERY_LEVEL = 0x10
QUERY_RANK = 0x20
QUERY_ATTRIBUTE = 0x40
QUERY_RACE = 0x80
QUERY_ATTACK = 0x100
QUERY_DEFENSE = 0x200
QUERY_BASE_ATTACK = 0x400
QUERY_BASE_DEFENSE = 0x800
QUERY_REASON = 0x1000
QUERY_REASON_CARD = 0x2000
QUERY_EQUIP_CARD = 0x4000
QUERY_TARGET_CARD = 0x8000
QUERY_OVERLAY_CARD = 0x10000
QUERY_COUNTERS = 0x20000
QUERY_OWNER = 0x40000
QUERY_STATUS = 0x80000
QUERY_LSCALE = 0x200000
QUERY_RSCALE = 0x400000
QUERY_LINK = 0x800000

# Status flags
STATUS_DISABLED = 0x0001

# Phases
PHASE_NAMES = {
    0x01: "抽卡阶段",
    0x02: "准备阶段",
    0x04: "主要阶段1",
    0x08: "战斗阶段",
    0x10: "战斗步骤",
    0x20: "伤害步骤",
    0x40: "伤害计算",
    0x80: "战斗阶段结束",
    0x100: "主要阶段2",
    0x200: "结束阶段",
}

DECISION_MESSAGES = set(range(10, 27)) | {132, 140, 141, 142, 143}

# Declare-card filter opcodes (ocgcore/common.h)
OPCODE_ADD = 0x40000000
OPCODE_SUB = 0x40000001
OPCODE_MUL = 0x40000002
OPCODE_DIV = 0x40000003
OPCODE_AND = 0x40000004
OPCODE_OR = 0x40000005
OPCODE_NEG = 0x40000006
OPCODE_NOT = 0x40000007
OPCODE_ISCODE = 0x40000100
OPCODE_ISSETCARD = 0x40000101
OPCODE_ISTYPE = 0x40000102
OPCODE_ISRACE = 0x40000103
OPCODE_ISATTRIBUTE = 0x40000104


def is_declarable(card, opcodes) -> bool:
    """Evaluate ocgcore's MSG_ANNOUNCE_CARD reverse-Polish filter stack on a CardData."""
    if card is None or card.alias or (card.type & 0x4000):  # alias or TYPE_TOKEN
        return False
    stack: list[int] = []
    for op in opcodes:
        if op == OPCODE_ADD and len(stack) >= 2:
            rhs, lhs = stack.pop(), stack.pop()
            stack.append(lhs + rhs)
        elif op == OPCODE_SUB and len(stack) >= 2:
            rhs, lhs = stack.pop(), stack.pop()
            stack.append(lhs - rhs)
        elif op == OPCODE_MUL and len(stack) >= 2:
            rhs, lhs = stack.pop(), stack.pop()
            stack.append(lhs * rhs)
        elif op == OPCODE_DIV and len(stack) >= 2:
            rhs, lhs = stack.pop(), stack.pop()
            stack.append(int(lhs / rhs) if rhs != 0 else 0)
        elif op == OPCODE_AND and len(stack) >= 2:
            rhs, lhs = stack.pop(), stack.pop()
            stack.append(int(bool(lhs and rhs)))
        elif op == OPCODE_OR and len(stack) >= 2:
            rhs, lhs = stack.pop(), stack.pop()
            stack.append(int(bool(lhs or rhs)))
        elif op == OPCODE_NEG and stack:
            stack.append(-stack.pop())
        elif op == OPCODE_NOT and stack:
            stack.append(int(not stack.pop()))
        elif op == OPCODE_ISCODE and stack:
            stack.append(int(card.code == stack.pop()))
        elif op == OPCODE_ISSETCARD and stack:
            stack.append(int(card.is_setcode(stack.pop())))
        elif op == OPCODE_ISTYPE and stack:
            stack.append(card.type & stack.pop())
        elif op == OPCODE_ISRACE and stack:
            stack.append(card.race & stack.pop())
        elif op == OPCODE_ISATTRIBUTE and stack:
            stack.append(card.attribute & stack.pop())
        else:
            stack.append(op)
    return len(stack) == 1 and stack[0] != 0


class Reader:
    def __init__(self, data):
        self.data, self.offset = data, 0

    @property
    def remaining(self):
        return len(self.data) - self.offset

    def read(self, fmt):
        size = struct.calcsize('<' + fmt)
        if self.offset + size > len(self.data):
            raise DecisionError('truncated protocol message')
        values = struct.unpack_from('<' + fmt, self.data, self.offset)
        self.offset += size
        return values[0] if len(values) == 1 else values

    def read_bytes(self, size):
        if self.offset + size > len(self.data):
            raise DecisionError('truncated protocol message')
        chunk = self.data[self.offset : self.offset + size]
        self.offset += size
        return chunk

    def card(self, extra=False):
        code, player, location, sequence = self.read('IBBB')
        result = dict(code=code, player=player, location=location, sequence=sequence)
        if extra:
            result['parameter'] = self.read('B')
        return result

    def loc_info(self):
        player, location, sequence, pos_or_sub = self.read('BBBB')
        return dict(player=player, location=location, sequence=sequence, sub=pos_or_sub)


def _sum_param_values(param):
    o1 = param & 0xFFFF
    o2 = (param >> 16) & 0xFFFF
    return (o1, o2) if o2 and o2 != o1 else (o1,)


def _check_sum_exact(params, target):
    """Exact match check mirroring ocgcore select_sum_check1."""
    reachable = {0}
    for p in params:
        vals = _sum_param_values(p)
        nxt = set()
        for acc in reachable:
            for v in vals:
                if acc + v <= target:
                    nxt.add(acc + v)
        reachable = nxt
        if not reachable:
            return False
    return target in reachable


def _check_sum_ge(params, target):
    """At-least-target without redundant card, mirroring ocgcore mode==1."""
    total_min = 0
    total_max = 0
    smallest = 0x7FFFFFFF
    for p in params:
        vals = _sum_param_values(p)
        lo, hi = min(vals), max(vals)
        total_min += lo
        total_max += hi
        if lo < smallest:
            smallest = lo
    return total_max >= target and (total_min - smallest) < target


def decode_prompt(data, decision_id):
    """Return (normalized request, response encoder), or None for events.

    Unsupported decision types fail explicitly; no strategy fallback is used.
    """
    r = Reader(data)
    msg = r.read('B')
    if msg not in DECISION_MESSAGES:
        return None
    request = dict(decision_id=decision_id, type='select_option', options=[])
    responses = {}

    def option(value, **description):
        identifier = len(request['options'])
        request['options'].append(dict(id=identifier, **description))
        responses[identifier] = struct.pack('<i', value) if isinstance(value, int) else value

    if msg == 23:
        mode = r.read('B')
        player = r.read('B')
    else:
        mode = None
        player = r.read('B')

    request['player'] = player
    request['semantic'] = {
        10: 'battle',
        11: 'idle',
        12: 'effect_yes_no',
        13: 'yes_no',
        14: 'effect_option',
        15: 'select_cards',
        16: 'chain',
        18: 'select_place',
        19: 'position',
        20: 'tribute',
        22: 'select_counter',
        23: 'select_sum',
        24: 'disable_place',
        25: 'sort_card',
        26: 'select_unselect',
        132: 'rock_paper_scissors',
        140: 'announce_race',
        141: 'announce_attribute',
        142: 'announce_card',
        143: 'announce_number',
    }.get(msg, 'unknown')

    if msg in (10, 11):
        groups = 6 if msg == 11 else 2
        labels = ['summon', 'special_summon', 'change_position', 'set_monster', 'set_spell', 'activate'] if msg == 11 else ['activate', 'attack']
        for group in range(groups):
            for index in range(r.read('B')):
                card = r.card()
                if (msg == 11 and group == 5) or (msg == 10 and group == 0):
                    card['description'] = r.read('I')
                elif msg == 10:
                    card['direct_attack'] = r.read('B')
                option((index << 16) | group, action=labels[group], card=card)
        for value, label in ([(6, 'battle_phase'), (7, 'end_phase'), (8, 'shuffle_hand')] if msg == 11 else [(2, 'main_phase_2'), (3, 'end_phase')]):
            if r.read('B'):
                option(value, action=label)
    elif msg in (12, 13):
        if msg == 12:
            request['card'] = r.card(extra=True)
        request['description'] = r.read('I')
        option(0, answer=False)
        option(1, answer=True)
    elif msg == 14:
        for index in range(r.read('B')):
            option(index, description=r.read('I'))
    elif msg in (15, 20):
        cancel, minimum, maximum, count = r.read('BBBB')
        request.update(type='select_cards', min=minimum, max=maximum, cancelable=bool(cancel))
        for index in range(count):
            request['options'].append(dict(id=index, card=r.card(extra=True)))
        if msg == 20:
            request.update(type='select_weighted', min_weight=minimum, max_count=maximum)
            del request['min'], request['max']
            for choice in request['options']:
                choice['weight'] = choice['card']['parameter']
        def encode_cards(response):
            selected = response['option_ids']
            return bytes([len(selected), *selected])
        encoder = encode_cards
    elif msg == 16:
        count, special, hint1, hint2 = r.read('BBII')
        request['chain_count'] = count
        request['special_count'] = special
        request['hint_timing'] = dict(current=hint1, opponent=hint2)
        forced = False
        for index in range(count):
            flag, force = r.read('BB')
            card = r.card(extra=True)
            card['description'] = r.read('I')
            forced |= bool(force)
            option(index, card=card, forced=bool(force), flag=flag)
        if not forced:
            option(-1, action='pass')
    elif msg == 22:
        counter_type, req_count, card_count = r.read('HHB')
        request.update(type='select_counter', counter_type=counter_type, required_count=req_count, cancelable=False)
        for index in range(card_count):
            card = r.card()
            avail = r.read('H')
            request['options'].append(dict(id=index, card=card, available=avail))
        encoder = lambda response: struct.pack(f'<{card_count}H', *response['counts'])
    elif msg == 23:
        acc, minimum, maximum, must_count = r.read('IBBB')
        must_select = []
        for _ in range(must_count):
            card = r.card()
            sum_param = r.read('I')
            must_select.append(dict(card=card, sum_param=sum_param, values=list(_sum_param_values(sum_param))))
        count = r.read('B')
        request.update(
            type='select_sum',
            mode=mode,
            target_sum=acc,
            min=minimum,
            max=maximum if mode == 0 else count,
            must_select=must_select,
            cancelable=False,
        )
        for index in range(count):
            card = r.card()
            sum_param = r.read('I')
            request['options'].append(
                dict(id=index, card=card, sum_param=sum_param, values=list(_sum_param_values(sum_param)))
            )
        def encode_sum(response):
            selected = response['option_ids']
            return bytes([must_count + len(selected), *([0] * must_count), *selected])
        encoder = encode_sum
    elif msg == 25:
        count = r.read('B')
        request.update(type='select_cards', min=count, max=count, ordered=True, cancelable=False)
        for index in range(count):
            request['options'].append(dict(id=index, card=r.card()))
        encoder = lambda response: bytes(response['option_ids'])
    elif msg == 26:
        finishable, cancelable, minimum, maximum = r.read('BBBB')
        request.update(finishable=bool(finishable), selection_min=minimum, selection_max=maximum)
        for selected in (False, True):
            for _ in range(r.read('B')):
                index = len(request['options'])
                option(bytes([1, index]), card=r.card(extra=True), action='unselect' if selected else 'select')
        if finishable or cancelable:
            option(-1, action='finish' if finishable else 'cancel')
    elif msg in (18, 24):
        count, unavailable = r.read('BI')
        request.update(type='select_cards', min=max(1, count), max=max(1, count))
        for bit in range(32):
            sequence = bit % 16
            if sequence == 7 or unavailable & (1 << bit):
                continue
            location = 4 if sequence < 7 else 8
            zone = sequence if sequence < 7 else sequence - 8
            option(bytes([player ^ (bit // 16), location, zone]), location=location, sequence=zone, player=player ^ (bit // 16))
        encoder = lambda response: b''.join(responses[index] for index in response['option_ids'])
    elif msg == 19:
        request['code'], positions = r.read('IB')
        for pos in (1, 2, 4, 8):
            if positions & pos:
                option(pos, position=pos)
    elif msg == 132:
        for value in (1, 2, 3):
            option(value)
    elif msg in (140, 141):
        count, available = r.read('BI')
        request.update(type='select_cards', min=count, max=count, cancelable=False)
        limit = 26 if msg == 140 else 7
        key = 'race' if msg == 140 else 'attribute'
        for idx in range(limit):
            bit = 1 << idx
            if available & bit:
                option(bit, **{key: bit})
        def encode_bits(response):
            mask = 0
            for index in response['option_ids']:
                mask |= request['options'][index][key]
            return struct.pack('<I', mask)
        encoder = encode_bits
    elif msg == 142:
        opcodes = [r.read('I') for _ in range(r.read('B'))]
        request.update(type='announce_card', opcodes=opcodes, cancelable=False)
        encoder = lambda response: struct.pack('<I', response['code'])
    elif msg == 143:
        for index in range(r.read('B')):
            option(index, number=r.read('I'))
    else:
        raise DecisionError(f'unsupported game decision message {msg}')
    if r.offset != len(data):
        raise DecisionError(f'unconsumed bytes in decision {msg}: {len(data) - r.offset}')
    if msg not in (15, 18, 20, 22, 23, 24, 25, 140, 141, 142):
        encoder = lambda response: responses[response['option_id']]
    def checked_encoder(response):
        validate_response(request, response)
        if response.get('cancel'):
            return struct.pack('<i', -1)
        return encoder(response)
    return request, checked_encoder


def validate_response(request, response):
    """Validate policy responses before encoding."""
    if not isinstance(response, dict):
        raise DecisionError('response must be an object')
    if response.get('decision_id') != request['decision_id'] or type(response.get('decision_id')) != type(request['decision_id']):
        raise DecisionError('stale decision_id')
    if response.get('cancel') is True:
        if set(response) != {'decision_id', 'cancel'} or not request.get('cancelable'):
            raise DecisionError('cancel is not allowed')
        return
    if request['type'] == 'announce_card':
        if set(response) != {'decision_id', 'code'}:
            raise DecisionError('expected only decision_id and code')
        code = response.get('code')
        if type(code) is not int or code <= 0:
            raise DecisionError('invalid announced card code')
        return
    if request['type'] == 'select_counter':
        if set(response) != {'decision_id', 'counts'}:
            raise DecisionError('expected only decision_id and counts')
        counts = response.get('counts')
        options = request['options']
        if (not isinstance(counts, list) or len(counts) != len(options)
                or any(type(c) is not int or c < 0 or c > opt['available'] for c, opt in zip(counts, options))
                or sum(counts) != request['required_count']):
            raise DecisionError('invalid counter counts')
        return
    allowed = {o['id'] for o in request['options']}
    if request['type'] in ('select_cards', 'select_weighted', 'select_sum'):
        if set(response) != {'decision_id', 'option_ids'}:
            raise DecisionError('expected only decision_id and option_ids')
        selected = response.get('option_ids')
        if (not isinstance(selected, list) or any(type(item) is not int for item in selected)
                or len(set(selected)) != len(selected) or not set(selected) <= allowed):
            raise DecisionError('invalid card selection')
        if request['type'] == 'select_weighted':
            weights = {item['id']: item['weight'] for item in request['options']}
            if len(selected) > request['max_count'] or sum(weights[i] for i in selected) < request['min_weight']:
                raise DecisionError('invalid tribute weight or count')
        elif request['type'] == 'select_sum':
            must_params = [m['sum_param'] for m in request['must_select']]
            opt_map = {item['id']: item['sum_param'] for item in request['options']}
            all_params = must_params + [opt_map[i] for i in selected]
            if request['mode'] == 0:
                if not request['min'] <= len(selected) <= request['max']:
                    raise DecisionError('invalid sum selection count')
                if not _check_sum_exact(all_params, request['target_sum']):
                    raise DecisionError('selected sum does not equal target')
            else:
                if not _check_sum_ge(all_params, request['target_sum']):
                    raise DecisionError('selected sum constraint not satisfied')
        elif not request['min'] <= len(selected) <= request['max']:
            raise DecisionError('invalid selection count')
    elif set(response) != {'decision_id', 'option_id'} or type(response.get('option_id')) is not int or response['option_id'] not in allowed:
        raise DecisionError('invalid option_id')


def parse_query_card(buf):
    """Parse ClientCard::UpdateInfo payload (excluding leading 4-byte length)."""
    r = Reader(buf)
    flag = r.read('I')
    if flag == 0:
        return None
    info = {'flag': flag}
    if flag & QUERY_CODE:
        info['code'] = r.read('I')
    if flag & QUERY_POSITION:
        raw_pos = r.read('I')
        info['position'] = (raw_pos >> 24) & 0xFF
    if flag & QUERY_ALIAS:
        info['alias'] = r.read('I')
    if flag & QUERY_TYPE:
        info['type'] = r.read('I')
    if flag & QUERY_LEVEL:
        info['level'] = r.read('I')
    if flag & QUERY_RANK:
        info['rank'] = r.read('I')
    if flag & QUERY_ATTRIBUTE:
        info['attribute'] = r.read('I')
    if flag & QUERY_RACE:
        info['race'] = r.read('I')
    if flag & QUERY_ATTACK:
        info['attack'] = r.read('i')
    if flag & QUERY_DEFENSE:
        info['defense'] = r.read('i')
    if flag & QUERY_BASE_ATTACK:
        info['base_attack'] = r.read('i')
    if flag & QUERY_BASE_DEFENSE:
        info['base_defense'] = r.read('i')
    if flag & QUERY_REASON:
        info['reason'] = r.read('I')
    if flag & QUERY_REASON_CARD:
        r.read('I')
    if flag & QUERY_EQUIP_CARD:
        c, l, s, _ = r.read('BBBB')
        info['equip_target'] = dict(player=c, location=l, sequence=s)
    if flag & QUERY_TARGET_CARD:
        count = r.read('I')
        targets = []
        for _ in range(count):
            c, l, s, _ = r.read('BBBB')
            targets.append(dict(player=c, location=l, sequence=s))
        info['target_cards'] = targets
    if flag & QUERY_OVERLAY_CARD:
        count = r.read('I')
        info['overlays'] = [r.read('I') for _ in range(count)]
    if flag & QUERY_COUNTERS:
        count = r.read('I')
        counters = {}
        for _ in range(count):
            ctype, ccount = r.read('HH')
            counters[ctype] = ccount
        info['counters'] = counters
    if flag & QUERY_OWNER:
        info['owner'] = r.read('I')
    if flag & QUERY_STATUS:
        info['status'] = r.read('I')
    if flag & QUERY_LSCALE:
        info['lscale'] = r.read('I')
    if flag & QUERY_RSCALE:
        info['rscale'] = r.read('I')
    if flag & QUERY_LINK:
        info['link'] = r.read('I')
        info['link_marker'] = r.read('I')
    return info


def decode_event(data):
    """Decode non-decision YGOPro game messages (kind==1).

    Returns a dict with 'msg' and 'type'. Decision messages return type='decision'.
    Unlisted cosmetic/auxiliary messages return type='ignored' safely.
    """
    if not data:
        return dict(msg=0, type='ignored')
    r = Reader(data)
    msg = r.read('B')
    if msg in DECISION_MESSAGES:
        return dict(msg=msg, type='decision')
    if msg == 1:
        return dict(msg=msg, type='retry')
    if msg == 2:
        hint_type, player, value = r.read('BBI')
        return dict(msg=msg, type='hint', hint_type=hint_type, player=player, value=value)
    if msg == 4:
        player_type, duel_rule, lp0, lp1, deck0, extra0, deck1, extra1 = r.read('BBiiHHHH')
        return dict(
            msg=msg,
            type='start',
            player=player_type & 0x0F,
            is_observer=bool(player_type & 0xF0),
            duel_rule=duel_rule,
            lp=[lp0, lp1],
            deck_count=[deck0, deck1],
            extra_count=[extra0, extra1],
        )
    if msg == 5:
        winner, reason = r.read('BB')
        return dict(msg=msg, type='win', winner=winner, reason=reason)
    if msg == 6:
        player, location = r.read('BB')
        cards = []
        while r.remaining >= 4:
            chunk_len = r.read('I')
            if chunk_len < 4:
                break
            body = r.read_bytes(chunk_len - 4)
            cards.append(parse_query_card(body) if chunk_len > 8 else None)
        return dict(msg=msg, type='update_data', player=player, location=location, cards=cards)
    if msg == 7:
        player, location, sequence = r.read('BBB')
        chunk_len = r.read('I')
        body = r.read_bytes(chunk_len - 4) if chunk_len >= 4 else b''
        card = parse_query_card(body) if chunk_len > 8 else None
        return dict(msg=msg, type='update_card', player=player, location=location, sequence=sequence, card=card)
    if msg in (30, 42):
        player, count = r.read('BB')
        cards = [r.card() for _ in range(count)]
        for c in cards:
            c['code'] &= 0x7FFFFFFF
        return dict(msg=msg, type='confirm_decktop' if msg == 30 else 'confirm_extratop', player=player, cards=cards)
    if msg == 31:
        player, skip_panel, count = r.read('BBB')
        cards = [r.card() for _ in range(count)]
        return dict(msg=msg, type='confirm_cards', player=player, skip_panel=bool(skip_panel), cards=cards)
    if msg == 32:
        return dict(msg=msg, type='shuffle_deck', player=r.read('B'))
    if msg in (33, 39):
        player, count = r.read('BB')
        codes = [r.read('I') for _ in range(count)]
        return dict(msg=msg, type='shuffle_hand' if msg == 33 else 'shuffle_extra', player=player, codes=codes)
    if msg == 35:
        return dict(msg=msg, type='swap_grave_deck', player=r.read('B'))
    if msg == 36:
        location, count = r.read('BB')
        from_locs = [r.loc_info() for _ in range(count)]
        to_locs = [r.loc_info() for _ in range(count)]
        return dict(msg=msg, type='shuffle_set_card', location=location, from_locs=from_locs, to_locs=to_locs)
    if msg == 38:
        player, sequence, code = r.read('BBI')
        return dict(msg=msg, type='deck_top', player=player, sequence=sequence, code=code & 0x7FFFFFFF)
    if msg == 40:
        return dict(msg=msg, type='new_turn', player=r.read('B'))
    if msg == 41:
        return dict(msg=msg, type='new_phase', phase=r.read('H'))
    if msg == 50:
        code = r.read('I')
        pc, pl, ps, pp = r.read('BBBB')
        cc, cl, cs, cp = r.read('BBBB')
        reason = r.read('I')
        return dict(
            msg=msg,
            type='move',
            code=code,
            prev=dict(player=pc, location=pl, sequence=ps, position=pp),
            curr=dict(player=cc, location=cl, sequence=cs, position=cp),
            reason=reason,
        )
    if msg == 53:
        code, player, location, sequence, prev_pos, curr_pos = r.read('IBBBBB')
        return dict(
            msg=msg,
            type='pos_change',
            code=code,
            player=player,
            location=location,
            sequence=sequence,
            prev_pos=prev_pos,
            curr_pos=curr_pos,
        )
    if msg == 54:
        code, player, location, sequence, pos = r.read('IBBBB')
        return dict(msg=msg, type='set', code=code, player=player, location=location, sequence=sequence, position=pos)
    if msg == 55:
        code1, c1, l1, s1, p1 = r.read('IBBBB')
        code2, c2, l2, s2, p2 = r.read('IBBBB')
        return dict(
            msg=msg,
            type='swap',
            card1=dict(code=code1, player=c1, location=l1, sequence=s1, position=p1),
            card2=dict(code=code2, player=c2, location=l2, sequence=s2, position=p2),
        )
    if msg == 56:
        return dict(msg=msg, type='field_disabled', mask=r.read('I'))
    if msg in (60, 62, 64):
        code, player, location, sequence, pos = r.read('IBBBB')
        kind = {60: 'summoning', 62: 'spsummoning', 64: 'flipsummoning'}[msg]
        return dict(msg=msg, type=kind, code=code, player=player, location=location, sequence=sequence, position=pos)
    if msg in (61, 63, 65):
        kind = {61: 'summoned', 63: 'spsummoned', 65: 'flipsummoned'}[msg]
        return dict(msg=msg, type=kind)
    if msg == 70:
        code, pcc, pcl, pcs, subs, cc, cl, cs, desc, ct = r.read('IBBBBBBBIB')
        return dict(
            msg=msg,
            type='chaining',
            code=code,
            owner_loc=dict(player=pcc, location=pcl, sequence=pcs, sub=subs),
            trigger=dict(player=cc, location=cl, sequence=cs),
            description=desc,
            chain_index=ct,
        )
    if msg in (71, 72, 73, 75, 76):
        kind = {
            71: 'chained',
            72: 'chain_solving',
            73: 'chain_solved',
            75: 'chain_negated',
            76: 'chain_disabled',
        }[msg]
        return dict(msg=msg, type=kind, chain_index=r.read('B'))
    if msg == 74:
        return dict(msg=msg, type='chain_end')
    if msg == 83:
        count = r.read('B')
        targets = [r.loc_info() for _ in range(count)]
        return dict(msg=msg, type='become_target', targets=targets)
    if msg == 90:
        player, count = r.read('BB')
        raw_codes = [r.read('I') for _ in range(count)]
        return dict(
            msg=msg,
            type='draw',
            player=player,
            count=count,
            codes=[c & 0x7FFFFFFF for c in raw_codes],
            revealed=[bool(c & 0x80000000) for c in raw_codes],
        )
    if msg in (91, 92, 94, 100):
        player, amount = r.read('BI')
        kind = {91: 'damage', 92: 'recover', 94: 'lp_update', 100: 'pay_lpcost'}[msg]
        return dict(msg=msg, type=kind, player=player, amount=amount)
    if msg in (93, 96, 97):
        src = r.loc_info()
        dst = r.loc_info()
        kind = {93: 'equip', 96: 'card_target', 97: 'cancel_target'}[msg]
        return dict(msg=msg, type=kind, src=src, dst=dst)
    if msg == 95:
        return dict(msg=msg, type='unequip', src=r.loc_info())
    if msg in (101, 102):
        ctype, player, location, sequence, count = r.read('HBBBH')
        kind = 'add_counter' if msg == 101 else 'remove_counter'
        return dict(msg=msg, type=kind, counter_type=ctype, player=player, location=location, sequence=sequence, count=count)
    if msg == 110:
        attacker = r.loc_info()
        defender = r.loc_info()
        return dict(msg=msg, type='attack', attacker=attacker, defender=defender)
    if msg == 111:
        attacker = r.loc_info()
        aatk, adef, da = r.read('iiB')
        defender = r.loc_info()
        datk, ddef, dd = r.read('iiB')
        return dict(
            msg=msg,
            type='battle',
            attacker=dict(**attacker, attack=aatk, defense=adef, destroyed=bool(da)),
            defender=dict(**defender, attack=datk, defense=ddef, destroyed=bool(dd)),
        )
    if msg == 112:
        return dict(msg=msg, type='attack_disabled')
    if msg == 113:
        return dict(msg=msg, type='damage_step_start')
    if msg == 114:
        return dict(msg=msg, type='damage_step_end')
    if msg in (130, 131):
        player, count = r.read('BB')
        results = [r.read('B') for _ in range(count)]
        return dict(msg=msg, type='toss_coin' if msg == 130 else 'toss_dice', player=player, results=results)
    if msg == 160:
        loc = r.loc_info()
        chtype, value = r.read('BI')
        return dict(msg=msg, type='card_hint', card=loc, hint_type=chtype, value=value)
    if msg == 165:
        player, chtype, value = r.read('BBI')
        return dict(msg=msg, type='player_hint', player=player, hint_type=chtype, value=value)
    return dict(msg=msg, type='ignored')


def load_deck(path):
    main, side, section = [], [], 'main'
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if line == '!side':
            section = 'side'
        elif line.isdecimal():
            (side if section == 'side' else main).append(int(line))
    return struct.pack('<II', len(main), len(side)) + b''.join(struct.pack('<I', code) for code in main + side)
