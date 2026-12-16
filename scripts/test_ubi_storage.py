#!/usr/bin/env python3
"""Exercise installation and upgrade against a mutable OEM UBI layout."""
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]
UPGRADE = PROJECT / 'port/overlay/target/linux/rtl9617c/base-files/lib/upgrade'
LEB = 126976
SEED = b'UBIFS growth seed fixture'
OEM = [
    ('ubi_Config', 50), ('ubi_fpga', 34), ('ubi_DTB0', 3),
    ('ubi_k0', 50), ('ubi_r0', 265), ('ubi_DTB1', 3),
    ('ubi_k1', 50), ('ubi_r1', 265), ('ubi_framework1', 133),
    ('ubi_framework2', 133), ('ubi_apps', 793),
]

MOCK = r'''#!/usr/bin/env python3
import json, os, pathlib, shutil, sys
root = pathlib.Path(os.environ['UBI_TEST_ROOT'])
statefile = root / 'state.json'
s = json.loads(statefile.read_text())
cmd = pathlib.Path(sys.argv[0]).name
a = sys.argv[1:]
s['events'].append([cmd] + a)
statefile.write_text(json.dumps(s))
if cmd == os.environ.get('UBI_TEST_FAIL'):
    sys.exit(1)
if cmd in ('ubirsvol', 'ubirmvol', 'ubimkvol'):
    name = a[a.index('-N') + 1]
    matches = [k for k, v in s['vols'].items() if v['name'] == name]
    if cmd == 'ubimkvol':
        ident = a[a.index('-n') + 1]
        assert not matches and ident not in s['vols']
        ebs = s['free'] if '-m' in a else (int(a[a.index('-s')+1])+126975)//126976
        assert ebs <= s['free']
        s['vols'][ident] = dict(name=name, ebs=ebs, used=0)
        s['free'] -= ebs
    else:
        ident, = matches
        v = s['vols'][ident]
        if cmd == 'ubirmvol':
            s['free'] += v['ebs']
            del s['vols'][ident]
        else:
            ebs = (int(a[a.index('-s')+1])+126975)//126976
            assert ebs - v['ebs'] <= s['free']
            # UBIFS must never shrink; a static root also cannot truncate data.
            if name == 'rootfs_data' or v.get('static'):
                assert ebs * 126976 >= v['used']
            s['free'] += v['ebs'] - ebs
            v['ebs'] = ebs
        needed = max(0, 40 - s['bad'] - s['reserved'])
        replenish = min(needed, s['free'])
        s['free'] -= replenish
        s['reserved'] += replenish
elif cmd == 'ubiupdatevol':
    ident = pathlib.Path(a[0]).name.split('_')[1]
    v = s['vols'][ident]
    size = 0 if a[1] == '-t' else pathlib.Path(a[1]).stat().st_size
    assert size <= v['ebs'] * 126976
    v['used'] = size
elif cmd == 'fw_printenv':
    print('0')
elif cmd not in ('fw_setenv', 'reboot', 'sync', 'remove_block'):
    raise AssertionError(cmd)
sysdir = root / 'sys'
for p in sysdir.glob('ubi0_*'):
    shutil.rmtree(p)
for ident, v in s['vols'].items():
    p = sysdir / ('ubi0_' + ident)
    p.mkdir()
    for f, value in [('name', v['name']), ('reserved_ebs', v['ebs']), ('usable_eb_size', 126976)]:
        (p / f).write_text(str(value))
(sysdir / 'ubi0' / 'avail_eraseblocks').write_text(str(s['free']))
(sysdir / 'ubi0' / 'reserved_for_bad').write_text(str(s['reserved']))
(sysdir / 'ubi0' / 'bad_peb_count').write_text(str(s['bad']))
statefile.write_text(json.dumps(s))
'''


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'bin').mkdir()
        (self.root / 'sys/ubi0').mkdir(parents=True)
        # OEM serial log: 1966 good PEBs, 40 bad-block reserves, 143 available.
        self.state = dict(free=143, bad=0, reserved=40, events=[], vols={
            str(i): dict(name=name, ebs=ebs, used=ebs * LEB)
            for i, (name, ebs) in enumerate(OEM)
        })
        mock = self.root / 'bin/mock'
        mock.write_text(MOCK)
        mock.chmod(0o755)
        for command in ['ubirsvol', 'ubirmvol', 'ubimkvol', 'ubiupdatevol',
                        'fw_printenv', 'fw_setenv', 'reboot', 'sync', 'remove_block']:
            (self.root / 'bin' / command).symlink_to(mock)
        self.env = dict(os.environ, UBI_TEST_ROOT=str(self.root),
                        PATH=str(self.root / 'bin') + ':' + os.environ['PATH'])
        busybox = shutil.which('busybox')
        self.shell = [busybox, 'ash'] if busybox else ['/bin/sh']
        self.helper = self.root / 'tyfza1-storage.sh'
        self.helper.write_text(self.rewrite((UPGRADE / 'tyfza1-storage.sh').read_text()))
        self.platform = self.root / 'platform.sh'
        self.platform.write_text(self.rewrite((UPGRADE / 'platform.sh').read_text()))
        (self.root / 'overlay-seed.ubifs.gz').write_bytes(gzip.compress(SEED))

    def rewrite(self, text):
        text = re.sub(r'(?<![/\w.-])(ubirsvol|ubirmvol|ubimkvol|ubiupdatevol|reboot|sync)(?=\s|$)',
                      lambda m: str(self.root / 'bin' / m[0]), text)
        return (text.replace('/sys/class/ubi', str(self.root / 'sys'))
                .replace('/lib/upgrade/tyfza1-storage.sh', str(self.root / 'tyfza1-storage.sh'))
                .replace('/proc/cmdline', str(self.root / 'cmdline'))
                .replace('/usr/share/tyfza1/overlay-seed.ubifs.gz', str(self.root / 'overlay-seed.ubifs.gz'))
                .replace('/tmp/sysupgrade.tgz', str(self.root / 'sysupgrade.tgz'))
                .replace('/tmp/tyfza1-overlay-seed.ubifs', str(self.root / 'overlay-seed.ubifs'))
                .replace('/tmp/tyfza1-boot.env', str(self.root / 'boot.env')))

    def save(self):
        (self.root / 'state.json').write_text(json.dumps(self.state))
        subprocess.run([str(self.root / 'bin/sync')], env=self.env, check=True)
        self.state['events'] = []
        (self.root / 'state.json').write_text(json.dumps(self.state))

    def run_shell(self, script, success=True):
        result = subprocess.run(self.shell + ['-c', script], cwd=self.root,
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        self.state = json.loads((self.root / 'state.json').read_text())
        return result

    def check_oem(self, rootid):
        for i, (name, ebs) in enumerate(OEM):
            if i != rootid:
                volume = self.state['vols'][str(i)]
                self.assertEqual((volume['name'], volume['ebs']), (name, ebs))
                if i != rootid - 1:
                    self.assertEqual(volume['used'], ebs * LEB)
        for event in self.state['events']:
            if event[0] in ('ubirsvol', 'ubirmvol', 'ubimkvol'):
                self.assertIn(event[event.index('-N') + 1], [f'ubi_r{(rootid-4)//3}', 'rootfs_data'])

    def prepare_upgrade(self, size=8067048, slot=1, success=True):
        (self.root / 'cmdline').write_text(f'root=/dev/ubiblock0_{4+3*slot} tyfza1.slot={slot}\n')
        self.save()
        return self.run_shell(f'''
            . ./platform.sh
            nand_find_ubi() {{ echo ubi0; }}
            nand_find_volume() {{ tyfza1_find_volume "$@"; }}
            nand_remove_ubiblock() {{ remove_block "$@"; }}
            CI_ROOTPART=ubi_r{slot}
            nand_upgrade_prepare_ubi {size} squashfs 4000000
        ''', success)

    def first_install(self, size, success=True):
        self.save()
        with (self.root / 'rootfs.squashfs').open('wb') as image:
            image.truncate(size)
        (self.root / 'kernel.itb').write_bytes(b'K' * 4000000)
        for tool in ['fw_printenv', 'fw_setenv']:
            (self.root / tool).symlink_to(self.root / 'bin' / tool)
        (self.root / 'fw_env.config').touch()
        (self.root / 'install.sh').write_text(self.rewrite((PROJECT / 'scripts/install_ubi_telnet.sh').read_text()))
        self.run_shell('sh ./install.sh', success)

    def test_first_install_reclaims_root_tail_preserving_oem(self):
        self.first_install(8067048)
        self.assertEqual(self.state['vols']['7']['ebs'], 64)
        self.assertEqual(self.state['vols']['11']['ebs'], 344)
        self.assertEqual(self.state['free'], 0)
        self.check_oem(7)

    def test_first_install_can_grow_spare_root_into_free_blocks(self):
        self.first_install(265 * LEB + 1)
        self.assertEqual(self.state['vols']['7']['ebs'], 266)
        self.assertEqual(self.state['vols']['11']['ebs'], 142)
        self.check_oem(7)

    def test_first_install_cannot_borrow_existing_data(self):
        self.state['vols']['11'] = dict(name='rootfs_data', ebs=143, used=12000000)
        self.state['free'] = 0
        self.first_install(265 * LEB + 1, success=False)
        self.assertEqual([event[0] for event in self.state['events']], ['fw_printenv'])

    def test_sysupgrade_allocates_remaining_space(self):
        self.state['vols']['11'] = dict(name='rootfs_data', ebs=133, used=1000000)
        self.state['free'] -= 133
        self.prepare_upgrade()
        self.assertEqual(self.state['vols']['7']['ebs'], 64)
        self.assertEqual(self.state['vols']['11']['ebs'], 344)
        self.check_oem(7)

    def test_sysupgrade_seeds_data_before_config_restore(self):
        self.prepare_upgrade()
        self.assertEqual(self.state['vols']['11']['used'], len(SEED))
        self.assertFalse((self.root / 'overlay-seed.ubifs').exists())
        source = (UPGRADE / 'platform.sh').read_text()
        copied = re.search(r"^RAMFS_COPY_DATA='([^']*)'", source, re.M)[1].split()
        self.assertIn('/usr/share/tyfza1/overlay-seed.ubifs.gz', copied)

    def test_invalid_seed_stops_before_erasing_existing_volumes(self):
        self.state['vols']['11'] = dict(name='rootfs_data', ebs=133, used=1000000)
        self.state['free'] -= 133
        (self.root / 'overlay-seed.ubifs.gz').write_bytes(b'invalid gzip')
        self.prepare_upgrade(success=False)
        self.assertEqual(self.state['events'], [])
        self.assertEqual(self.state['vols']['7']['used'], 265 * LEB)
        self.assertEqual(self.state['vols']['11']['used'], 1000000)

    def test_promised_backup_must_validate_before_any_volume_changes(self):
        backup = self.root / 'custom-backup.tgz'
        self.env['UPGRADE_BACKUP'] = str(backup)
        for data in (None, b'', gzip.compress(b'not a tar'), gzip.compress(bytes(10240)),
                     gzip.compress(b'truncated')[:-4]):
            with self.subTest(data=data):
                if data is not None:
                    backup.write_bytes(data)
                self.prepare_upgrade(success=False)
                self.assertEqual(self.state['events'], [])

    def test_larger_future_image_grows_root_before_writing(self):
        self.state['vols']['4'].update(ebs=64, used=8067048)
        self.state['vols']['11'] = dict(name='rootfs_data', ebs=344, used=20000000)
        self.state['free'] = 0
        self.prepare_upgrade(size=24000000, slot=0)
        self.assertEqual(self.state['vols']['4']['ebs'], 190)
        self.assertEqual(self.state['vols']['11']['ebs'], 218)
        self.check_oem(4)

    def test_repeated_upgrade_keeps_all_available_space(self):
        self.prepare_upgrade()
        first = self.state['vols'].copy()
        self.prepare_upgrade()
        self.assertEqual(self.state['vols'], first)
        self.check_oem(7)

    def test_static_root_can_shrink_after_old_image_is_cleared(self):
        self.state['vols']['7']['static'] = True
        self.prepare_upgrade()
        self.assertEqual(self.state['vols']['7']['ebs'], 64)

    def test_resize_failure_stops_before_creating_data(self):
        self.env['UBI_TEST_FAIL'] = 'ubirsvol'
        self.prepare_upgrade(success=False)
        self.assertNotIn('11', self.state['vols'])
        self.assertEqual(self.state['vols']['7']['ebs'], 265)

    def test_migrated_upgrade_uses_data_blocks_but_keeps_factory_copies(self):
        for slot in (0, 1):
            with self.subTest(slot=slot):
                rootid = 4 + slot * 3
                copies = {
                    '12': dict(name='tyfza1_factory', ebs=40, used=5000000),
                    '13': dict(name='tyfza1_factory_backup', ebs=40, used=5000000),
                }
                self.state['vols'] = {
                    str(rootid - 1): dict(name=f'ubi_k{slot}', ebs=50, used=4000000),
                    str(rootid): dict(name=f'ubi_r{slot}', ebs=100, used=12000000),
                    '11': dict(name='rootfs_data', ebs=1600, used=30000000),
                    **copies,
                }
                self.state['free'] = 0
                self.prepare_upgrade(size=75 * 1024 * 1024, slot=slot)
                self.assertEqual(self.state['vols'][str(rootid)]['ebs'], 620)
                self.assertEqual(self.state['vols']['11']['ebs'], 1080)
                for ident, copy in copies.items():
                    self.assertEqual(self.state['vols'][ident], copy)

    def test_exact_fit_leaves_16_mib_rounded_up_to_whole_blocks(self):
        self.prepare_upgrade(size=275 * LEB)
        self.assertEqual(self.state['vols']['11']['ebs'], 133)
        self.check_oem(7)

    def test_released_blocks_top_up_bad_block_reserve_first(self):
        self.state.update(free=0, bad=2, reserved=35)
        self.state['vols']['11'] = dict(name='rootfs_data', ebs=143, used=1000000)
        self.prepare_upgrade(size=272 * LEB + 1, success=False)
        self.assertEqual(self.state['events'], [])
        self.prepare_upgrade(size=272 * LEB)
        self.assertEqual(self.state['reserved'], 38)
        self.assertEqual(self.state['vols']['11']['ebs'], 133)
        self.check_oem(7)

    def test_oversize_and_no_space_fail_before_mutation(self):
        for size in (0, 275 * LEB + 1, 2**63 - 1):
            with self.subTest(size=size):
                self.prepare_upgrade(size=size, success=False)
                self.assertEqual(self.state['events'], [])
        self.state['free'] = 0
        self.prepare_upgrade(size=24000000, success=False)
        self.assertEqual(self.state['events'], [])

    def test_reserved_id_collision_fails_before_mutation(self):
        self.state['vols']['11'] = dict(name='factory_extra', ebs=1, used=0)
        self.prepare_upgrade(success=False)
        self.assertEqual(self.state['events'], [])

    def test_block_or_data_removal_failure_stops_resize(self):
        self.state['vols']['11'] = dict(name='rootfs_data', ebs=133, used=0)
        self.state['free'] -= 133
        self.env['UBI_TEST_FAIL'] = 'remove_block'
        self.prepare_upgrade(success=False)
        self.assertEqual([e[0] for e in self.state['events']], ['remove_block'])
        self.env['UBI_TEST_FAIL'] = 'ubirmvol'
        self.prepare_upgrade(success=False)
        self.assertEqual([e[0] for e in self.state['events']], ['remove_block', 'ubirmvol'])
        self.assertEqual(self.state['vols']['7']['ebs'], 265)

    def test_installer_data_growth_preserves_existing_ubifs(self):
        self.state['vols']['7'].update(ebs=64, used=8067048)
        self.state['vols']['11'] = dict(name='rootfs_data', ebs=133, used=10000000)
        self.state['free'] = 211
        self.save()
        self.run_shell('. ./tyfza1-storage.sh; tyfza1_plan_storage ubi0 ubi0_7 8067048; tyfza1_grow_data ubi0')
        self.assertEqual(self.state['vols']['11'], dict(name='rootfs_data', ebs=344, used=10000000))


if __name__ == '__main__':
    unittest.main()
