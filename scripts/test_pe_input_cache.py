#!/usr/bin/env python3
"""Execute NI cached reads across partial lines, wrap and producer snapshots."""
from pathlib import Path
import json
import struct
import sys

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / 'analysis/python-deps'), str(root / 'scripts')]
fixture = root / 'scripts/test_pe_ethernet_prefix.py'
ns = {'__file__': str(fixture)}
exec(compile(fixture.read_text().split('a,b=[Machine')[0], str(fixture), 'exec'), ns)
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.mips_const import UC_MIPS_REG_0, UC_MIPS_REG_PC

B, MB, EPP, NI, BUF, BAR = [ns[x] for x in ('B', 'MB', 'EPP', 'NI', 'BUF', 'BAR')]
directory = sys.argv[1]


def check(start, count, header, append=False):
    machine = ns['Machine'](directory)
    cpu = machine.u
    cpu.mem_map(EPP + 4096, 32768 - 4096)
    cpu.mem_map(BUF + 4096, 0x22000)
    ns['initialize'](cpu, B)
    for index, value in ((2, BAR | 0xa0000000), (25, EPP),
                         (114, 0x7060), (115, 0x7160), (167, 15)):
        machine.put(MB + index * 4, value)
    machine.put(B + 0x11c00, start)
    machine.put(NI + 0x659c, 1 << 24)
    machine.put(NI + 0x7060, (start + count * 8) & 32767)
    cpu.mem_write(B + 0xe408, ns['mac'])
    machine.put(B + 0x11a04, 1)
    machine.put(B + 0xd028, 26 << 16)

    def packet(index):
        address = BUF + index * 2048
        # Alternate DSCP to catch reuse of a cached previous frame.
        frame = ns['mac'] + ns['src'] + bytes((8, 0, 0x45, (index & 7) << 5)) + bytes(48)
        cpu.mem_write(address + 64, bytes(16))
        cpu.mem_write(address + 64 + header, frame)
        if header == 8:
            cpu.mem_write(address + 68, (len(frame) << 15).to_bytes(4, 'big'))
        descriptor = address | 0x50
        length = (1 << 14 | len(frame) + 16) if header == 16 else 0
        cpu.mem_write(EPP + ((start + index * 8) & 32767),
                      struct.pack('<II', descriptor, length))

    for index in range(count + int(append)):
        packet(index)
    invalidated = []
    cached_reads = set()

    def instruction(uc, pc, size, unused):
        word = struct.unpack('<I', uc.mem_read(pc & 0x1fffffff, 4))[0]
        op, reg = word >> 26, (word >> 21) & 31
        offset = (word & 65535) - (65536 if word & 32768 else 0)
        address = (uc.reg_read(UC_MIPS_REG_0 + reg) + offset) & 0xffffffff
        physical = address & 0x1fffffff
        if op == 47:
            assert (word >> 16) & 31 == 0x11
            assert not physical & 31
            invalidated.append(physical)
        if address & 0xe0000000 != 0x80000000:
            return
        if EPP <= physical < EPP + 32768 or BUF <= physical < BUF + 0x20000:
            if op in (0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26):
                assert physical & ~31 in invalidated, ('read before invalidation', hex(physical))
                cached_reads.add(physical & ~31)
            assert op not in (0x28, 0x29, 0x2a, 0x2b, 0x2e), 'input cache line became dirty'

    cpu.hook_add(UC_HOOK_CODE, instruction)
    if append:
        def publish(uc, access, address, size, value, unused):
            machine.put(NI + 0x7060, (start + (count + 1) * 8) & 32767)
            cpu.hook_del(hook)
        hook = cpu.hook_add(UC_HOOK_MEM_READ, publish,
                            begin=EPP + start, end=EPP + start + 3)

    def call():
        for reg, value in ((ns['UC_MIPS_REG_A0'], MB), (ns['UC_MIPS_REG_A1'], B),
                           (ns['UC_MIPS_REG_SP'], B + 0x1fff0)):
            cpu.reg_write(reg, value | 0xa0000000)
        cpu.reg_write(ns['UC_MIPS_REG_RA'], 0x9fc0fff0)
        cpu.emu_start(machine.entry, 0x9fc0fff0, count=300000)
        assert cpu.reg_read(UC_MIPS_REG_PC) == 0x9fc0fff0

    call()
    expected = []
    for index in range(count):
        line = EPP + (((start + index * 8) & 32767) & ~31)
        if not expected or expected[-1] != line:
            expected.append(line)
    assert [a for a in invalidated if EPP <= a < EPP + 32768] == expected
    assert len([a for a in invalidated if BUF <= a < BUF + 0x20000]) == count
    assert struct.unpack('<I', cpu.mem_read(NI + 0x7160, 4))[0] == (start + count * 8) & 32767
    if append:
        invalidated.clear()
        call()
        next_entry = (start + count * 8) & 32767
        assert EPP + (next_entry & ~31) in invalidated
        assert struct.unpack('<I', cpu.mem_read(NI + 0x7160, 4))[0] == (next_entry + 8) & 32767


cases = 0
for header in (8, 16):
    for start in (0, 8, 16, 24, 32744, 32752, 32760):
        for count in (1, 2, 3, 4, 5, 8, 17, 64):
            check(start, count, header)
            cases += 1
    for start in (0, 8, 16, 32760):
        check(start, 1, header, append=True)
        cases += 1
print(json.dumps({'linked_cases': cases, 'partial_line_and_ring_wrap': True,
                  'producer_append_waits_for_next_turn': True, 'input_cache_never_written': True,
                  'scope': 'Actual linked instruction ordering; hardware cache effects require device tests'}))
