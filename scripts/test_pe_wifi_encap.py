#!/usr/bin/env python3
"""Execute encapsulated RX frames through the production linked PE."""
import ast
from pathlib import Path
import struct

fixture = Path(__file__).with_name('test_pe_rxq_backpressure.py')
tree = ast.parse(fixture.read_text(), str(fixture))
machine = next(index for index, node in enumerate(tree.body) if isinstance(node, ast.ClassDef) and node.name == 'Machine')
tree.body = tree.body[:machine + 1] + [node for node in tree.body[machine + 1:] if
    (isinstance(node, ast.FunctionDef) and node.name in ('data_frame', 'reorder_peer')) or
    (isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id in ('ap', 'peer', 'dst') for target in node.targets))]
exec(compile(tree, str(fixture), 'exec'))

snap = bytes.fromhex('aaaa03000000')
udp = struct.pack('!HHHH', 5000, 5001, 8, 0)
ip4 = bytes.fromhex('4500001c0000400040110000c0000201c0000202') + udp
ip6 = struct.pack('!IHBB', 6 << 28, 8, 17, 64) + bytes(32) + udp


def session(protocol, payload, version=0x11, code=0, sid=123, length=None):
    size = len(payload) + 2 if length is None else length
    return bytes.fromhex('8864') + struct.pack('!BBHHH', version, code, sid, size, protocol) + payload


def packet(bodies, aggregate):
    header = bytearray(data_frame(0x123, 2)[:34])
    if not aggregate:
        return bytes(header) + snap + bodies[0] + bytes(12)
    header[24] |= 128
    for index, body in enumerate(bodies):
        payload = snap + body
        header += dst + peer + struct.pack('!H', len(payload)) + payload
        if index + 1 != len(bodies):
            header += bytes((-(14 + len(payload))) % 4)
    return bytes(header) + bytes(12)


vlan = bytes.fromhex('81000064')
service = bytes.fromhex('88a800c8')
plain = bytes.fromhex('0800') + ip4
tcp4 = bytes.fromhex('450000280000400040060000c0000201c0000202') + struct.pack('!HHIIHHHH', 5000, 5001, 1, 0, 0x5010, 4096, 0, 0)
positive = [plain, session(0x21, ip4), session(0x57, ip6), vlan + plain,
            service + vlan + session(0x57, ip6), vlan + bytes.fromhex('86dd') + ip6,
            session(0x21, tcp4), vlan + session(0x21, ip4) + bytes(4)]
negative = [session(0xc021, ip4), session(0x21, ip4, code=9), session(0x21, ip4, sid=0),
            session(0x21, ip4, sid=65535), session(0x21, ip4, version=0x21),
            session(0x21, ip4, length=1), session(0x21, ip4, length=100),
            session(0x21, ip4, length=22), session(0x57, ip4), vlan * 3 + plain,
            bytes.fromhex('81000fff') + plain, vlan + bytes.fromhex('0806') + bytes(32), session(0x21, ip4[:6] + b'\x20' + ip4[7:]),
            session(0x57, ip6[:6] + b'\x2c' + ip6[7:]), bytes.fromhex('8863') + bytes(40),
            session(0x57, ip6[:-1]), session(0x21, tcp4[:-1]), session(0x21, ip4[:7] + b'\x01' + ip4[8:]),
            session(0x21, ip4[:24] + b'\0\x09' + ip4[26:]), session(0x21, tcp4[:32] + b'\x40' + tcp4[33:]),
            vlan + bytes.fromhex('0800') + tcp4[:32] + b'\x60' + tcp4[33:]]
for body in positive + negative:
    for aggregate in (False, True):
        model = reorder_peer()
        bodies = [plain, body] if aggregate else [body]
        location, original = model.arrive(packet(bodies, aggregate), True)
        model.capture(); model.process()
        if body in negative:
            assert model.get(MB + 94 * 4) == 1 and model.get(MB + 90 * 4) == 0
            assert bytes(model.u.mem_read(location, len(original))) == original
            assert model.get(ST + 1024) == 1 << 31 | 0x123
            assert model.get(ST + 1028) == 1
        else:
            assert model.get(MB + 94 * 4) == 0 and model.get(MB + 90 * 4) == len(bodies)
            for index, payload in enumerate(bodies):
                address = model.get(NI + index * 8)
                size = model.get(NI + index * 8 + 4) >> 8 & 0x3fff
                assert bytes(model.u.mem_read(address, size)) == dst + peer + payload
print('Linked PE: native, PPPoE, VLAN, QinQ session data retain complete Ethernet bytes; control, invalid and mixed A-MSDUs return intact')
