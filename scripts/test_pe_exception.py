#!/usr/bin/env python3
"""Execute the linked exception vector and check record-before-IRQ ordering."""
from pathlib import Path
import struct
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'analysis/python-deps'))
from unicorn import Uc, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_MODE_LITTLE_ENDIAN, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.mips_const import UC_MIPS_REG_0, UC_MIPS_REG_PC

binary = (Path(sys.argv[1]) / 'pe-tx.bin').read_bytes()
for notify in (0, 0xb0029018):
    for cause in (0, 0x80000010, 0x28):
        code = bytearray(binary)
        mailbox = 0xa4002000
        for offset, value in ((0x380, mailbox >> 16), (0x384, mailbox & 65535)):
            word = struct.unpack_from('<I', code, offset)[0]
            struct.pack_into('<I', code, offset, word | value)
        cpu = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN)
        for address, size in ((0x1fc00000, 0x10000), (0x04000000, 0x10000), (0x10029000, 0x1000)):
            cpu.mem_map(address, size)
        cpu.mem_write(0x1fc00000, bytes(code))
        cpu.mem_write(0x04002028, struct.pack('<I', notify))
        expected = {13: cause, 14: 0x8fc01234, 8: 0x81234567, 12: 0x80400002}
        writes = []

        def instruction(uc, address, size, unused):
            word = struct.unpack('<I', uc.mem_read(address & 0x1fffffff, 4))[0]
            if word >> 26 == 16 and (word >> 21) & 31 == 0:
                uc.reg_write(UC_MIPS_REG_0 + ((word >> 16) & 31), expected[(word >> 11) & 31])
                uc.reg_write(UC_MIPS_REG_PC, address + 4)

        def write(uc, access, address, size, value, unused):
            writes.append((address, value))
            if address in (0x04002024, 0x10029018):
                actual = struct.unpack('<4I', uc.mem_read(0x04002014, 16))
                assert actual == tuple(expected[r] for r in (13, 14, 8, 12)), actual

        cpu.hook_add(UC_HOOK_CODE, instruction)
        cpu.hook_add(UC_HOOK_MEM_WRITE, write)
        cpu.emu_start(0xbfc00180, 0, count=80)
        assert writes.count((0x04002024, 1)) == 1
        assert writes.count((0x10029018, 1)) == bool(notify)
        if notify:
            assert writes.index((0x04002024, 1)) < writes.index((0x10029018, 1))
        assert all(address in (0x04002014, 0x04002018, 0x0400201c, 0x04002020, 0x04002024, 0x10029018)
                   for address, value in writes)
print('PE exception: Cause/EPC/BadVAddr/Status, zero Cause, branch delay flag, one IRQ after complete record; no DMA writes PASS')
