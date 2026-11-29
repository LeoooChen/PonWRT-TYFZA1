#!/usr/bin/env python3
"""Check authorization publication and CFO samples across station changes."""
from pathlib import Path
import subprocess
import tempfile
root = Path(__file__).resolve().parents[1]
driver = root / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/wireless/realtek/rtl_ax_ap'
def function(file, name):
    source = (driver / file).read_text()
    at = source.index(name + '(')
    start = source.rfind('\n', 0, at) + 1
    end = source.index('{', at) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]
cfo = (driver / 'cfo.h').read_text()
common = r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <errno.h>
#include <stdio.h>
typedef int8_t s8;typedef uint8_t u8;typedef uint16_t u16;typedef uint32_t u32;
#include <stdlib.h>
''' + cfo[cfo.index('struct rtl_ax_cfo_samples'):cfo.index('static inline int rtl_ax_cfo_set_cap')] + r'''
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define RTL_AX_NI_TX_ACTIVITY 0x1c000
#define BIT(n) (1U<<(n))
#define WRITE_ONCE(p,v) ((p)=(v))
#define READ_ONCE(p) (p)
#define dma_wmb() ((void)0)
#define mutex_lock(p) ((void)(p))
#define mutex_unlock(p) ((void)(p))
#define spin_lock_irqsave(p,f) ((void)(p),(f)=0)
#define spin_unlock_irqrestore(p,f) ((void)(p),(void)(f))
#define for_each_set_bit(id, map, size) for ((id)=0;(id)<(size);(id)++) if ((map)[id])
#define clamp_t(type, v, lo, hi) ((type)(v)<(lo)?(lo):((type)(v)>(hi)?(hi):(type)(v)))
#define dev_err_ratelimited(dev,...) ((void)(dev))
static int rtl_ax_shared_crystal_lock,rtl_ax_shared_crystal_2g;
static bool independent_xtal;
struct rtl_ax_io { void *ctx; u32 (*read32)(void *,u32); };
static u32 cfo_register;
static u32 read32(void *ctx,u32 reg) {(void)ctx;assert(reg==0x14264);return 3;}
static void rtl_ax_update32(const struct rtl_ax_io *io,u32 reg,u32 mask,u32 value) {
 (void)io;assert(reg==0x14a40 && mask==0x3fff);cfo_register=value;
}
static int rtl_ax_cfo_set_cap(const struct rtl_ax_io *io,struct rtl_ax_cfo *cfo,u8 cap) {
 (void)io;cfo->crystal_current=cap;return 0;
}
struct rtl_ax_tx {bool peer_authorized[128],pe_active;struct {void *memory;} pe;struct {bool route_peers[128];} ni;};
struct rtl_ax_ap {struct rtl_ax_tx *tx; bool sta_4addr,peer_authorized[128]; int offload_result; u8 sta_bssid[6];struct {u8 peer[6];} retired_stations[128];
 struct rtl_ax_cfo cfo; struct rtl_ax_io io; int command_lock; struct {int dev;} *pdev;
 bool ap_started,mesh_started,scanning,station_ids[128];};
