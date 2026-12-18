#!/usr/bin/env python3
"""Exercise the production MAC link callback against the SGMII port contract."""
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
driver = root / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/ethernet/realtek'
source = (driver / 'rtl9617c-xram.c').read_text()
start = re.search(r'^static void rtl_adjust_link\(', source, re.M).start()
end = source.index('{', start) + 1
depth = 1
while depth:
    depth += (source[end] == '{') - (source[end] == '}')
    end += 1
callback = source[start:end]
shim = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include "rtl9617c-qm-deepq.h"
#define BIT(n) (1U << (n))
#define GENMASK(h,l) ((~0U << (l)) & (~0U >> (31-(h))))
#define PORT_STATIC 0xa5c0
#define PORT_GLB 0xa5c4
#define PORT_STRIDE 0x90
#define SPEED_10 10
#define SPEED_1000 1000
#define DUPLEX_HALF 0
#define ETH_HLEN 14
#define VLAN_HLEN 4
#define ETH_FCS_LEN 4
struct rtl_xram { void *sgmii; int qm_rx, shaper_lock; };
struct rtl_lan { struct rtl_xram *shared; unsigned int port; };
struct phy_device { int link, speed, duplex; };
struct net_device { struct rtl_lan lan; struct phy_device *phydev; int max_mtu; };
static uint32_t regs[0x10000/4];
static int s3_speed, calls;
static unsigned int shaper_accesses;
static void mutex_lock(int *lock) { assert(!*lock); *lock=1; }
static void mutex_unlock(int *lock) { assert(*lock); *lock=0; }
static unsigned int rtl_mib_read(void *context, unsigned int reg) {
    assert(((struct rtl_xram *)context)->shaper_lock); return regs[reg/4];
}
static void rtl_mib_write(void *context, unsigned int reg, unsigned int value) {
    assert(((struct rtl_xram *)context)->shaper_lock); regs[reg/4]=value;
}
static int rtl_mib_indirect(void *context, unsigned int reg, unsigned int value) {
    rtl_mib_write(context,reg,value); shaper_accesses++; return 0;
}
static void *netdev_priv(struct net_device *d) { return &d->lan; }
static void rtl_update(struct rtl_xram *p, unsigned int reg, uint32_t mask, uint32_t value) {
    (void)p; regs[reg/4] = (regs[reg/4] & ~mask) | value;
}
static int phy_set_speed(void *p, int speed) { (void)p; s3_speed=speed; calls++; return 0; }
#define netdev_err(...) ((void)0)
#define phy_error(...) ((void)0)
#define phy_print_status(...) ((void)0)
'''
test = r'''
int main(void) {
    const int speeds[] = {10,100,1000,2500};
    /* The vendor port4 PCS contract keeps GMII even at 10/100 Mbps. */
    const int interface_mode[5][4] = {{1,1,0,0},{1,1,0,0},{1,1,0,0},{1,1,0,0},{0,0,0,0}};
    struct rtl_xram shared = {0};
    struct phy_device phy = {.link=1};
    struct net_device dev = {.lan.shared=&shared,.phydev=&phy,.max_mtu=1500};
    for(shared.qm_rx=0;shared.qm_rx<=1;shared.qm_rx++)
    for(unsigned int port=0;port<5;port++) for(int i=0;i<4;i++) for(int duplex=0;duplex<2;duplex++) {
        unsigned int cfg=(PORT_STATIC+port*PORT_STRIDE)/4, glb=(PORT_GLB+port*PORT_STRIDE)/4;
        dev.lan.port=port; phy.speed=speeds[i]; phy.duplex=duplex;
        regs[cfg]=0xa5a5a5af; regs[glb]=0x1234567f;
        calls=0; shaper_accesses=0;
        rtl_adjust_link(&dev);
        assert(regs[cfg] == ((0xa5a5a5af & ~15U) | interface_mode[port][i]));
        assert((regs[glb]&~3U) == (0x1234567f&~3U));
        assert((regs[glb]&3U) == ((speeds[i]==10?1U:0U) | (duplex==0?2U:0U)));
        assert(calls == (port==4));
        if(port==4) assert(s3_speed==speeds[i]);
        assert(!shared.shaper_lock && shaper_accesses==(shared.qm_rx?2U:0U));
        if(shared.qm_rx) {
            assert(regs[0x9310/4]==(0xc0000000U | (8+port)));
            assert(regs[0x9318/4]==((6U<<26) | ((unsigned int)speeds[i]<<10)));
        }
        shaper_accesses=0;
        phy.link=0; uint32_t saved=regs[cfg]; rtl_adjust_link(&dev); assert(regs[cfg]==saved); phy.link=1;
        assert(!shaper_accesses);
        rtl_adjust_link(&dev);
        assert(calls == (port==4 ? 2 : 0));
        assert(!shared.shaper_lock && shaper_accesses==(shared.qm_rx?2U:0U));
    }
    puts("160 link cases: MAC interface, duplex, link up/down and negotiated QM shaper rate");
}
'''
with tempfile.TemporaryDirectory(prefix='tyfza1-link-mode-') as directory:
    work = Path(directory)
    (work / 'test.c').write_text(shim + callback + test)
    subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-Wno-sign-compare', '-I', str(driver), str(work/'test.c'), '-o', str(work/'test')], check=True)
    subprocess.run([str(work/'test')], check=True)
