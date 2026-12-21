#!/usr/bin/ucode
// SPDX-License-Identifier: GPL-2.0-or-later
'use strict';
import { readfile, writefile, mkdir, chmod, rename, unlink } from 'fs';

const source = ARGV[0];
const output = ARGV[1];
const hs = readfile(source + '/config_hs.xml');
const cs = readfile(source + '/config.xml');

function field(text, key) {
	const entry = match(text, regexp('<Value\\s+Name="' + key + '"\\s+Value="([^"]*)"'));
	if (!entry) die('Missing factory field: ' + key);
	return replace(entry[1], /&(quot|apos|lt|gt|amp);/g,
		(m, entity) => ({ quot: '"', apos: "'", lt: '<', gt: '>', amp: '&' })[entity]);
}

function optional_field(text, key) {
	const entry = match(text, regexp('<Value\\s+Name="' + key + '"\\s+Value="([^"]*)"'));
	return entry ? field(text, key) : '';
}

function save(path, data) {
	const full = output + '/' + path;
	let directory = '';
	const parts = split(full, '/');
	pop(parts);
	for (let part in parts) {
		directory += part + '/';
		mkdir(directory);
	}
	if (writefile(full + '.new', data) != length(data) || !rename(full + '.new', full))
		die('Cannot write factory runtime: ' + path);
}

function array_bytes(key, count) {
	const tokens = split(field(hs, key), ',');
	if (length(tokens) != count) die('Invalid calibration byte count: ' + key);
	let bytes = '';
	for (let token in tokens) {
		if (!match(token, /^(0[xX])?[0-9a-fA-F]{1,2}$/)) die('Invalid calibration byte: ' + key);
		bytes += chr(int(token, 16));
	}
	return bytes;
}

function mac(text) {
	if (!match(text, /^[0-9a-fA-F]{12}$/) || (int(substr(text, 0, 2), 16) & 1) || text == '000000000000')
		die('Invalid factory MAC');
	return join(':', map(match(text, /../g), entry => entry[0]));
}

function import_optical() {
	unlink(output + '/tmp/tyfza1-factory/rtl9617c/bosa-calibration.bin');
	const calibration = readfile(source + '/rtkbosa_k.bin');
	if (calibration == null) die('Cannot read factory BOSA calibration');
	if (length(calibration) < 1024) die('BOSA calibration needs at least 1024 bytes');
	save('tmp/tyfza1-factory/rtl9617c/bosa-calibration.bin', calibration);
}

function import_fttr_optical() {
	unlink(output + '/tmp/tyfza1-factory/rtl9617c/fttr-bosa-calibration.bin');
	const downstream = readfile(source + '/rtkoltbosa_k.bin');
	if (downstream != null)
		save('tmp/tyfza1-factory/rtl9617c/fttr-bosa-calibration.bin', downstream);
}

function import_fttr_startup() {
	unlink(output + '/tmp/tyfza1-factory/fttr_startup');
	const enabled = optional_field(cs, 'FTTR_MASTER_PON_ENABLE');
	if (enabled == '') return;
	const mode = field(hs, 'EXTERNAL_VIRTUAL_RGMII_PORT_SERDES_MODE');
	const nway = field(hs, 'EXTERNAL_VIRTUAL_RGMII_PORT_SERDES_NWAY');
	const pon = field(cs, 'FTTR_MASTER_OLT_PON_SERDES_MODE');
	if ((enabled != '0' && enabled != '1') || (mode != '5' && mode != '9') ||
	    (nway != '0' && nway != '1') || (pon != '1' && pon != '2' && pon != '3'))
		die('Unsupported factory FTTR startup modes');
	save('tmp/tyfza1-factory/fttr_startup', enabled + ' ' + mode + ' ' + nway + ' ' + pon + '\n');
}

function import_radio(radio) {
	unlink(output + '/tmp/tyfza1-factory/tyfza1/' + radio[0] + '/flash-calibration.bin');
	let data = 'TYFC0003';
	for (let key in ['HW_RX_GAINGAP_2G_CCK_AB', 'HW_RX_GAINGAP_2G_OFDM_AB',
		'HW_RX_GAINGAP_5GL_AB', 'HW_RX_GAINGAP_5GM_AB', 'HW_RX_GAINGAP_5GH_AB'])
		data += chr(int(field(hs, key)));
	for (let path in ['A', 'B']) data += chr(int(field(hs, 'HW_THERMAL_' + path + '_WLAN' + radio[1])));
	data += chr(int(field(hs, 'HW_XCAP_WLAN' + radio[1] + '_AX')));
	for (let band in [['2G_CCK', 6], ['2G_BW40_1S', 5], ['5G_BW40_1S', 14]])
		for (let path in ['A', 'B']) data += array_bytes('HW_' + band[0] + '_TSSI_' + path, band[1]);
	// Stock setup_mac_addr: ELAN base +1 for wlan1 (2G), +2 for wlan0 (5G).
	// Use full-address addition so the last octet carries instead of wrapping.
	const base = replace(mac(field(hs, 'ELAN_MAC_ADDR')), /:/g, '');
	const address = mac(sprintf('%012x', int(base, 16) + 2 - radio[1]));
	for (let octet in split(address, ':')) data += chr(int(octet, 16));
	let slope;
	for (let kind in ['GAIN', 'CW']) {
		for (let path in ['A', 'B']) data += array_bytes('HW_2G_CCK_TSSI_' + kind + '_DIFF_' + path, 6);
		for (let path in ['A', 'B'])
			for (let band in [['2G', 5], ['5G', 14]]) {
				const bytes = array_bytes('HW_' + band[0] + '_TSSI_' + kind + '_DIFF_' + path, band[1]);
				data += bytes;
				if (kind == 'CW' && path == 'A' && band[0] == '5G')
					slope = ord(bytes, band[1] - 1);
			}
	}
	// The stock flash API has no BW20/80/160 entries: B retains A's last CW byte.
	for (let seed in [0, slope])
		for (let width = 0; width < 4; width++)
			for (let i = 0; i < 14; i++) data += chr(width == 1 ? 0 : seed);
	save('tmp/tyfza1-factory/tyfza1/' + radio[0] + '/flash-calibration.bin', data);
}

