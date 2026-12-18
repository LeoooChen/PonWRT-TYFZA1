#!/usr/bin/env python3
"""Apply the full LuCI series twice and execute scan ordering/capability guards."""
from pathlib import Path
import subprocess
import tempfile
import sys

root = Path(__file__).resolve().parents[1]
tree = Path(sys.argv[1]) if len(sys.argv)>1 else root / 'sources/openwrt'
feed = tree / 'feeds/luci'
with tempfile.TemporaryDirectory(prefix='luci-feedback-') as directory:
    work = Path(directory)
    luci = work / 'feeds/luci'
    luci.mkdir(parents=True)
    patches = sorted((root / 'port/luci-patches').glob('*.patch'))
    paths = {line[6:] for patch in patches for line in patch.read_text().splitlines()
             if line.startswith('--- a/')}
    for path in paths:
        dest = luci / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(subprocess.check_output(['git', '-C', str(feed), 'show', 'HEAD:' + path]))
    subprocess.run(['git', 'init', '-q', str(luci)], check=True)
    for _ in range(2):
        subprocess.run(['sh', str(root / 'port/scripts/apply-luci-patches.sh'), str(work)], check=True)
    subprocess.run(['node', str(root / 'scripts/test_immortalwrt_ui.js'), str(luci /
        'applications/luci-app-package-manager/htdocs/luci-static/resources/view/package-manager.js')], check=True)
    wireless = (luci / 'modules/luci-mod-network/htdocs/luci-static/resources/view/network/wireless.js').read_text()
    for path in paths:
        if path.endswith('.js'):
            subprocess.run(['node', '--check', str(luci / path)], check=True)
    start = wireless.index('results.sort(function(a, b) {')
    order = wireless[start:wireless.index('\n\t\t\t\tresults.forEach', start)]
    start = wireless.index('function isSingleRoleRadio(')
    guard = wireless[start:wireless.index('\n}', start) + 2]
    test = r'''
const assert = require('assert');
const physical = 'platform/soc/f4326000.pcie/pci0001:00/0001:00:00.0/0001:01:00.0';
const uci = {get: (config, name, key) => ({builtin: physical, normalized: physical.slice(9), usb: 'platform/soc/usb/1-1'})[name]};
const L = {hasSystemFeature: (feature, path) => JSON.parse(process.argv[1])[feature]?.[path]};
'''
    start = wireless.index('channelWidthAllowed: function(')
    test += 'const frequency = { ' + wireless[start:wireless.index('\n});', start)] + ' };\n'
    test += r'''
frequency.frequencies = [
    ...Array.from({length: 13}, (_, index) => ({band: 2, channel: index + 1, flags: []})),
    ...[36, 40, 44, 48, 52, 56, 60, 64, 149, 153, 157, 161, 165].map(channel =>
        ({band: 5, channel, flags: channel >= 149 ? ['no_160mhz'] : []}))
];
for (const channel of [36, 40, 44, 48, 52, 56, 60, 64])
    assert(frequency.channelWidthAllowed('HE160', '5g', String(channel)));
for (const channel of [149, 153, 157, 161]) {
    assert(frequency.channelWidthAllowed('VHT80', '5g', String(channel)));
    assert(!frequency.channelWidthAllowed('HE160', '5g', String(channel)));
}
assert(frequency.channelWidthAllowed('HE20', '5g', '165'));
assert(!frequency.channelWidthAllowed('HE80', '5g', '165'));
assert(!frequency.channelWidthAllowed('HE40', '5g', '165'));
assert(frequency.channelWidthAllowed('HE160', '5g', 'auto'));
assert(frequency.channelWidthAllowed('HT40', '2g', '13'));
assert(!frequency.channelWidthAllowed('HE80', '5g', '100'));
frequency.frequencies.find(freq => freq.channel === 44).flags.push('no_80mhz');
assert(!frequency.channelWidthAllowed('HE80', '5g', '36'));
frequency.frequencies.find(freq => freq.channel === 153).flags.push('no_he');
assert(!frequency.channelWidthAllowed('HE80', '5g', '149'));
assert(frequency.channelWidthAllowed('VHT80', '5g', '149'));
'''
    test += guard + r'''
assert(isSingleRoleRadio('builtin'));
assert(isSingleRoleRadio('normalized'));
assert(!isSingleRoleRadio('usb'));
const results = [
 {signal:-70,quality:70,channel:1,bssid:'a'},
 {signal:-32,quality:70,channel:11,bssid:'b'},
 {signal:-40,quality:70,channel:6,bssid:'c'},
 {signal:0,quality:70,channel:2,bssid:'unknown-zero'},
 {signal:-256,quality:70,channel:3,bssid:'unknown-sentinel'},
 {quality:70,channel:4,bssid:'unknown-missing'},
 {signal:NaN,quality:70,channel:5,bssid:'unknown-nan'}
];
'''
    test += order + r'''
assert.deepEqual(results.map(r=>r.bssid), ['b','c','a','unknown-zero',
 'unknown-sentinel','unknown-missing','unknown-nan']);
'''
    assert "'disabled': isSingleRoleRadio" not in wireless
    test += r'''
const writes = {}, options = {}, notices = [], created = [];
const radio = {getName: () => 'builtin', getHTModes: () => ['HT20', 'VHT20', 'VHT80']};
const widgets = {NetworkSelect: 'network', ZoneSelect: 'zone'};
const form = {Map: class {
    section() { return {option(kind, key) {
        return options[key] = {kind, cbid: () => key, isValid: () => true,
            formvalue: () => options[key].value ?? options[key].default};
    }}; }
    render() { return Promise.resolve([]); }
    lookupOption(key) { return options[key] ? [options[key]] : []; }
}};
const ui = {showModal: () => ({querySelector: () => null}), createHandlerFn() {},
    addNotification: () => notices.push('error')};
const network = {addNetwork: async name => { created.push(name); return {getName: () => name}; }};
const firewall = {deleteNetwork() {}, getZone: async () => ({addNetwork() {}})};
const next_free_sid = () => 'joined', E = () => ({}), _ = value => value;
String.prototype.format = function() { return String(this); };
Object.assign(L, {toArray: value => value || [], isObject: value => !!value,
    bind: (method, context) => method.bind(context)});
Object.assign(uci, {sections: () => [], add() {}, unset() {},
    set: (config, section, key, value) => { (writes[section] ??= {})[key] = value; }});
const s = {map: {save: async callback => callback()}, renderMoreOptionsModal() {}};
'''
    for method in ['handleJoin', 'handleJoinConfirm']:
        chunk = wireless[wireless.index('s.' + method + ' ='):].split('\n\t\t};',1)[0]
        assert 'Wireless client mode is not supported' not in chunk
        test += chunk + '\n};\n'
    test += r'''
(async () => {
    const bss = {mode: 'Mesh Point', ssid: 'backhaul', channel: 36, bssid: '02:00:00:00:00:01',
        vht_operation: {channel_width: 80}, encryption: {enabled: true, wpa: [3], authentication: ['sae']}};
    for (const encrypted of [true, false]) {
        if (!encrypted) bss.encryption = {enabled: false};
        for (const key in options) delete options[key];
        delete writes.joined;
        await s.handleJoin(radio, bss);
        assert.equal(options.name.kind, widgets.NetworkSelect);
        assert(!options.zone && !options.bssid);
        assert.equal(!!options.password, encrypted);
        if (encrypted) options.password.value = 'mesh-test-key';
        await s.handleJoinConfirm(radio, bss, new form.Map());
        assert(!writes.joined && notices.pop() === 'error');
        options.name.value = 'lan';
        await s.handleJoinConfirm(radio, bss, new form.Map());
        assert.deepStrictEqual(writes.joined, {device:'builtin', mode:'mesh', network:'lan',
            mesh_id:'backhaul', mesh_fwding:'1', encryption:encrypted ? 'sae' : 'none',
            ...(encrypted ? {key:'mesh-test-key'} : {})});
        assert.equal(writes.builtin.channel, 36);
        assert.equal(writes.builtin.htmode, 'VHT80');
        assert.equal(created.length, 0);
    }
    bss.encryption = {enabled:true, wpa:[2], authentication:['psk']};
    await s.handleJoin(radio, bss);
    assert.equal(notices.pop(), 'error');
    bss.mode = 'Master';
    delete writes.joined;
    await s.handleJoin(radio, bss);
    options.password.value = 'station-test-key';
    await s.handleJoinConfirm(radio, bss, new form.Map());
    assert.equal(writes.joined.mode, 'sta');
    assert.equal(writes.joined.ssid, bss.ssid);
    assert.deepStrictEqual(created, ['wwan']);
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
    assert "o.value('sta', _('Client'));\n\t\t\t\tif (singleRole)" in wireless
    assert "if (have_mesh) mode.value('mesh', '802.11s');" in wireless
    for mode in ('ap-wds', 'sta-wds'):
        assert "if (!singleRole) mode.value('" + mode + "'" in wireless
    assert "replace.default = '1';\n\t\t\t\treplace.readonly = true;" in wireless
    header = (luci / 'modules/luci-base/ucode/template/header.ut').read_text()
    assert '-tyfza1-r7' in header
    network_js = (luci / 'modules/luci-base/htdocs/luci-static/resources/network.js').read_text()
    channel_js = (luci / 'modules/luci-mod-status/htdocs/luci-static/resources/view/status/channel_analysis.js').read_text()
    base_po = (luci / 'modules/luci-base/po/zh_Hans/base.po').read_text()
    for text in (network_js, wireless, channel_js, base_po):
        for forbidden in ('scan_pause', 'Pause hotspot and scan', 'radar detection', '暂停热点'):
            assert forbidden not in text, f'Unexpected prompt {forbidden!r}'
    backend = (luci / 'modules/luci-base/root/usr/share/rpcd/ucode/luci').read_text()
    start = backend.index('result.wifi_single_role = {};')
    capability = backend[start:backend.index("if (access('/usr/sbin/hostapd'))", start)]
    ucode_test = r'''
