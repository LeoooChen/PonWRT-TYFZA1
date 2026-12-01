// Run against the patched LuCI package manager (and optionally its real APK list).
'use strict';
const fs = require('fs');
const assert = require('assert/strict');
const source = fs.readFileSync(process.argv[2], 'utf8');
const state = {};
const exportsForTest = `Object.assign(probe, { packages, parseApkQueryJson, immortalInstallName, handleManualInstall,
  state(v) { immortalFeedState = v; } });`;
const marker = /return\s+view\.extend\(\{/;
assert.match(source, marker);
let input = '', modal;
const E = (tag, attrs, children) => ({tag, attrs, children});
const args = { L: { hasViewPermission: () => true }, rpc: { declare() {} },
  view: { extend: obj => obj }, ui: { showModal: (title, body) => { modal = body; } },
  document: { querySelector: () => ({value: input}) }, E, _: s => ({ format: () => s }), probe: state };
new Function(...Object.keys(args), source.replace(marker, exportsForTest + 'return view.extend({'))(...Object.values(args));
const directory = 'https://downloads.immortalwrt.org/snapshots/packages/aarch64_cortex-a53/';
const foreign = directory + 'packages/packages.adb', official = 'https://downloads.openwrt.org/snapshots/packages/aarch64_cortex-a53/packages/packages.adb';
const repos = { exclusive: [foreign], both: [official, foreign], installed: ['lib/apk/db/installed'], other: [directory + 'some-other-feed/packages.adb'] };
state.parseApkQueryJson(JSON.stringify(Object.entries(repos).map(([name, repositories]) => ({name, repositories}))), state.packages.available);
function manualButton(text) { input = text; state.handleManualInstall(); return modal[1].children[2]; }
state.state('disabled');
assert.equal(state.immortalInstallName('exclusive'), 'exclusive');
assert.equal(manualButton('exclusive@immortal'), '');
state.state('enabled');
assert.equal(state.immortalInstallName('exclusive'), 'exclusive@immortal');
for (const name of ['both','installed','other','unknown']) assert.equal(state.immortalInstallName(name), name);
assert.equal(manualButton('exclusive@immortal').attrs['data-package'], 'exclusive@immortal');
assert.equal(manualButton('unknown@immortal'), '');
if (process.argv[3]) {
  state.parseApkQueryJson(fs.readFileSync(process.argv[3], 'utf8'), state.packages.available);
  assert.equal(state.immortalInstallName('tcping'), 'tcping@immortal');
  assert.equal(manualButton('tcping@immortal').attrs['data-package'], 'tcping@immortal');
}
console.log('LuCI: optional repository selection and manual tagged package installation passed');
