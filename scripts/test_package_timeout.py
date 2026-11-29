#!/usr/bin/env python3
"""Verify the factory CGI limit and preservation of upgraded UCI settings."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
defaults = root / 'port/overlay/target/linux/rtl9617c/base-files/etc/uci-defaults'
change = root / 'port/openwrt-patches/180-tyfza1-uhttpd-default-timeout.patch'
assert not any('script_timeout' in script.read_text() for script in defaults.glob('*') if script.is_file())

relative = Path('package/network/services/uhttpd/files/uhttpd.config')
source = root / 'sources/openwrt' / relative
if source.is_file():
    baseline = subprocess.check_output(['git', '-C', str(root / 'sources/openwrt'),
                                        'show', f'HEAD:{relative}'])
    with tempfile.TemporaryDirectory(prefix='package-timeout-') as directory:
        config = Path(directory) / relative
        config.parent.mkdir(parents=True)
        config.write_bytes(baseline)
        subprocess.run(['patch', '-s', '-p1', '--fuzz=0', '-i', str(change)],
                       cwd=directory, check=True)
        assert 'option script_timeout\t3600' in config.read_text()
else:
    assert '+\toption script_timeout\t3600' in change.read_text().splitlines()
print('Fresh uhttpd configuration has a 3600-second CGI limit. Upgrades preserve explicit limits.')