import { basename } from 'fs';
let paths = {
 '/sys/class/ieee80211/phy0': '/sys/devices/platform/soc/f4326000.pcie/pci0001:00/0001:00:00.0/0001:01:00.0',
 '/sys/class/ieee80211/phy1': '/sys/devices/pci0001:00/0001:01:00.0',
 '/sys/class/ieee80211/phy2': '/sys/devices/platform/soc/usb/1-1',
 '/sys/class/ieee80211/phy3': null,
 '/sys/class/ieee80211/phy4': '/outside/devices/radio'
};
function glob(pattern) { return keys(paths); }
function readlink(path) {
 if (index(path, '/sys/devices/') == 0)
  return path == paths['/sys/class/ieee80211/phy0'] + '/driver' ? '/drivers/rtl_ax_ap' : null;
 return index(path, '/phy2/') >= 0 ? '/drivers/other' : '/drivers/rtl_ax_ap';
}
function realpath(path) { return paths[replace(path, /\/device$/, '')]; }
let result = {};
''' + capability + r'''
if (result.wifi_single_role['pci0001:00/0001:01:00.0'] != true ||
    result.wifi_single_role['soc/usb/1-1'] || result.wifi_single_role['/outside/devices/radio'])
 die('Incorrect single-role radio paths\n');
print(sprintf('%J', result));
'''
    features = subprocess.check_output([str(tree / 'staging_dir/hostpkg/bin/ucode'),
                                        '-e', ucode_test], text=True)
    subprocess.run(['node', '-e', test, features], check=True)
    print('PASS: full patch series applies twice; JS syntax, saturated-quality RSSI sort, '
          'unknown signals, Mesh/STA join, backend device paths, per-radio guard and resource cache version')
