#!/usr/bin/env python3
"""Verify PTK slot lifetime and hardware selection across a failed replacement."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('kernel', type=Path)
source = (parser.parse_args().kernel / 'net/mac80211/key.c').read_text()


def function(start):
    a = source.index(start)
    return source[a:source.index('\n}', a) + 3]


stubs = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
static bool warn_on(bool value) {assert(!value); return value;}
#define WARN_ON(v) warn_on(v)
#define WARN(v, ...) (v)
#define NUM_DEFAULT_KEYS 4
#define KEY_FLAG_UPLOADED_TO_HARDWARE 1
#define KEY_FLAG_TAINTED 2
#define IEEE80211_KEY_FLAG_PAIRWISE 1
#define IEEE80211_KEY_FLAG_NO_AUTO_TX 2
#define IEEE80211_KEY_FLAG_GENERATE_MMIC 4
#define IEEE80211_KEY_FLAG_PUT_MIC_SPACE 8
#define IEEE80211_KEY_FLAG_RESERVE_TAILROOM 16
#define IEEE80211_KEY_FLAG_SPP_AMSDU 32
#define WLAN_CIPHER_SUITE_WEP40 1
#define WLAN_CIPHER_SUITE_WEP104 2
#define NL80211_IFTYPE_STATION 2
#define lockdep_assert_wiphy(w) ((void)0)
#define wiphy_dereference(w, ptr) (ptr)
#define sdata_dereference(ptr, sdata) (ptr)
#define rcu_dereference_protected(ptr, test) (ptr)
#define rcu_assign_pointer(ptr, val) ((ptr) = (val))
#define BIT(i) (1U << (i))
#define ATOMIC_INIT(v) (v)
#define atomic_inc_return(p) (++*(p))
typedef int atomic_t;
struct ieee80211_local {bool wowlan;};
struct ieee80211_link_data {struct ieee80211_sub_if_data *sdata; struct ieee80211_key *gtk[8], *default_multicast_key, *default_mgmt_key, *default_beacon_key;};
struct ieee80211_sub_if_data {struct ieee80211_local *local; struct ieee80211_link_data deflink, *link[4]; struct ieee80211_key *keys[4], *default_unicast_key; struct {int type, active_links;} vif; int key_list;};
struct link_sta_info {struct ieee80211_key *gtk[8];};
struct sta_info {struct link_sta_info deflink, *link[4]; struct ieee80211_key *ptk[4]; struct {bool spp_amsdu;} sta;};
struct ieee80211_key {struct {int keyidx, link_id, cipher, flags;} conf; struct ieee80211_sub_if_data *sdata; struct ieee80211_local *local; struct sta_info *sta; int flags, list, color;};
static int hardware_result, installs, tailroom, destroyed;
static void list_add_tail_rcu(int *entry, int *head) {assert(!*entry); *entry=1; (void)head;}
static void list_del_rcu(int *entry) {assert(*entry); *entry=0;}
#define __ieee80211_set_default_key(...) ((void)0)
#define __ieee80211_set_default_mgmt_key(...) ((void)0)
#define __ieee80211_set_default_beacon_key(...) ((void)0)
#define _ieee80211_set_tx_key(...) ((void)0)
#define ieee80211_check_fast_rx(...) ((void)0)
#define ieee80211_debugfs_key_add(...) ((void)0)
#define ieee80211_key_identical(s, o, n) false
#define ieee80211_key_free_unused(k) assert(!(k))
#define increment_tailroom_need_count(s) (++tailroom)
#define decrease_tailroom_need_count(s,n) (tailroom-=(n))
static void ieee80211_pairwise_rekey(struct ieee80211_key *old, struct ieee80211_key *new) {
 if (old && !(new->conf.flags & IEEE80211_KEY_FLAG_NO_AUTO_TX) &&
     (old->flags & KEY_FLAG_UPLOADED_TO_HARDWARE)) old->flags |= KEY_FLAG_TAINTED;
}
static void ieee80211_key_disable_hw_accel(struct ieee80211_key *key) {key->flags &= ~KEY_FLAG_UPLOADED_TO_HARDWARE; tailroom++;}
static int ieee80211_key_enable_hw_accel(struct ieee80211_key *key) {
 installs++; if (!hardware_result) {key->flags |= KEY_FLAG_UPLOADED_TO_HARDWARE; tailroom--;} return hardware_result;
}
static void ieee80211_key_destroy(struct ieee80211_key *key, bool delay) {
 if (key) {assert(!key->list); tailroom--; destroyed++;}
}
'''
checks = r'''
static void check_replace(int mode) {
 installs=tailroom=destroyed=hardware_result=0;
 struct ieee80211_local local={0}; struct ieee80211_sub_if_data s={.local=&local};
 struct sta_info sta={0}; struct ieee80211_key old={.conf={0,-1,4,IEEE80211_KEY_FLAG_PAIRWISE}};
 old.conf.flags |= mode;
 struct ieee80211_key fresh=old, retry=old; s.deflink.sdata=&s;
 assert(ieee80211_key_link(&old,&s.deflink,&sta)==0 && sta.ptk[0]==&old && old.list && !tailroom);
 hardware_result=-EINVAL;
 assert(ieee80211_key_link(&fresh,&s.deflink,&sta)==-EINVAL);
 assert(sta.ptk[0]==&old && old.list && !fresh.list && old.flags==KEY_FLAG_TAINTED && tailroom==1 && destroyed==1);
 hardware_result=0;
 assert(ieee80211_key_link(&retry,&s.deflink,&sta)==0 && installs==3);
 assert(sta.ptk[0]==&retry && retry.list && !old.list && retry.flags==KEY_FLAG_UPLOADED_TO_HARDWARE);
 assert(!tailroom && destroyed==2);
}
int main(void) {
 check_replace(0);
 check_replace(IEEE80211_KEY_FLAG_NO_AUTO_TX);
 puts("mac80211 PTK slot, taint, list, tailroom and hardware retry passed");
}
'''
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / 'test.c'
    path.write_text(stubs + function('static int ieee80211_key_replace(') +
                    function('int ieee80211_key_link(') + checks)
    binary = path.with_suffix('')
    subprocess.run(['cc', '-Wall', '-Werror', str(path), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
