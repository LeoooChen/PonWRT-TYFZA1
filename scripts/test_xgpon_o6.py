#!/usr/bin/env python3
"""Execute the production XGTC IRQ for short O5/O6 signal-loss transitions."""
from pathlib import Path
import argparse,re,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
relative=Path('port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/ethernet/realtek')
drivers=root/relative
parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--revision');args=parser.parse_args()
source=subprocess.check_output(['git','show',f'{args.revision}:{relative}/rtl9617c-pon-xgpon.c'],cwd=root,text=True) if args.revision else (drivers/'rtl9617c-pon-xgpon.c').read_text()
def function(name):
 start=re.search(r'^(?:static )?(?:int|void|unsigned int) '+name+r'\(',source,re.M).start()
 end=source.index('{',start)+1;depth=1
 while depth:depth+=(source[end]=='{')-(source[end]=='}');end+=1
 return source[start:end]+'\n'
model=r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
#include "rtl9617c-pon-mode.h"
#include "rtl9617c-xgpon-hw.h"
#include "rtl9617c-xgtc-recovery.h"
typedef uint8_t u8;typedef uint16_t u16;typedef uint32_t u32;typedef uint64_t u64;
#define BIT(n) (1U<<(n))
#define GENMASK(h,l) ((~0U>>(31-(h)))&(~0U<<(l)))
#define HZ 100
#define jiffies 0UL
#define system_wq 0
#define msecs_to_jiffies(n) ((n)/10)
#define mod_delayed_work(q,w,t) ((void)(q),assert((t)==10),(w)->pending++)
#define lockdep_assert_held(p) assert(*(p))
#define spin_lock_bh(p) ((void)(p))
#define spin_unlock_bh(p) ((void)(p))
#define dev_info(...) ((void)0)
#define dev_err(...) ((void)0)
#define mutex_lock(p) (assert(!*(p)),*(p)=1)
#define mutex_unlock(p) (assert(*(p)),*(p)=0)
#define netif_running(p) ((void)(p),true)
#define gpiod_set_value_cansleep(p,v) (*(int*)(p)=(v))
#define msleep(n) assert((n)==1)
#define rtl_pon_serdes_restart_locked(p) (assert((p)->lock && (p)->control_lock),0)
#define rtl_pon_xgpon_stop_locked(p) ((void)(p))
#define readl_poll_timeout(p,v,c,d,t) ({v=readl(p);(c)?0:-ETIMEDOUT;})
#define to_delayed_work(w) (w)
#define container_of(p,t,m) ((t*)((char*)(p)-offsetof(t,m)))
#define time_after_eq(a,b) ((long)((a)-(b))>=0)
struct net_device {bool carrier;};
struct work_struct {unsigned int pending;};
struct rtl9617c_pon {
 int lock,control_lock,mode,omci_key_lock,xgpon_activation_error,serdes_error;
 unsigned char *mac;void *serdes_init,*dev,*top_irq,*tx_disable;
 bool mac_prepared,puc_configured,pdc_configured,xgpon_watchdog_armed,xgpon_rogue_pending;
 bool xgpon_restart_pending;
 struct rtl_xgpon_omcc_aes xgpon_aes;
 unsigned int xgpon_restore_tcont[32],xgpon_reset_reason;
 struct rtl_xgtc_puc_saved xgpon_puc_saved;
 bool xgpon_restore_pending;unsigned long xgpon_restore_at;
 unsigned int xgpon_health_state;unsigned long xgpon_health_at;
 bool xgpon_enabled,xgpon_omcc_ready,xgpon_omcc_pending,xgpon_key_ready,omci_master_key_valid,itu_paths_ready,xgpon_recover,fe_enabled;
 u32 xgpon_last_irq,xgpon_last_transitions;u64 xgpon_irq_count,xgpon_deactivations,ploam_mic_errors,ploam_rx,itu_line_epoch;
 unsigned int xgpon_key_valid,xgpon_key_state,xgpon_last_state,xgpon_omcc_id;
 u8 xgpon_serial[8];struct net_device *omci_device;struct work_struct xgpon_recovery_work,xgpon_health_work;
};
static unsigned int invalidated;
static bool expect_key_reset;
static unsigned int *mmio;
static unsigned int upstream[256];static bool fail_usgem;static unsigned int fail_command;
static unsigned int readl(const void *p){unsigned int v=*(const unsigned int*)p;return p==mmio+0x4618/4 && !fail_usgem?v&~BIT(31):v;}
static void writel(unsigned int v,void *p){
 if(p==mmio+0x4618/4 && v==fail_command)fail_usgem=true;
 if(p==mmio+0x4118/4){*(unsigned int*)p&=~v;return;}
 *(unsigned int*)p=v;
 if(p==mmio+0x4618/4 && (v&BIT(31)) && !fail_usgem){
  if(v&BIT(30))upstream[v&255]=mmio[0x461c/4];
  else mmio[0x461c/4]=upstream[v&255];
 }
}
static void rtl_pon_update(void *p,unsigned int mask,unsigned int v){writel((readl(p)&~mask)|v,p);}
static unsigned int get_unaligned_be16(const void *p){const u8 *b=p;return b[0]<<8|b[1];}
static int rtl_pon_xgpon_omci_key(struct rtl9617c_pon *p,const u8 *tag){
 if(expect_key_reset){assert(!p->xgpon_key_ready && !p->omci_master_key_valid && !p->xgpon_omcc_ready && tag[0]==0x42);expect_key_reset=false;}
 p->xgpon_key_ready=true;return 0;
}
static int rtl_pon_xgpon_ack_update(struct rtl9617c_pon *p){(void)p;return 0;}
static void rtl_pon_xgpon_key_irq(struct rtl9617c_pon *p,u32 a,u32 b){(void)p;(void)a;(void)b;}
static void rtl_pon_dying_gasp_prepare(struct rtl9617c_pon *p){(void)p;}
static void rtl_pon_dying_gasp_stop(struct rtl9617c_pon *p){(void)p;}
static void netif_carrier_on(struct net_device *d){d->carrier=true;}
static void netif_carrier_off(struct net_device *d){d->carrier=false;}
static int rtl_pon_itu_paths_invalidate(struct rtl9617c_pon *p,enum rtl_pon_mode mode){assert(p->lock && p->mode==mode);p->itu_paths_ready=false;invalidated++;return 0;}
static void rtl_pon_itu_carrier(struct rtl9617c_pon *p){(void)p;}
static void schedule_delayed_work(struct work_struct *w,unsigned int delay){assert(delay==0 || delay==HZ || delay==10);w->pending++;}
#define rtl_xgpon_health_check(p,s) 0U
#define rtl_xgpon_mac_restart_locked(p,phy) (assert(0),0)
'''
cases=r'''
int main(void){
 setvbuf(stdout,NULL,_IOLBF,0);
 for(int mode=RTL_PON_XGPON;mode<=RTL_PON_XGSPON;mode++){
  u32 regs[0xc000/4]={},sds=0,top[2]={};int gpio=1;
  struct net_device omci={.carrier=true};
  struct rtl9617c_pon pon={.control_lock=1,.mode=mode,.mac=(void*)regs,.serdes_init=&sds,
   .top_irq=top,.tx_disable=&gpio,.omci_device=&omci,
   .mac_prepared=true,.puc_configured=true,.pdc_configured=true};
  mmio=regs;const struct rtl_dq_io io={&pon,rtl_xgpon_read,rtl_xgpon_write,rtl_xgpon_indirect};
  rtl_xgpon_mac_parameters(&io,mode==RTL_PON_XGSPON);
  assert(regs[0x4d2c/4]==0x07a3dfff);
  assert(!rtl_pon_xgpon_activation_locked(&pon,true));
  assert(regs[0x411c/4]==BIT(5) && (regs[0x400c/4]&BIT(0)));
  pon.lock=1;pon.xgpon_last_state=3;pon.xgpon_omcc_ready=true;
  pon.xgpon_key_ready=true;pon.itu_paths_ready=true;
  regs[0x4d28/4]=BIT(6);regs[0x4d30/4]=4;
  if((regs[0x4d28/4]&regs[0x4d2c/4]) && (regs[0x4d20/4]&1) && (regs[0x400c/4]&BIT(2)))
   rtl_pon_xgpon_irq(&pon);
  assert(!omci.carrier && pon.itu_paths_ready);
  regs[0x4d28/4]=BIT(27);regs[0x4d30/4]=3;
  if((regs[0x4d28/4]&regs[0x4d2c/4]) && (regs[0x4d20/4]&1) && (regs[0x400c/4]&BIT(2)))
   rtl_pon_xgpon_irq(&pon);
  printf("mode=%d configured transition mask=%08x O6 resync carrier=%u\n",mode,regs[0x4d2c/4],omci.carrier);
  assert(omci.carrier && pon.itu_paths_ready && !pon.itu_line_epoch && !pon.xgpon_recover);
 }
 for(int mode=RTL_PON_XGPON;mode<=RTL_PON_XGSPON;mode++)
 for(unsigned int state=3;state<=4;state++){
  u32 regs[0xc000/4]={},sds=1U<<4;struct net_device omci={.carrier=true};
  mmio=regs;
  struct rtl9617c_pon pon={.lock=1,.mode=mode,.mac=(void*)regs,.serdes_init=&sds,
   .omci_device=&omci,.xgpon_enabled=true,.xgpon_omcc_ready=true,.xgpon_key_ready=true,
   .omci_master_key_valid=true,.itu_paths_ready=true,.fe_enabled=true,.xgpon_last_state=3,
   .xgpon_key_valid=3,.xgpon_key_state=4,.xgpon_omcc_id=17};
  regs[0x4004/4]=mode==RTL_PON_XGSPON?2:1;
  regs[0x4d28/4]=regs[0x4d2c/4]=BIT(6)|(state==3?BIT(27):0);
  regs[0x4d30/4]=state;invalidated=0;
  rtl_pon_xgpon_irq(&pon);
  printf("mode=%d ACTP=%u recovery=%u scheduled=%u active=%u SDS=%x\n",mode,state,pon.xgpon_recover,pon.xgpon_recovery_work.pending,regs[0x4004/4],sds);
  assert(!pon.xgpon_recover && !pon.xgpon_recovery_work.pending);
  assert(regs[0x4004/4]==(mode==RTL_PON_XGSPON?2U:1U) && sds==BIT(4));
  assert(pon.xgpon_key_ready && pon.xgpon_omcc_ready && pon.omci_master_key_valid);
  assert(pon.fe_enabled && !pon.itu_line_epoch);
  assert(omci.carrier==(state==3) && !invalidated && pon.itu_paths_ready);
  if(state==4){
   regs[0x4d28/4]=regs[0x4d2c/4]=BIT(27);regs[0x4d30/4]=3;
   rtl_pon_xgpon_irq(&pon);
   assert(omci.carrier && pon.itu_paths_ready && !pon.xgpon_recover && !pon.itu_line_epoch);
   pon.xgpon_key_ready=false;regs[0x4d30/4]=4;pon.itu_paths_ready=true;
   rtl_pon_xgpon_irq(&pon);
   assert(!omci.carrier && !pon.itu_paths_ready && invalidated==1);
  }
 }
 for(int mode=RTL_PON_XGPON;mode<=RTL_PON_XGSPON;mode++){
  u32 regs[0xc000/4]={},sds=BIT(4);struct net_device omci={};u8 packet[48]={};
  struct rtl9617c_pon pon={.lock=1,.mode=mode,.mac=(void*)regs,.serdes_init=&sds,
   .omci_device=&omci,.xgpon_enabled=true,.xgpon_key_ready=true,.fe_enabled=true,
   .xgpon_last_state=1,.xgpon_serial={'T','E','S','T',1,2,3,4}};
  mmio=regs;packet[2]=3;packet[5]=17;memcpy(packet+6,pon.xgpon_serial,8);
  for(unsigned int i=0;i<48;i+=4)regs[(0x4b80+i)/4]=(u32)packet[i]<<24|(u32)packet[i+1]<<16|(u32)packet[i+2]<<8|packet[i+3];
  regs[0x4b28/4]=BIT(31);regs[0x4d30/4]=2;
  regs[0x4d28/4]=regs[0x4d2c/4]=BIT(12);
  rtl_pon_xgpon_irq(&pon);
  printf("mode=%d Assign-ONU-ID in O4: OMCC=%u carrier=%u\n",mode,pon.xgpon_omcc_ready,omci.carrier);
  assert(pon.xgpon_omcc_ready && pon.xgpon_omcc_id==17 && !omci.carrier);
  regs[0x4d30/4]=3;regs[0x4d28/4]=regs[0x4d2c/4]=BIT(17);
  rtl_pon_xgpon_irq(&pon);
  assert(omci.carrier && pon.xgpon_omcc_ready && !pon.itu_line_epoch);
 }
 for(int mode=RTL_PON_XGPON;mode<=RTL_PON_XGSPON;mode++)
 for(unsigned int state=2;state<=3;state++){
  u32 regs[0xc000/4]={},sds=BIT(4);struct net_device omci={.carrier=true};u8 frames[2][48]={};
  struct rtl9617c_pon pon={.lock=1,.mode=mode,.mac=(void*)regs,.serdes_init=&sds,
   .omci_device=&omci,.xgpon_enabled=true,.xgpon_key_ready=true,.xgpon_omcc_ready=true,
   .omci_master_key_valid=true,.itu_paths_ready=true,.fe_enabled=true,.xgpon_last_state=3,
   .xgpon_key_valid=3,.xgpon_key_state=4,.xgpon_omcc_id=77,.xgpon_serial={'T','E','S','T',1,2,3,4}};
  mmio=regs;frames[0][2]=1;frames[0][25]=0x42;
  frames[1][2]=3;frames[1][5]=17;memcpy(frames[1]+6,pon.xgpon_serial,8);
  for(unsigned int b=0;b<2;b++)for(unsigned int i=0;i<48;i+=4)
   regs[(0x4b80+b*48+i)/4]=(u32)frames[b][i]<<24|(u32)frames[b][i+1]<<16|(u32)frames[b][i+2]<<8|frames[b][i+3];
  regs[0x4b28/4]=BIT(31)|BIT(30);regs[0x4b2c/4]=BIT(31);
  regs[0x4d30/4]=state;regs[0x4d28/4]=regs[0x4d2c/4]=BIT(11)|BIT(12);
  expect_key_reset=true;invalidated=0;rtl_pon_xgpon_irq(&pon);
  assert(!expect_key_reset && pon.itu_line_epoch==1 && invalidated==1 && !pon.itu_paths_ready);
  assert(pon.xgpon_key_ready && pon.xgpon_omcc_ready && pon.xgpon_omcc_id==17);
  assert(!pon.omci_master_key_valid && !pon.xgpon_key_valid && !pon.xgpon_key_state);
  assert(omci.carrier==(state==3) && pon.xgpon_recover==(state==2));
 }
 for(int mode=RTL_PON_XGPON;mode<=RTL_PON_XGSPON;mode++){
  u32 regs[0xc000/4]={},sds=BIT(4);struct net_device omci={};int gpio=0;
  struct rtl9617c_pon pon={.lock=1,.mode=mode,.mac=(void*)regs,.serdes_init=&sds,.omci_device=&omci,.tx_disable=&gpio,.xgpon_enabled=true};
  mmio=regs;regs[0x4004/4]=mode==RTL_PON_XGPON?1:2;
  regs[0x4d30/4]=5;rtl_pon_xgpon_irq(&pon);assert(gpio==1);
  regs[0x4d30/4]=1;rtl_pon_xgpon_irq(&pon);assert(gpio==0);
  regs[0x4d30/4]=4;rtl_pon_xgpon_irq(&pon);assert(gpio==0);
  pon.xgpon_last_state=0;
  regs[0x4d28/4]=regs[0x4d2c/4]=BIT(6);regs[0x4d30/4]=1;
  rtl_pon_xgpon_irq(&pon);
  assert(!pon.xgpon_recover && !pon.xgpon_recovery_work.pending);
  pon.xgpon_last_state=4;regs[0x4d28/4]=regs[0x4d2c/4]=BIT(23);regs[0x4d30/4]=BIT(4);
  rtl_pon_xgpon_irq(&pon);
  assert(pon.xgpon_recover && pon.xgpon_recovery_work.pending==1 && pon.itu_line_epoch==1);
  assert(regs[0x4004/4]==(mode==RTL_PON_XGPON?1U:2U) && sds==BIT(4));
  assert((regs[0x4d30/4]&(3U<<16))==BIT(16));
 }
 for(int mode=RTL_PON_XGPON;mode<=RTL_PON_XGSPON;mode++){
  u32 regs[0xc000/4]={};struct net_device omci={.carrier=true};
  struct rtl9617c_pon pon={.lock=1,.mode=mode,.mac=(void*)regs,.omci_device=&omci,
   .xgpon_enabled=true,.xgpon_omcc_ready=true,.xgpon_key_ready=true,.xgpon_last_state=3};
  mmio=regs;memset(upstream,0,sizeof(upstream));for(unsigned int i=0;i<8;i++)upstream[i]=BIT(16)|17;
  upstream[8]=0x71234;regs[0x4d30/4]=3;regs[0x411c/4]=regs[0x4118/4]=BIT(5);
  rtl_pon_xgpon_irq(&pon);
  for(unsigned int i=0;i<8;i++)assert(upstream[i]==(BIT(17)|BIT(16)|17));
  assert(upstream[8]==0x71234 && !regs[0x4118/4] && omci.carrier);
  regs[0x4d30/4]=4;rtl_pon_xgpon_irq(&pon);assert(!omci.carrier && pon.xgpon_omcc_ready);
  regs[0x4d30/4]=3;regs[0x4118/4]=BIT(5);fail_command=0xc0000003U;rtl_pon_xgpon_irq(&pon);
  assert(pon.xgpon_aes.error==-ETIMEDOUT && !pon.xgpon_omcc_ready && !omci.carrier);
  assert(!(upstream[0]&BIT(17)) && (upstream[3]&BIT(17)));
  pon.lock=0;rtl_pon_xgpon_health(&pon.xgpon_health_work);
  assert(pon.xgpon_aes.error==-ETIMEDOUT && !omci.carrier);
  fail_command=0;fail_usgem=false;pon.xgpon_activation_error=-EBUSY;
  rtl_pon_xgpon_health(&pon.xgpon_health_work);
  assert(!pon.xgpon_aes.error && pon.xgpon_activation_error==-EBUSY && pon.xgpon_omcc_ready && omci.carrier);
  for(unsigned int i=0;i<8;i++)assert(upstream[i]==(BIT(16)|17));
  assert(upstream[8]==0x71234);
  pon.lock=1;regs[0x4118/4]=BIT(5);fail_usgem=true;rtl_pon_xgpon_irq(&pon);
  regs[0x4118/4]=BIT(5);rtl_pon_xgpon_irq(&pon);fail_usgem=false;pon.lock=0;
  rtl_pon_xgpon_health(&pon.xgpon_health_work);
  assert(!pon.xgpon_aes.error && omci.carrier && !(upstream[0]&BIT(17)));
  pon.lock=1;regs[0x4118/4]=BIT(5);fail_usgem=true;rtl_pon_xgpon_irq(&pon);fail_usgem=false;
  regs[0x4d28/4]=regs[0x4d2c/4]=BIT(11);regs[0x4d30/4]=2;rtl_pon_xgpon_irq(&pon);
  assert(!pon.xgpon_aes.error && !pon.xgpon_omcc_ready && !omci.carrier);
 }
 for(int mode=RTL_PON_XGPON;mode<=RTL_PON_XGSPON;mode++){
  u32 regs[0xc000/4]={},sds=BIT(4);struct net_device omci={};u8 packet[48]={};
  struct rtl9617c_pon pon={.lock=1,.mode=mode,.mac=(void*)regs,.serdes_init=&sds,
   .omci_device=&omci,.xgpon_enabled=true,.xgpon_key_ready=true,
   .xgpon_serial={'T','E','S','T',1,2,3,4}};
  mmio=regs;memset(upstream,0,sizeof(upstream));packet[2]=3;packet[5]=17;
  memcpy(packet+6,pon.xgpon_serial,8);
  for(unsigned int i=0;i<48;i+=4)
   regs[(0x4b80+i)/4]=(u32)packet[i]<<24|(u32)packet[i+1]<<16|(u32)packet[i+2]<<8|packet[i+3];
  regs[0x4b28/4]=BIT(31);regs[0x4d30/4]=2;
  fail_command=0xc0000003U;rtl_pon_xgpon_irq(&pon);
  assert(pon.xgpon_omcc_pending && !pon.xgpon_omcc_ready && pon.xgpon_activation_error==-ETIMEDOUT);
  fail_command=0;fail_usgem=false;regs[0x4d30/4]=3;pon.lock=0;rtl_pon_xgpon_health(&pon.xgpon_health_work);
  assert(!pon.xgpon_omcc_pending && pon.xgpon_omcc_ready && !pon.xgpon_activation_error && omci.carrier);
 }
 puts("Actual XGTC IRQ: O6/session/laser handling, enabled DSFP OMCC AES handoff, preserved business GEMs and failed table-update carrier removal passed");
}
'''
with tempfile.TemporaryDirectory(prefix='xgtc-o6-',dir=root/'artifacts') as temp:
 work=Path(temp);c=work/'test.c';binary=work/'test'
 c.write_text(model+''.join(function(n) for n in ('rtl_xgpon_read','rtl_xgpon_write','rtl_xgpon_indirect','rtl_xgpon_assign_omcc','rtl_pon_xgpon_activation_locked','rtl_xgpon_update_omcc_aes','rtl_pon_xgpon_health','rtl_pon_xgpon_irq'))+cases)
 subprocess.run(['cc','-O1','-g','-Wall','-Wextra','-Werror','-Wno-sign-compare','-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',str(drivers),str(c),'-o',str(binary)],check=True)
 subprocess.run([str(binary)],check=True)
