"""Client adapter for the pinned YGOPro 0x1362 protocol (single duels)."""
import json
import socket
import struct
import time
import queue
import threading
from pathlib import Path
from .decision import DecisionError, DecisionPolicy
from .protocol import Reader, decode_prompt, load_deck, validate_response


def run_client(host, port, deck, seed, output, name='Player', timeout=120, max_decisions=10000, *, policy: DecisionPolicy):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    agent = policy
    result = dict(status='error', seed=seed, decisions=0)
    start_time = time.monotonic()
    deadline = start_time + timeout
    ready, is_host, started, player = set(), False, False, None
    lobby_decisions = 0
    with (output / 'events.jsonl').open('w') as log:
        def record(event):
            log.write(json.dumps(event) + '\n')
            log.flush()
        try:
            with socket.create_connection((host, port), timeout=5) as sock:
                send_lock = threading.Lock()
                packets = queue.Queue()
                stopped = threading.Event()
                transport = {'player': None, 'engine_deadline': float('inf')}
                def send(kind, data=b''):
                    packet = bytes([kind]) + data
                    with send_lock:
                        sock.sendall(struct.pack('<H', len(packet)) + packet)
                def read_packets():
                    buffer = bytearray()
                    sock.settimeout(.5)
                    try:
                        while not stopped.is_set():
                            try:
                                part = sock.recv(65536)
                            except socket.timeout:
                                continue
                            if not part:
                                raise EOFError('server disconnected before duel end')
                            buffer.extend(part)
                            while len(buffer) >= 2:
                                length = struct.unpack_from('<H', buffer)[0]
                                if len(buffer) < length + 2:
                                    break
                                packet = bytes(buffer[2:2+length])
                                del buffer[:2+length]
                                if not packet:
                                    raise DecisionError('empty packet')
                                if packet[0] == 1 and len(packet)>2 and packet[1] == 4:
                                    transport['player'] = packet[2] & 15
                                if packet[0] == 0x18:
                                    # STOC_TimeLimit is uint8 player, padding, uint16 seconds.
                                    if len(packet) < 5:
                                        raise DecisionError('truncated time limit')
                                    if packet[1] == transport['player']:
                                        transport['engine_deadline'] = time.monotonic() + struct.unpack_from('<H', packet, 3)[0]
                                        send(0x15)
                                    packets.put(('control', packet))
                                else:
                                    packets.put(('packet', packet))
                    except Exception as error:
                        if not stopped.is_set():
                            packets.put(('error', error))
                reader = threading.Thread(target=read_packets, daemon=True)
                reader.start()
                def decide(request):
                    if hasattr(agent, 'decision_timeout'):
                        agent.deadline = min(deadline, transport['engine_deadline'], time.monotonic()+agent.decision_timeout)
                    response = agent.decide(request)
                    if time.monotonic() >= min(deadline, transport['engine_deadline']):
                        raise TimeoutError('decision exceeded duel or server deadline')
                    validate_response(request, response)
                    # Control packets have already been handled by the reader.
                    with packets.mutex:
                        stale = any(kind != 'control' for kind, _ in packets.queue)
                    if stale:
                        raise DecisionError('server changed while deciding; stale response rejected')
                    return response
                send(0x10, name.encode('utf-16le')[:38].ljust(40, b'\0'))
                send(0x12, struct.pack('<H2xI', 0x1362, 0) + bytes(40))
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError('duel deadline exceeded')
                    try:
                        packet_kind, packet = packets.get(timeout=remaining)
                    except queue.Empty:
                        raise TimeoutError('duel deadline exceeded') from None
                    if packet_kind == 'error':
                        raise packet
                    if not packet:
                        raise DecisionError('empty packet')
                    kind, data = packet[0], packet[1:]
                    record(dict(event='packet', kind=kind, data=data.hex()))
                    if kind == 0x12:
                        send(2, load_deck(deck))
                    elif kind == 0x13:
                        is_host = bool(data[0] & 0xf0)
                        send(0x22)
                    elif kind == 0x21:
                        seat, state = data[0] >> 4, data[0] & 15
                        if state == 9:
                            ready.add(seat)
                        else:
                            ready.discard(seat)
                        if is_host and ready >= {0, 1} and not started:
                            send(0x25)
                            started = True
                    elif kind in (3, 4):
                        # Lobby choices also use the policy, not a fixed heuristic.
                        values = [1, 2, 3] if kind == 3 else [0, 1]
                        lobby_decisions += 1
                        request = dict(decision_id=f'lobby-{kind}-{lobby_decisions}', type='select_option', semantic='rock_paper_scissors' if kind == 3 else 'choose_turn_order', options=[dict(id=v, meaning=({1:'rock',2:'paper',3:'scissors'} if kind==3 else {0:'go_second',1:'go_first'})[v]) for v in values])
                        response = decide(request)
                        send(kind, bytes([response['option_id']]))
                        if hasattr(agent, 'submitted'):
                            agent.submitted(request, response)
                    elif kind == 0x18:
                        pass
                    elif kind == 2:
                        raise DecisionError(f'server error: {data.hex()}')
                    elif kind == 0x17:
                        (output / 'replay.yrp').write_bytes(data)
                    elif kind == 0x16:
                        if 'winner' not in result:
                            raise DecisionError('duel ended without engine winner message')
                        result['status'] = 'completed'
                        break
                    elif kind == 1:
                        if hasattr(agent, 'observe'):
                            agent.observe(data)
                        if data[0] == 1:
                            raise DecisionError('ocgcore rejected last response (MSG_RETRY)')
                        if data[0] == 4:
                            player = data[1] & 15
                            result['player'] = player
                        if data[0] == 5:
                            result.update(winner=data[1], reason=data[2], outcome='draw' if data[1] == 2 else ('win' if data[1] == player else 'loss'))
                        prompt = decode_prompt(data, result['decisions'])
                        if prompt:
                            if result['decisions'] >= max_decisions:
                                raise TimeoutError('decision limit exceeded')
                            request, encode = prompt
                            response = decide(request)
                            wire = encode(response)
                            record(dict(event='decision', request=request, response=response, wire=wire.hex()))
                            send(1, wire)
                            if hasattr(agent, 'submitted'):
                                agent.submitted(request, response)
                            result['decisions'] += 1
        except Exception as error:
            result.update(status='truncated' if isinstance(error, TimeoutError) else 'error', error=str(error))
        if 'stopped' in locals():
            stopped.set()
            reader.join(timeout=1)
        result['elapsed_seconds'] = round(time.monotonic() - start_time, 3)
        if hasattr(agent, 'finish'):
            agent.finish(result)
        (output / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    return result
