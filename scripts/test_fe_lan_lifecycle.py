#!/usr/bin/env python3
"""Run production FE admission/restore with five different LAN register states."""
import hashlib
import json
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
drivers = root / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/ethernet/realtek'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--revision', help='Run the same hardware contract against an older commit')
args = parser.parse_args()
relative = str((drivers / 'rtl9617c-fe.c').relative_to(root))
source = subprocess.check_output(['git', 'show', args.revision + ':' + relative], text=True) if args.revision else (drivers / 'rtl9617c-fe.c').read_text()

def function(name):
    start = re.search(r'^(?:static )?int ' + name + r'\(', source, re.M).start()
    end = source.index('{', start) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]

registers = re.search(r'static const unsigned int fe_registers\[\] = \{.*?\};', source, re.S).group()
common = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <linux/ppp_defs.h>
#include <linux/if_ether.h>
#include "rtl9617c-fe-pipeline.h"
#include "rtl9617c-wifi-format.h"
#define BIT(n) (1U<<(n))
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define WRITE_ONCE(field,value) ((field)=(value))
#define FE_LAN_PORTS 5
#define FE_LAN_RX_CTRL(p) (0xa5f8+0x90*(p))
#define lower_32_bits(v) ((unsigned int)(v))
#define upper_32_bits(v) ((unsigned int)((uint64_t)(v)>>32))
struct mutex {int unused;};
struct list_head {int unused;};
struct rtl_fe_flow {int unused;};
#define list_for_each_entry_safe(p,n,h,m) for(p=NULL,n=NULL;p;p=n)
static void mutex_lock(struct mutex *m){(void)m;}
static void mutex_unlock(struct mutex *m){(void)m;}
struct rtl_fe {
 struct mutex lock;struct list_head flows;
 unsigned int *bridge;
 uint64_t dma;bool prepared,enabled,ni_ready,requested;int error;
 unsigned int saved[64],lan_saved[5],mask_saved[8],classifier_saved[2][7],map_saved[2][4];
 unsigned int wifi_ippb_saved,wifi_ippb,wifi_mask_saved[8],wifi_mask[8];
 unsigned int bridge_mask_saved[6][8],bridge_mask[6][8];
 unsigned int reg[0x10000/4],mask[8],cls[1040][7],map[256];
 struct rtl_fe_cam_protocol protocol_cam[3];unsigned char ppp_protocol_ids[2];
 unsigned int cam[9][64][5];
 unsigned int admission_writes,cache_ready,fail_mask,fail_mask_writes;
};
static unsigned int fe_read(void *ctx,unsigned int reg){struct rtl_fe *f=ctx;assert(reg<0x10000);return f->reg[reg/4];}
static void fe_write(void *ctx,unsigned int reg,unsigned int value){
 struct rtl_fe *f=ctx;assert(reg<0x10000);
 if(reg==0x38c4)f->cache_ready=value==0xa0000000;
 if(reg==0x351c && (value&BIT(10)) && ((value>>4)&63)==32) {
  assert(f->cache_ready && f->reg[0x3860/4]==0x020d0000);
  assert(((f->reg[0x3418/4]>>10)&15)==1 && ((f->reg[0x3424/4]>>10)&15)==0);
  assert(((f->cls[1024][4]>>26)&7)==7 && ((f->cls[1028][4]>>26)&7)==7);
 }
 if(reg==0x38c4 && value==0)assert(!(f->reg[0x351c/4]&BIT(10)));
 if(reg>=0xa5f8 && reg<=0xa838 && !((reg-0xa5f8)%0x90) && ((value>>16)&63)==25){
  assert(((f->reg[0x3240/4]>>14)&3)==2);
  assert(((f->reg[0x3244/4]>>2)&3)==2);
  assert(!(f->mask[1]&BIT(20)) && !(f->wifi_mask[1]&BIT(20)));
  /* Admission follows table bases, cache setup and five output selectors. */
  assert(f->prepared && f->cache_ready && f->reg[0x383c/4]==0x03800000);
  /* Vendor Hash AXI errata must be applied before admitting any LAN. */
  assert((f->reg[0x3944/4]&0x80000001U)==0x80000001U);
  assert(f->reg[0x3948/4]&1U);
  assert((f->reg[0x3c80/4]&255)==255);
  assert((f->reg[0x3940/4]&0xffff)==0xd0d0); /* Failed checks bypass the hit action. */
  assert(!(f->mask[6]&BIT(25)) && !(f->wifi_mask[6]&BIT(25)));
  for(unsigned int i=0;i<6;i++)assert(!(f->bridge_mask[i][6]&BIT(25)));
  assert(f->reg[0x351c/4]&BIT(12)); /* PE pads shortened Ethernet frames. */
  assert((f->reg[0x3508/4]&0x1f00)==0x1f00); /* TX MIB deltas require wrap mode. */
  assert((f->reg[0x30cc/4]&0xfff)==0xf21); /* TTL exceptions retain the original packet. */
  assert(f->reg[0x30a4/4]==0x8001b000U); /* Preserve the active PON stream before admission. */
  assert((f->reg[0xa1e0/4]&1023)==1023 && (f->reg[0x3400/4]&BIT(19)));
  assert(!(f->cls[1028][6]&BIT(16)));f->admission_writes++;
 }
 f->reg[reg/4]=value;
}
static int fe_access(void *ctx,unsigned int reg,unsigned int value){
 struct rtl_fe *f=ctx;unsigned int index=value&255,i;
 if(reg==0x11dc){
  assert(index==RTL_WIFI_SOURCE);
  if(value&BIT(30))f->wifi_ippb=f->reg[0x11e0/4];else f->reg[0x11e0/4]=f->wifi_ippb;
 } else if(reg==0x3200){
  unsigned int bank=(value>>16)&15;index=value&63;assert(bank==2||bank==8);
  for(i=0;i<5;i++)if(value&BIT(30))f->cam[bank][index][i]=f->reg[(0x3214-i*4)/4];
  else f->reg[(0x3214-i*4)/4]=f->cam[bank][index][i];
 } else if(reg==0x3910){
  if(f->fail_mask){f->fail_mask=0;return -ETIMEDOUT;}
  if((value&BIT(30)) && f->fail_mask_writes){f->fail_mask_writes--;return -ETIMEDOUT;}
  unsigned int bank=(value>>6)&1;
  unsigned int slot=value&63;
  unsigned int *selected=slot==63?f->mask:slot==62?f->wifi_mask:f->bridge_mask[61-slot];
  for(i=0;i<4;i++)if(value&BIT(30))selected[bank*4+i]=f->reg[(0x3920-i*4)/4];
  else f->reg[(0x3920-i*4)/4]=selected[bank*4+i];
 } else if(reg==0x33b0){
  unsigned int side=value&0x3fff;assert(side<1040);
  if(value&BIT(30))assert(!(f->reg[0x351c/4]&BIT(10)));
  for(i=0;i<7;i++)if(value&BIT(30))f->cls[side][i]=f->reg[(0x33cc-i*4)/4];
  else f->reg[(0x33cc-i*4)/4]=f->cls[side][i];
 } else if(reg==0x1654){
  if(value&BIT(30))f->map[index]=f->reg[0x1658/4];else f->reg[0x1658/4]=f->map[index];
 } else {
  assert(reg==0x393c && value==1);
  /* A table clear must never occur while any LAN still admits FE traffic. */
  for(i=0;i<5;i++)assert(fe_read(f,0xa5f8+i*0x90)==f->lan_saved[i]);
 }
 return 0;
}
static struct rtl_dq_io fe_io(struct rtl_fe *f){return (struct rtl_dq_io){f,fe_read,fe_write,fe_access};}
static void fe_collect_ports(struct rtl_fe *f){(void)f;}
static int fe_delete(struct rtl_fe *f,struct rtl_fe_flow *p){(void)f;(void)p;assert(0);return 0;}
static struct rtl_fe *ingress;
static inline void synchronize_net(void){
 if(!ingress)return;
 assert(!ingress->enabled && ingress->prepared && ingress->cache_ready);
 ingress=NULL;
}
static inline void fe_bridge_invalidate_pending(unsigned int *epoch){
 assert(!ingress);if(epoch)(*epoch)++;
}
static void usleep_range(unsigned int a,unsigned int b){assert(!ingress && a==1000 && b==2000);}
'''
lan_defines = re.search(r'^#define FE_LAN_PORTS[^\n]*\n#define FE_LAN_RX_CTRL[^\n]*', source, re.M)
if lan_defines:
    common = common.replace('#define FE_LAN_PORTS 5\n#define FE_LAN_RX_CTRL(p) (0xa5f8+0x90*(p))', lan_defines.group())
test = r'''
int main(void){
 struct rtl_fe f={.dma=0x03800000,.wifi_ippb=0xa5000004,.ni_ready=true};unsigned int lan[5],old_regs[64],old_mask[8],old_cls[1040][7],old_map[256],old_demux,old_wifi_mask[8];
 unsigned int old_bridge_mask[6][8];
 for(unsigned int i=0;i<0x10000/4;i++)f.reg[i]=0x80000000U+i;
 struct rtl_dq_io io=fe_io(&f);
 struct rtl_fe_cam_protocol binding={};
 unsigned int staged=f.reg[0x3214/4];
 assert(rtl_fe_cam_protocol_get(&io,&binding,2,0x8864)==-EBUSY && !binding.created);
 binding.created=1;
 assert(rtl_fe_cam_protocol_put(&io,&binding)==-EBUSY && binding.created);
 assert(f.reg[0x3214/4]==staged);
 f.reg[0x3200/4]=0;
 f.reg[0x30a4/4]=0x0001b000U;
 f.reg[0x3240/4]=0;
 f.reg[0x3244/4]=0x5000;
 for(unsigned int i=0;i<5;i++)f.reg[(0xa5f8+i*0x90)/4]=lan[i]=0x18100400U|(i<<24);
 for(unsigned int i=0;i<8;i++){f.mask[i]=old_mask[i]=0x55000000+i;f.wifi_mask[i]=old_wifi_mask[i]=0xaa550000+i;}
 for(unsigned int s=0;s<6;s++)for(unsigned int i=0;i<8;i++)
  f.bridge_mask[s][i]=old_bridge_mask[s][i]=0x5a000000+s*8+i;
 for(unsigned int s=0;s<1040;s++)for(unsigned int i=0;i<7;i++)f.cls[s][i]=old_cls[s][i]=0x11000000+s*7+i;
 for(unsigned int i=0;i<256;i++)f.map[i]=old_map[i]=0x100+i;
 for(unsigned int i=0;i<ARRAY_SIZE(fe_registers);i++)old_regs[i]=fe_read(&f,fe_registers[i]);
 old_demux=fe_read(&f,0xa1e0);
 for(unsigned int cycle=0;cycle<3;cycle++){
  assert(!rtl_fe_enable(&f,false) && f.enabled && f.prepared);
  assert(fe_read(&f,0x3240)==0x8000 && fe_read(&f,0x3244)==0x5008);
  for(unsigned int row=1024;row<=1028;row+=4){
   assert(((f.cls[row][4]>>26)&7)==7);
   assert(((f.cls[row][4]>>30)|(f.cls[row][5]<<2))%1024==16);
  }
  assert(f.wifi_ippb==0xa5000012);
  assert(fe_read(&f,0x3700)==8 && fe_read(&f,0x3704)==63 && fe_read(&f,0x3708)==318);
  assert(fe_read(&f,0x370c)==(61|2U<<8) && fe_read(&f,0x3710)==(60|3U<<8));
  assert(fe_read(&f,0x371c)==(57|6U<<8) && fe_read(&f,0x3720)==(56|7U<<8));
  assert(f.ppp_protocol_ids[0]==1 && f.ppp_protocol_ids[1]==2);
  assert(f.cam[2][0][0]==0x18864 && f.cam[8][0][0]==0x10021 && f.cam[8][1][0]==0x10057);
  for(unsigned int b=0;b<256;b++)assert(((f.wifi_mask[b/32]>>(b%32))&1)==((b>=135 && b<143)?0:((f.mask[b/32]>>(b%32))&1)));
  for(unsigned int i=0;i<5;i++)assert(fe_read(&f,0xa5f8+i*0x90)==((lan[i]&~(63U<<16))|(25U<<16)));
  assert(!(f.cls[1028][6]&BIT(16)) && (f.cls[1024][6]&BIT(16)) && ((f.cls[1024][6]>>17)&63)==7);
  assert(((fe_read(&f,0x3418)>>10)&15)==1 && ((fe_read(&f,0x3424)>>10)&15)==0);
  assert((fe_read(&f,0x351c)&BIT(10)) && ((fe_read(&f,0x351c)>>4)&63)==32);
  /* Profile defaults start at 1024 | (profile << 2); all other rows survive. */
  for(unsigned int row=0;row<1040;row++)
   if(row!=1024 && row!=1028)assert(!memcmp(f.cls[row],old_cls[row],sizeof(old_cls[row])));
  assert(fe_read(&f,0xa1e0)==(old_demux|0x3ff));
  unsigned int writes=f.admission_writes;assert(!rtl_fe_enable(&f,false) && f.admission_writes==writes);
  assert(!rtl_fe_disable(&f) && !f.enabled && !f.prepared);
  assert(fe_read(&f,0x30a4)==0x0001b000U);
  assert(f.wifi_ippb==0xa5000004);
  for(unsigned int i=0;i<5;i++)assert(fe_read(&f,0xa5f8+i*0x90)==lan[i]);
  for(unsigned int i=0;i<ARRAY_SIZE(fe_registers);i++)assert(fe_read(&f,fe_registers[i])==old_regs[i]);
  assert(!memcmp(f.mask,old_mask,sizeof(old_mask)) && !memcmp(f.cls,old_cls,sizeof(old_cls)));
  assert(!memcmp(f.wifi_mask,old_wifi_mask,sizeof(old_wifi_mask)));
  assert(!memcmp(f.bridge_mask,old_bridge_mask,sizeof(old_bridge_mask)));
  assert(!memcmp(f.map,old_map,sizeof(old_map)));
  assert(!rtl_fe_disable(&f));
  assert(!f.cam[2][0][0] && !f.cam[8][0][0] && !f.cam[8][1][0]);
 }
 assert(f.admission_writes==15);
 fe_write(&f,0x3240,0x55aa7fff);
 fe_write(&f,0x3244,0xa55a5ff7);
 assert(!rtl_fe_enable(&f,false));
 assert(fe_read(&f,0x3240)==0x55aabfff && fe_read(&f,0x3244)==0xa55a5ffb);
 assert(!rtl_fe_disable(&f));
 assert(fe_read(&f,0x3240)==0x55aa7fff && fe_read(&f,0x3244)==0xa55a5ff7);
 fe_write(&f,0x3240,0);
 fe_write(&f,0x3244,0x5000);
 f.fail_mask=1;assert(rtl_fe_enable(&f,false)==-ETIMEDOUT && !f.enabled && !f.prepared);
 for(unsigned int i=0;i<5;i++)assert(fe_read(&f,0xa5f8+i*0x90)==lan[i]);
 /* Warm parser state can place the PPP protocols at arbitrary CAM rows. */
 f.cam[2][11][0]=0x18864;f.cam[8][5][0]=0x10021;f.cam[8][9][0]=0x10057;
 assert(!rtl_fe_enable(&f,false));
 assert(f.ppp_protocol_ids[0]==6 && f.ppp_protocol_ids[1]==10);
 for(unsigned int i=0;i<3;i++)assert(!f.protocol_cam[i].created);
 assert(!rtl_fe_disable(&f));
 assert(f.cam[2][11][0]==0x18864 && f.cam[8][5][0]==0x10021 && f.cam[8][9][0]==0x10057);
 /* Fail a table write during prepare and again during its rollback. */
 f.fail_mask_writes=2;
 assert(rtl_fe_enable(&f,false)==-ETIMEDOUT && !f.enabled && f.prepared);
 f.fail_mask_writes=1;
 assert(rtl_fe_enable(&f,false)==-ETIMEDOUT && !f.enabled && f.prepared);
 assert(!memcmp(f.saved,old_regs,ARRAY_SIZE(fe_registers)*sizeof(old_regs[0])));
 assert(!rtl_fe_enable(&f,false) && f.enabled);
 assert(!rtl_fe_disable(&f) && !f.prepared);
 for(unsigned int i=0;i<ARRAY_SIZE(fe_registers);i++)assert(fe_read(&f,fe_registers[i])==old_regs[i]);
 /* A failed normal disable has the same unfinished ownership. */
 assert(!rtl_fe_enable(&f,false));
 f.fail_mask_writes=1;
 assert(rtl_fe_disable(&f)==-ETIMEDOUT && !f.enabled && f.prepared);
 assert(!rtl_fe_enable(&f,false));
 assert(!rtl_fe_disable(&f));
 for(unsigned int i=0;i<ARRAY_SIZE(fe_registers);i++)assert(fe_read(&f,fe_registers[i])==old_regs[i]);
 puts("Five-LAN FE:ordered admission,physical source preservation,direct L2TM output,three exact restore cycles and failed preparation passed");
 puts("FE rollback: failed prepare/disable preserves original snapshots across re-enable and repeated rollback failure");
#ifdef TEST_NI
 unsigned int epoch=0;
 f.bridge=&epoch;
 assert(!rtl_fe_enable(&f,false));
 ingress=&f;
 assert(!rtl_fe_disable(&f) && !ingress && epoch==1);
 assert(!rtl_fe_disable(&f) && epoch==1);
 assert(!rtl_fe_set_ni_ready(&f,false));
 assert(rtl_fe_enable(&f,false)==-EAGAIN && !f.requested && !f.enabled && !f.prepared);
 assert(!rtl_fe_enable(&f,true) && f.requested && !f.enabled && !f.prepared);
 assert(!rtl_fe_disable(&f) && !f.requested);
 assert(!rtl_fe_set_ni_ready(&f,true) && !f.enabled);
 assert(!rtl_fe_set_ni_ready(&f,false));
 assert(!rtl_fe_enable(&f,true) && !f.enabled);
 assert(rtl_fe_enable(&f,false)==-EAGAIN && f.requested && !f.enabled);
 unsigned int sched=BIT(31)|BIT(15)|BIT(9)|BIT(8)|15;
 fe_write(&f,0x2300,sched);
 fe_write(&f,0x2394,0x1234);
 for(unsigned int cycle=0;cycle<2;cycle++){
  for(unsigned int port=0;port<5;port++)fe_write(&f,FE_LAN_RX_CTRL(port),lan[port]);
  assert(!rtl_fe_set_ni_ready(&f,true) && f.enabled && f.prepared);
  for(unsigned int port=0;port<5;port++)assert(((fe_read(&f,FE_LAN_RX_CTRL(port))>>16)&63)==25);
  assert(!rtl_fe_set_ni_ready(&f,false) && !f.enabled && f.requested);
  assert(fe_read(&f,0x2300)==sched && fe_read(&f,0x2394)==0x1234);
 }
 f.fail_mask=1;
 assert(rtl_fe_set_ni_ready(&f,true)==-ETIMEDOUT && !f.enabled && f.requested);
 assert(!rtl_fe_enable(&f,false) && f.enabled);
 assert(!rtl_fe_oam_configure(&f));
 assert(!rtl_fe_disable(&f));
 assert(fe_read(&f,0x2300)==(sched|BIT(12)) && fe_read(&f,0x2394)==(0xff|(6<<16)));
 for(unsigned int index=15;index<256;index+=64)assert(f.map[index]==12);
 assert(!rtl_fe_enable(&f,false) && !rtl_fe_disable(&f));
 assert(fe_read(&f,0x2300)==(sched|BIT(12)));
 puts("NI first/last user, deferred FE cancel and retry, LAN routing and OAM scheduler ownership passed");
#endif
}
'''
functions = ['fe_prepare', 'fe_restore']
if re.search(r'^static int fe_disable_locked\(', source, re.M):
    functions.append('fe_disable_locked')
if 'int rtl_fe_set_ni_ready(' in source:
    functions += ['fe_enable_locked', 'rtl_fe_set_ni_ready', 'rtl_fe_oam_configure']
    common += '#define TEST_NI\n'
else:
    test = test.replace('rtl_fe_enable(&f,false)', 'rtl_fe_enable(&f)')
functions += ['rtl_fe_enable', 'rtl_fe_disable']
with tempfile.TemporaryDirectory(dir=root / 'artifacts', prefix='fe-lan-lifecycle-') as work:
    path = Path(work) / 'test.c'
    binary = Path(work) / 'test'
    path.write_text(common + registers + '\n' + '\n'.join(function(n) for n in functions) + test)
    subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-g', '-fsanitize=address,undefined',
        '-I', str(drivers), str(path), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
(root / 'logs/fe-five-lan-lifecycle.json').write_text(json.dumps({
    'production_source_sha256': hashlib.sha256(source.encode()).hexdigest(),
    'LAN_ports': [0, 1, 2, 3, 4], 'exact_enable_disable_cycles': 3,
    'failed_prepare_admits_no_LAN': True,
    'GEM_gate_opens_after_CLS_defaults_LPB_cache_and_closes_before_restore': True,
    'PON_stream_identity_enabled_before_admission_and_restored': True,
    'both_CLS_defaults_supply_CPU16': True, 'physical_LSPID_preserved': True,
    'failed_rollback_preserves_original_snapshot_on_reenable': True,
    'post_PE_LAN_output': 'NI demux3 to L2TM; upper selectors preserved',
    'sanitizers': ['ASan', 'UBSan'], 'hardware_verified_by_this_test': False,
}, indent=2) + '\n')
