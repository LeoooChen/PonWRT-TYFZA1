#!/usr/bin/env python3
"""A connected STA must withdraw NI before software scan changes its channel."""
from pathlib import Path
import argparse
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/wireless/realtek/rtl_ax_ap/monitor.h').read_text()

def function(name, source=source):
    start = re.search(r'^static .*?\b' + name + r'\([^;]*?\)\s*\{', source, re.M).start()
    end, depth = source.index('{', start) + 1, 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]

common = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stdio.h>
typedef uint8_t u8;
#define BIT(n) (1U<<(n))
#define RTL_AX_CLIENT_MACID 1
#define RTL_AX_8852C 2
enum {NL80211_CHAN_WIDTH_20_NOHT,NL80211_CHAN_WIDTH_20,NL80211_CHAN_WIDTH_40,NL80211_CHAN_WIDTH_80,NL80211_CHAN_WIDTH_160};
struct cfg80211_chan_def {unsigned width,center_freq1;struct {unsigned hw_value;} *chan;};
struct rtl_ax_ap {void *sta_vif;bool scanning,sta_associated,ap_started,ra_sampling;int scan_offload_result,command_mutex,io,tx;unsigned chip;struct {int error;}dfs;};
struct ieee80211_hw {struct rtl_ax_ap *radio;struct {struct cfg80211_chan_def chandef;}conf;};struct ieee80211_vif {int unused;};
static struct rtl_ax_ap *active;static unsigned moved,retired,ready,losses;static int error,channel_error;
static struct rtl_ax_ap *rtl_ax_monitor_radio(struct ieee80211_hw *hw){return hw->radio;}
static int rtl_ax_tx_ni_route(int tx,void *dev,unsigned id){(void)tx;assert(!dev&&!id&&active->scanning&&!active->command_mutex);retired++;return error;}
static void mutex_lock(int *p){assert(!*p);*p=1;}
static void mutex_unlock(int *p){assert(*p);*p=0;}
static void rtl_ax_receive_mode(int *io,unsigned mode){(void)io;assert(mode==(active->ap_started?4U:2U)&&!active->scanning);}
static unsigned ieee80211_frequency_to_channel(unsigned freq){return freq;}
static int rtl_ax_receive_configure(struct rtl_ax_ap *r,unsigned chan,unsigned center,unsigned bw){(void)chan;(void)center;(void)bw;moved++;r->dfs.error=channel_error;return channel_error;}
static void rtl_ax_offload_ready(void *r){assert(r==active&&!active->scanning);ready++;}
struct cfg80211_scan_info {bool aborted;};
static unsigned restarts,aborts;
static void ieee80211_scan_completed(struct ieee80211_hw *hw,struct cfg80211_scan_info *info){assert(hw->radio->scanning&&info->aborted);aborts++;}
static void ieee80211_restart_hw(struct ieee80211_hw *hw){assert(hw->radio->ap_started);restarts++;}
static inline void ieee80211_connection_loss(struct ieee80211_vif *v){assert(v==active->sta_vif);losses++;}
'''
test = r'''
int main(void){
 struct rtl_ax_ap radio={.sta_associated=true,.chip=2};struct ieee80211_hw hw={.radio=&radio};struct ieee80211_vif vif={};radio.sta_vif=&vif;
 struct cfg80211_chan_def channel={.width=NL80211_CHAN_WIDTH_20};
 typeof(*channel.chan) chan={1};channel.chan=&chan;active=&radio;hw.conf.chandef=channel;
 for(unsigned fault=0;fault<2;fault++){
  error=fault?-ETIMEDOUT:0;moved=retired=ready=0;
  rtl_ax_sw_scan_start(&hw,&vif,0);assert(retired==1);
  assert(rtl_ax_chandef_locked(&radio,&channel)==error);assert(moved==!fault);
  rtl_ax_sw_scan_complete(&hw,&vif);assert(ready==1);
  assert(!rtl_ax_chandef_locked(&radio,&channel));
 }
 /* mac80211 attempts the operating channel before sw_scan_complete; a
  * failed restore leaves hardware off-channel even though hw.conf changed. */
 error=0;ready=losses=0;rtl_ax_sw_scan_start(&hw,&vif,0);
 channel_error=-ETIMEDOUT;
 assert(rtl_ax_chandef_locked(&radio,&channel)==-ETIMEDOUT);
 rtl_ax_sw_scan_complete(&hw,&vif);
 assert(!ready&&losses==1&&!radio.sta_associated);
 radio.sta_associated=true;ready=losses=0;channel_error=0;
 rtl_ax_sw_scan_start(&hw,&vif,0);
 radio.dfs.error=-ETIMEDOUT;unsigned before=moved;
 rtl_ax_sw_scan_complete(&hw,&vif);
 assert(moved==before+1&&ready==1&&!losses&&radio.sta_associated);
 radio.sta_associated=false;radio.sta_vif=NULL;radio.ap_started=true;
 error=-EAGAIN;ready=moved=retired=0;
 rtl_ax_sw_scan_start(&hw,&vif,0);assert(retired==1&&aborts==2);
 assert(rtl_ax_chandef_locked(&radio,&channel)==-EAGAIN&&!moved);
 rtl_ax_sw_scan_complete(&hw,&vif);assert(ready==1&&!restarts);
 error=0;ready=0;rtl_ax_sw_scan_start(&hw,&vif,0);
 radio.dfs.error=-ETIMEDOUT;rtl_ax_sw_scan_complete(&hw,&vif);
 assert(moved==1&&ready==1&&!losses&&!restarts);
 rtl_ax_sw_scan_start(&hw,&vif,0);radio.dfs.error=channel_error=-ETIMEDOUT;
 rtl_ax_sw_scan_complete(&hw,&vif);assert(moved==2&&ready==1&&!losses&&restarts==1);
 puts("STA and AP scan withdrawal, channel restore and recovery passed");
}
'''
with tempfile.TemporaryDirectory(prefix='sta-scan-') as directory:
    path = Path(directory)
    (path / 'test.c').write_text(common + '\n'.join(function(name) for name in
        ('rtl_ax_chandef_locked', 'rtl_ax_sw_scan_start', 'rtl_ax_sw_scan_complete')) + test)
    subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                    '-fsanitize=address,undefined', str(path / 'test.c'), '-o', str(path / 'test')], check=True)
    subprocess.run([str(path / 'test')], check=True)

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--kernel', type=Path)
kernel = parser.parse_args().kernel
if kernel:
    scan = (kernel / 'net/mac80211/scan.c').read_text()
    # Both local-channel and off-channel entry points must honor the decision.
    assert scan.count('if (!ieee80211_prep_sw_scan(local, sdata))') == 2
    stubs = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#define SCAN_ABORTED 1
#define SCAN_DECISION 0
#define jiffies 100
#define test_bit(bit, p) (!!(*(p) & (1UL<<(bit))))
struct ieee80211_local {bool emulate_chanctx; unsigned long scanning; int scan_addr, scan_work, leave_oper_channel_time, next_scan_state, scan_channel_idx; struct {void *wiphy;} hw;};
struct ieee80211_sub_if_data {int unused;};
static bool fail;
static unsigned starts, ends, cancels, stops, flushes, filters, channels, queues;
static void drv_sw_scan_start(struct ieee80211_local *l, void *s, int a) {starts++; if(fail) l->scanning |= 1UL<<SCAN_ABORTED;}
static void drv_sw_scan_complete(struct ieee80211_local *l, void *s) {assert(cancels); ends++;}
#define wiphy_delayed_work_cancel(w,x) (++cancels)
#define ieee80211_offchannel_stop_vifs(l) (++stops)
#define ieee80211_flush_queues(l,s,b) (++flushes)
#define ieee80211_configure_filter(l) (++filters)
#define ieee80211_hw_conf_chan(l) (++channels)
#define wiphy_delayed_work_queue(w,x,t) (++queues)
'''
    checks = r'''
int main(void) {
 struct ieee80211_local l={.emulate_chanctx=true}; struct ieee80211_sub_if_data s={0};
 fail=true; assert(ieee80211_start_sw_scan(&l,&s)==-EBUSY);
 assert(starts==1 && cancels==1 && ends==1 && !stops && !flushes && !filters && !channels && !queues);
 l.scanning=0; fail=false; assert(!ieee80211_start_sw_scan(&l,&s));
 assert(starts==2 && cancels==1 && ends==1 && stops==1 && flushes==1 && filters==1 && channels==1 && queues==1);
}
'''
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'test.c'
        path.write_text(stubs + function('ieee80211_prep_sw_scan', scan) + '\n' +
                        function('ieee80211_start_sw_scan', scan) + checks)
        binary = path.with_suffix('')
        subprocess.run(['cc', '-Wall', '-Werror', str(path), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
        print('mac80211 declined scan unwinds before queue stop, flush, filter and channel change')