let failed = false;

function import_identity() {
if (cs == null || cs == '') {
	warn('Factory PON configuration: Missing or empty config.xml\n');
	failed = true;
}
const identity = {
	loid: optional_field(cs, 'LOID'),
	loid_password: optional_field(cs, 'LOID_PASSWD'),
	ploam_password: optional_field(cs, 'GPON_PLOAM_PASSWD'),
	registration_id: optional_field(cs, 'GPON_PLOAM_PASSWD'),
	omci_psk: optional_field(cs, 'OMCI_PSK'),
	equipment_id: optional_field(hs, 'GPON_ONU_MODEL'),
	software_version: optional_field(cs, 'OMCI_SW_VER1')
};
try {
	// Original modutils.sh maps MIB family/speed to the six supported protocols.
	const family = field(hs, 'PON_MODE');
	const speed = field(hs, 'PON_SPEED');
	if (family == '1' && field(hs, 'PON_SUB_MODE') != '0')
		die('Unsupported factory ITU sub-mode');
	const modes = {
		'1:0': 'gpon', '1:1': 'xgpon', '1:2': 'xgspon',
		'2:0': 'epon', '2:1': 'epon-d10g', '2:2': 'epon-bi10g'
	};
	const mode = modes[family + ':' + speed];
	// Active Ethernet is valid OEM data, but has no supported PON protocol.
	if (family == '0')
		warn('Factory Active Ethernet is not supported; leaving PON mode unset\n');
	else {
		if (mode == null) die('Unsupported factory PON mode/speed: ' + family + '/' + speed);
		identity.mode = mode;
	}
} catch (e) {
	warn('Factory PON mode: ' + e.message + '\n');
	failed = true;
}
try {
	identity.serial_number = field(hs, 'GPON_SN');
} catch (e) {
	warn('Factory ITU identity: ' + e.message + '\n');
	failed = true;
}
try {
	const start = index(cs, '<chain chainName="EPON_LLID_TBL">');
	const remainder = start < 0 ? '' : substr(cs, start);
	const llid = start < 0 ? '' : substr(remainder, 0, index(remainder, '</chain>'));
	// ITU factory configurations can have an empty EPON LLID table.
	if (substr(identity.mode || '', 0, 4) == 'epon' || optional_field(llid, 'macAddr') != '') {
		const epon = {
			onu_mac: mac(field(llid, 'macAddr')),
			vendor_id: field(hs, 'PON_VENDOR_ID'),
			oam_model: field(hs, 'EPON_ONU_MODEL')
		};
		for (let key, value in epon) identity[key] = value;
	}
} catch (e) {
	warn('Factory EPON identity: ' + e.message + '\n');
	failed = true;
}
let config = "config pon 'pon'\n";
for (let key, value in identity)
	config += sprintf("\toption %s '%s'\n", key, replace(value, /'/g, "'\\''"));
save('var/run/tyfza1-factory/pon_factory', config);
chmod(output + '/var/run/tyfza1-factory', 0700);
chmod(output + '/var/run/tyfza1-factory/pon_factory', 0600);
}

// Each subsystem consumes its own original factory data.
try {
	save('tmp/tyfza1-factory/lan_mac', mac(field(hs, 'ELAN_MAC_ADDR')) + '\n');
} catch (e) {
	warn('Factory LAN identity: ' + e.message + '\n');
	failed = true;
}
for (let radio in [ ['rtl8852ce', 0], ['rtl8192xbe', 1] ]) {
	try {
		import_radio(radio);
		print('Loaded factory radio calibration: ' + radio[0] + '\n');
	} catch (e) {
		warn('Factory radio ' + radio[0] + ': ' + e.message + '\n');
		failed = true;
	}
}
try {
	import_optical();
	print('Loaded factory optical calibration\n');
} catch (e) {
	warn('Factory optical: ' + e.message + '\n');
	failed = true;
}
try {
	import_identity();
	print('Loaded factory PON identity\n');
} catch (e) {
	warn('Factory PON identity: ' + e.message + '\n');
	failed = true;
}
try {
	import_fttr_optical();
} catch (e) {
	warn('Factory FTTR optical: ' + e.message + '\n');
	failed = true;
}
try {
	import_fttr_startup();
} catch (e) {
	warn('Factory FTTR startup: ' + e.message + '\n');
	failed = true;
}
exit(failed ? 1 : 0);
