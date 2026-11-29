#!/usr/bin/env python3
"""Execute PE cache-maintenance ordering across pause, resume and detach."""
from pathlib import Path
import json
import sys

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / 'analysis/python-deps'), str(root / 'scripts')]
fixture = root / 'scripts/test_pe_tx_publication.py'
ns = {'__file__': str(fixture)}
exec(compile(fixture.read_text().split('for initial_sequence in (0, 15):')[0],
             str(fixture), 'exec'), ns)
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.mips_const import UC_MIPS_REG_0

machine = ns['Machine'](paired=False)
mailbox, base = ns['TXMB'], ns['TX']
flush = ns['SYMBOLS']['pe_cache_flush']
events = []
cctl = 0


def instruction(cpu, address, size, unused):
    global cctl
    word = machine.get(address & 0x1fffffff)
    if word >> 26 == 16 and (word >> 21) & 31 == 4 and (word >> 11) & 31 == 20:
        value = cpu.reg_read(UC_MIPS_REG_0 + ((word >> 16) & 31))
        if not cctl & 512 and value & 512:
            events.append('flush')
        cctl = value


def write(cpu, access, address, size, value, unused):
    if address == mailbox + 16:
        events.append(('ack', value))
    if address == mailbox + 144 * 4:
        events.append(('detach', value))


machine.u.hook_add(UC_HOOK_CODE, instruction)
machine.u.hook_add(UC_HOOK_MEM_WRITE, write)
machine.run('PE1')
assert 'flush' in events
for command in (2, 3, 4, 5):
    events.clear()
    machine.put(mailbox + 12, command)
    machine.run('PE1')
    assert events.index('flush') < events.index(('ack', command)), events
    if not command & 1:
        # ARM can modify private state only after the published pause ACK.
        machine.put(base + 0x15020, 0x12345678)
events.clear()
machine.put(mailbox + 140 * 4, 0)
machine.put(mailbox + 142 * 4, 2)
machine.run('PE1')
assert events.index('flush') < events.index(('detach', 2)), events
print(json.dumps({'pause_resume_ACK_after_DWBInval': 4,
                  'detach_ACK_after_DWBInval': True,
                  'scope': 'Linked instructions and CP0 edge ordering; hardware cache effects checked separately'}))
