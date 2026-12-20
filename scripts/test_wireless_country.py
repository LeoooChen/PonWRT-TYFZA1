#!/usr/bin/env python3
"""Run board defaults, upstream wifi detection and country migration with real UCI."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
tree = root / 'sources/openwrt'
base = root / 'port/overlay/target/linux/rtl9617c/base-files'
sys.path.insert(0, str(root / 'tools'))
from uci_config import command

with tempfile.TemporaryDirectory(prefix='wireless-country-') as directory:
    work = Path(directory)
    config, stage = work / 'config', work / 'stage'
    config.mkdir()
    stage.mkdir()
    cli = command() + ['-c', str(config), '-t', str(stage)]
    busybox, = tree.glob('build_dir/target-*/busybox-*/*/busybox')
    shell = command()[:-1] + [str(busybox), 'ash']
    wrapper = work / 'uci'
    wrapper.write_text('#!/bin/sh\nexec ' + shlex.join(cli) + ' "$@"\n')
    wrapper.chmod(0o755)
    env = dict(os.environ, PATH=str(work) + ':' + str(tree / 'staging_dir/host/bin') + ':' + os.environ['PATH'])
    # Redirect filesystem/CLI boundaries, retaining the actual OpenWrt shell helpers.
    uci_sh = work / 'uci.sh'
    uci_sh.write_text((tree / 'package/system/uci/files/lib/config/uci.sh').read_text()
                      .replace('/sbin/uci', str(wrapper)))
    functions = work / 'functions.sh'
    functions.write_text((tree / 'package/base-files/files/lib/functions.sh').read_text()
                         .replace('/lib/config/uci.sh', str(uci_sh)) + '\nLOAD_STATE=\n')
    defaults = work / 'uci-defaults.sh'
    defaults.write_text((tree / 'package/base-files/files/lib/functions/uci-defaults.sh').read_text()
                        .replace('/lib/functions.sh', str(functions))
                        .replace('/usr/share/libubox/jshn.sh', str(tree / 'staging_dir/host/share/libubox/jshn.sh')))
    board = work / 'board.json'
    board.write_text(json.dumps({'model': {'id': 'tyfza1'}, 'network': {'keep': True}}))
    board_script = work / 'board.sh'
    board_script.write_text((base / 'etc/board.d/03_wireless').read_text()
                            .replace('/lib/functions/uci-defaults.sh', str(defaults)))
    subprocess.run(shell + [str(board_script)], env=dict(env, CFG=str(board)), check=True)
    data = json.loads(board.read_text())
    assert data['wlan']['defaults']['country'] == 'CN'
    assert data['network'] == {'keep': True}
    for phy, band, width in [('phy0', '5G', 160), ('phy1', '2G', 20)]:
        data['wlan'][phy] = {'path': 'platform/' + phy, 'info': {'bands': {
            band: {'ht': True, 'he': True, 'max_width': width,
                   'default_channel': 36 if band == '5G' else 1}}}}
        sysfs = work / 'sys/class/ieee80211' / phy
        sysfs.mkdir(parents=True)
        (sysfs / 'macaddress').write_text('02:00:00:00:00:0' + phy[-1] + '\n')
    board.write_text(json.dumps(data))
    detector = work / 'mac80211.uc'
    detector.write_text((tree / 'package/network/config/wifi-scripts/files/lib/wifi/mac80211.uc').read_text()
                        .replace('"/etc/board.json"', json.dumps(str(board)))
                        .replace('uci.cursor()', 'uci.cursor(' + json.dumps(str(config)) + ')')
                        .replace('/sys/class/ieee80211/', str(work / 'sys/class/ieee80211') + '/'))
    ucode, = tree.glob('build_dir/target-*/ucode-*/ucode')
    detect = command()[:-1] + [str(ucode), '-L', str(ucode.parent / '*.so'), str(detector)]

    def get(key):
        return subprocess.check_output(cli + ['get', 'wireless.' + key], text=True).strip()

    generated = subprocess.check_output(detect, text=True)
    (config / 'wireless').touch()
    subprocess.run(cli + ['batch'], input=generated, text=True, check=True)
    migration = work / 'migrate.sh'
    migration.write_text((base / 'etc/uci-defaults/92-tyfza1-wireless-country').read_text()
                         .replace('/lib/functions.sh', str(functions))
                         .replace('/etc/config/wireless', str(config / 'wireless')))
    subprocess.run(shell + [str(migration)], env=env, check=True)
    for radio, band, ssid in [('radio0', '5g', 'TYFZA1-5G'), ('radio1', '2g', 'TYFZA1-2.4G')]:
        assert get(radio + '.country') == 'CN'
        assert get(radio + '.band') == band
        ap = 'default_' + radio + '.'
        assert [get(ap + k) for k in ('device', 'network', 'mode', 'disabled', 'ssid', 'encryption', 'key')] == [
            radio, 'lan', 'ap', '0', ssid, 'psk2', '88888888']
    assert get('radio0.htmode') == 'HE80' and get('radio0.channel') == '36'
    assert get('radio1.htmode') == 'HT20' and get('radio1.channel') == '1'

    subprocess.run(cli + ['batch'], input="""