struct rtl_ax_station { unsigned macid; u32 ba_ni_seen[6]; };
struct ieee80211_sta {void *drv_priv;u8 addr[6];};
#define NL80211_IFTYPE_STATION 2
#define RTL_AX_CLIENT_MACID 1
struct ieee80211_vif {int type;};
struct ieee80211_hw {struct rtl_ax_ap *radio;};
enum ieee80211_sta_state { IEEE80211_STA_NOTEXIST,IEEE80211_STA_NONE,IEEE80211_STA_AUTH,IEEE80211_STA_ASSOC,IEEE80211_STA_AUTHORIZED };
static void put_unaligned_le32(uint32_t v,void *p) {memcpy(p,&v,4);}
static uint32_t get(const void *p) {uint32_t v;memcpy(&v,p,4);return v;}
#define get_unaligned_le32 get
static struct rtl_ax_ap *rtl_ax_monitor_radio(struct ieee80211_hw *hw) { return hw->radio; }
static int rtl_ax_station_add(struct ieee80211_hw *hw,struct ieee80211_vif *vif,struct ieee80211_sta *sta) {(void)hw;(void)vif;(void)sta;return 0;}
static int rtl_ax_station_remove(struct ieee80211_hw *hw,struct ieee80211_vif *vif,struct ieee80211_sta *sta) {(void)hw;(void)vif;(void)sta;return 0;}
static int rtl_ax_client_prepare(struct rtl_ax_ap *r,struct ieee80211_vif *v){(void)r;(void)v;return 0;}
static int rtl_ax_client_update(struct rtl_ax_ap *r,struct ieee80211_vif *v,bool assoc){(void)r;(void)v;(void)assoc;return 0;}
static void rtl_ax_client_release(struct rtl_ax_ap *r){(void)r;}
static void ether_addr_copy(u8 *a,const u8 *b){memcpy(a,b,6);}
static void rtl_ax_offload_ready(void *context) {(void)context;}
static int rtl_ax_tx_ni_retire_peer(struct rtl_ax_tx *tx,unsigned macid) {
 assert(!tx->peer_authorized[macid]);
 assert(!get(tx->pe.memory+0x11a00+macid*4));
 return -ETIMEDOUT;
}
'''
test = r'''
int main(void) {
 unsigned char memory[131072]={};
 struct rtl_ax_tx tx={.pe_active=true,.pe={memory}};
 tx.peer_authorized[1]=tx.ni.route_peers[1]=true;
 struct rtl_ax_ap radio={.tx=&tx};radio.peer_authorized[1]=true;
 radio.cfo.samples[1]=(struct rtl_ax_cfo_samples){64,4096};
 struct ieee80211_hw hw={&radio};struct rtl_ax_station station={.macid=1};struct ieee80211_sta sta={.drv_priv=&station};struct ieee80211_vif vif={};
 put_unaligned_le32(1,memory+0x11a04);put_unaligned_le32(1,memory+0x11a08);
 assert(!rtl_ax_sta_state(&hw,&vif,&sta,IEEE80211_STA_AUTHORIZED,IEEE80211_STA_ASSOC));
 assert(radio.offload_result==-ETIMEDOUT && !radio.peer_authorized[1]);
 assert(!get(memory+0x11a04));
 assert(get(memory+0x11a08)==1);
 put_unaligned_le32(42,memory+RTL_AX_NI_TX_ACTIVITY+(8+1)*4);
 put_unaligned_le32(99,memory+RTL_AX_NI_TX_ACTIVITY+(8+3)*4);
 assert(!rtl_ax_sta_state(&hw,&vif,&sta,IEEE80211_STA_ASSOC,IEEE80211_STA_AUTHORIZED));
 assert(station.ba_ni_seen[1]==42 && station.ba_ni_seen[3]==99);
 assert(!station.ba_ni_seen[0] && !station.ba_ni_seen[2]);
 assert(!radio.cfo.samples[1].count && !radio.cfo.samples[1].sum);
 assert(get(memory+0x11a04)==1);
 radio.ap_started=radio.station_ids[1]=radio.station_ids[2]=true;
 radio.io.read32=read32;
 radio.cfo.crystal_default=radio.cfo.crystal_current=64;
 radio.cfo.crystal_upper=127;
 radio.cfo.step[0]=radio.cfo.step[2]=1;
 radio.cfo.samples[1]=(struct rtl_ax_cfo_samples){8,-64};
 radio.cfo.samples[2]=(struct rtl_ax_cfo_samples){64,4096};
 rtl_ax_cfo_watchdog(&radio);
 assert(radio.cfo.sample_peer==1 && radio.cfo.last==-8 && radio.cfo.crystal_current==64);
 assert(cfo_register==((unsigned int)-55 & 0x3fff));
 assert(!radio.cfo.samples[2].count);
 radio.peer_authorized[2]=true;
 radio.cfo.samples[1]=(struct rtl_ax_cfo_samples){8,-64};
 radio.cfo.samples[2]=(struct rtl_ax_cfo_samples){24,576};
 rtl_ax_cfo_watchdog(&radio);
 assert(!radio.cfo.sample_peer && radio.cfo.last==16 && radio.cfo.crystal_current==64);
 assert(cfo_register==107);
 tx.pe_active=false;tx.pe.memory=NULL;
 rtl_ax_tx_peer_authorized(&tx,1,false);assert(!tx.peer_authorized[1]);
 puts("Authorization, CFO MACID reuse, departed-peer exclusion and live-peer weighting passed");
}
'''
with tempfile.TemporaryDirectory(prefix='tyfza1-authorization-') as folder:
    folder = Path(folder)
    body = common + '\n'.join(function(f, n) for f, n in [
        ('tx.c', 'rtl_ax_tx_ni_activity'), ('tx.c', 'rtl_ax_tx_peer_authorized'),
        ('monitor.h', 'rtl_ax_sta_state'), ('cfo.h', 'rtl_ax_cfo_digital'),
        ('monitor.h', 'rtl_ax_cfo_watchdog')]) + test
    source, binary = folder / 'authorization.c', folder / 'authorization'
    source.write_text(body)
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', str(source), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
