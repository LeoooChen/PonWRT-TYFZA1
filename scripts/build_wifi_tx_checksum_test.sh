#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Build only; load explicitly on the matching board kernel.
set -euo pipefail
P=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
OUT=${1:-$P/artifacts/wifi-tx-checksum-test}
REF=${2:-}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
exec 9>"$P/artifacts/openwrt-world.lock"
flock 9
KERNEL=$(python3 "$P/port/tools/project_paths.py" --kernel-directory "$P/sources/openwrt")
cp "$P/tools/test_wifi_tx_checksum.c" "$OUT/"
python3 - "$P" "$OUT" "$REF" <<'PY'
from pathlib import Path
import subprocess,sys
root,out,ref=Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3]
path='port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/wireless/realtek/rtl_ax_ap/tx.c'
source=subprocess.check_output(['git','show',f'{ref}:{path}'],cwd=root,text=True) if ref else (root/path).read_text()
start=source.index('static int rtl_ax_tx_checksum_finish(')
end=source.index('\nint rtl_ax_tx_submit(',start)
(out/'tx-checksum-under-test.h').write_text(source[start:end])
if not ref:
    submit=source[end:]
    assert submit.index('rtl_ax_tx_checksum_finish(skb)') < submit.index('inline_head =')
PY
printf 'obj-m := test_wifi_tx_checksum.o\n' > "$OUT/Makefile"
set -- "$P"/sources/openwrt/staging_dir/toolchain-aarch64_cortex-a55_gcc-*_musl/bin
export PATH="$1:$PATH" STAGING_DIR="$P/sources/openwrt/staging_dir"
make -C "$KERNEL" M="$OUT" ARCH=arm64 CROSS_COMPILE=aarch64-openwrt-linux-musl- modules