delete wireless.radio0.country
set wireless.radio0.htmode=HE160
set wireless.radio0.channel=44
set wireless.radio1.country=DE
set wireless.radio1.htmode=HE20
set wireless.radio1.channel=6
set wireless.default_radio0.ssid=Private-AP
set wireless.default_radio0.encryption=psk2
set wireless.default_radio0.key=test-only-passphrase
set wireless.default_radio0.disabled=1
set wireless.default_radio1.key=custom-2g-passphrase
set wireless.radio2=wifi-device
set wireless.radio2.country=00
set wireless.radio3=wifi-device
set wireless.radio3.country=''
commit wireless
""", text=True, check=True)
    subprocess.run(shell + [str(migration)], env=env, check=True)
    assert get('radio0.country') == 'CN'
    assert get('radio3.country') == 'CN'
    assert get('radio1.country') == 'DE' and get('radio2.country') == '00'
    assert get('radio0.htmode') == 'HE160' and get('radio0.channel') == '44'
    assert get('radio1.htmode') == 'HE20' and get('radio1.channel') == '6'
    assert get('default_radio0.ssid') == 'Private-AP'
    assert get('default_radio0.key') == 'test-only-passphrase'
    assert get('default_radio0.encryption') == 'psk2' and get('default_radio0.disabled') == '1'
    assert subprocess.check_output(detect, text=True) == ''
    before = (config / 'wireless').read_bytes()
    subprocess.run(shell + [str(migration)], env=env, check=True)
    assert (config / 'wireless').read_bytes() == before
    (config / 'wireless').unlink()
    subprocess.run(shell + [str(migration)], env=env, check=True)
    assert not (config / 'wireless').exists()

    source = 'package/network/config/wifi-scripts/files-ucode/usr/share/ucode/wifi/hostapd.uc'
    hostapd = work / source
    hostapd.parent.mkdir(parents=True)
    hostapd.write_bytes(subprocess.check_output(['git', '-C', str(tree), 'show', 'HEAD:' + source]))
    subprocess.run(['git', 'apply', str(root / 'port/openwrt-patches/185-wifi-ap-country-width.patch')],
                   cwd=work, check=True)
    code = hostapd.read_text()
    country = code[code.index('function device_country_code'):code.index('function device_cell_density_append')]
    width = code[code.index('function device_htmode_append'):code.index('function device_capabilities')]
    probe = r'''
let phy_capabilities = {ht_capa: 0, vht_capa: 0, he_phy_cap: [], he_mac_cap: []};
let phy_features = {};
function append_vars() {}
function set_default(config, key, value) { config[key] ??= value; }
global.ubus = { call: () => ({ radio0: {config:{country:'CN'}}, radio1: {config:{country:'US'}} }) };
''' + country + width + r'''
for (let row in [[36, 'HE160', 'HE160', 50], [52, 'HE80', 'HE80', 58],
                 [149, 'HE160', 'HE80', 155], [161, 'VHT160', 'VHT80', 155],
                 [165, 'HE80', 'HE20', 0], [165, 'VHT40', 'VHT20', 0]]) {
    let config = {country_code:'CN', band:'5g', hw_mode:'a', channel:row[0], htmode:row[1]};
    device_country_code(config);
    device_htmode_append(config);
    if (config.country_code != 'CN' || config.htmode != row[2] || config.vht_oper_centr_freq_seg0_idx != row[3])
        die(sprintf('incorrect AP settings: %J', config));
}
print('AP country and HT/VHT/HE widths passed\n');
'''
    subprocess.run([str(tree / 'staging_dir/hostpkg/bin/ucode'), '-e', probe], check=True)
print('Wireless country: native board/UCI generation defaults to CN; factory 2.4 GHz HE20 migrates to HT20 while explicit settings remain unchanged')
