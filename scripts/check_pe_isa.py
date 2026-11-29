#!/usr/bin/env python3
"""Reject unvalidated MIPS32 SPECIAL2/SPECIAL3 instructions in PE code."""
from pathlib import Path
import struct
import sys


def check(path):
    data = Path(path).read_bytes()
    if data[:7] != b'\x7fELF\x01\x01\x01' or struct.unpack_from('<H', data, 18)[0] != 8:
        raise ValueError('expected a little-endian ELF32 MIPS image')
    section_offset = struct.unpack_from('<I', data, 32)[0]
    section_size, section_count = struct.unpack_from('<HH', data, 46)
    if section_size != 40 or not section_count:
        raise ValueError('missing ELF32 section table')
    failures = []
    for index in range(section_count):
        section = struct.unpack_from('<10I', data, section_offset + index * section_size)
        _, kind, flags, address, offset, size, *_ = section
        if not flags & 4:  # SHF_EXECINSTR: exclude rodata and mailbox contents.
            continue
        if kind != 1 or size % 4 or offset + size > len(data):
            raise ValueError('invalid executable section')
        for at in range(0, size, 4):
            word = struct.unpack_from('<I', data, offset + at)[0]
            if word >> 26 in (0x1c, 0x1f):
                failures.append(f'0x{address + at:08x}: 0x{word:08x}')
    if failures:
        raise ValueError('unvalidated PE SPECIAL2/SPECIAL3 instruction(s):\n' + '\n'.join(failures))


if __name__ == '__main__':
    check(sys.argv[1])
