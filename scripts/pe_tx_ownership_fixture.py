"""Initialize the native DDR ownership tables used by linked PE tests."""
import re
import struct
from pathlib import Path

_ownership = (Path(__file__).resolve().parents[1] / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/wireless/realtek/rtl_ax_ap/tx-ownership.h').read_text()
NI_ID_BASE = int(re.search(r'^#define RTL_AX_NI_ID_BASE (\d+)$', _ownership, re.M).group(1))
NI_REQUESTS = int(re.search(r'^#define RTL_AX_NI_REQUESTS (\d+)$', _ownership, re.M).group(1))

def initialize(cpu, base, requests=NI_REQUESTS, occupied=0):
    # Stock cache-maintenance completion drains an uncached DDR word at0.
    # Unicorn models the bus read; cache policy is checked on hardware.
    if not any(start <= 0 <= end for start, end, _ in cpu.mem_regions()):
        cpu.mem_map(0, 4096)
    cpu.mem_write(base + 0x39000, struct.pack('<128I', *([10896 | 7 << 16] * 128)))
    cpu.mem_write(base + 0x2e000, struct.pack('<2048H', *range(2048)))
    cpu.mem_write(base + 0x58000, struct.pack('<4095H', *range(4095)))
    cpu.mem_write(base + 0x34000, struct.pack('<10I', occupied, requests, 0, 0, *([1] * 6)))

def map_report(cpu, base, report, request=None):
    tag = (report >> 16) & 4095
    qsel = (report >> 8) & 31
    ring = qsel & 3 if qsel < 8 else 4 if qsel == 0x12 else 5
    request = tag if request is None else request
    cpu.mem_write(base + 0x40000 + (ring * 4096 + tag) * 4, struct.pack('<I', request + 1))
    if NI_ID_BASE <= request < NI_ID_BASE + NI_REQUESTS:
        cpu.mem_write(base + 0x35000 + (request - NI_ID_BASE) * 4, struct.pack('<I', ring << 12 | tag))
