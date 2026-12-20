#!/usr/bin/env python3
"""Execute native queue recovery with saved tables and a failed restore retry."""
from pathlib import Path
import re,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
drivers=root/'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/ethernet/realtek'
def function(source,name):
 start=re.search(r'^(?:static )?(?:int|void|unsigned int|u32) '+name+r'\(',source,re.M).start()
 end=source.index('{',start)+1;depth=1
 while depth:depth+=(source[end]=='{')-(source[end]=='}');end+=1
 return source[start:end]+'\n'
model=r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include "rtl9617c-pon-mode.h"
#include "rtl9617c-xgtc-recovery.h"
#include "rtl9617c-xgpon-hw.h"
#include "rtl9617c-xgpon-reset.h"
typedef uint32_t u32;
#define BIT(n) (1U<<(n))
#define GENMASK(h,l) ((~0U>>(31-(h)))&(~0U<<(l)))
#define HZ 100
#define jiffies now
#define system_wq 0
#define GFP_KERNEL 0
static bool fail_alloc;
#define kvmalloc(size, flags) (fail_alloc ? NULL : malloc(size))
#define kvfree(ptr) free(ptr)
#define time_after_eq(a,b) ((long)((a)-(b))>=0)
#define msecs_to_jiffies(n) ((n)/10)
#define mod_delayed_work(q,w,t) ((void)(q),assert((t)==10),(w)->pending++)
#define lockdep_assert_held(p) assert(*(p))
#define readl_poll_timeout(p,v,c,d,t) ({v=readl(p);(c)?0:-ETIMEDOUT;})
#define to_delayed_work(w) (w)
#define container_of(p,t,m) ((t*)((char*)(p)-offsetof(t,m)))
struct work_struct {unsigned int pending;};
struct device {void *data;};
struct rtl_xram {int tx_lock;void *ni;};
struct rtl9617c_pon {int lock,control_lock;enum rtl_pon_mode mode;bool xgpon_recover,fe_enabled;unsigned char xgpon_recovery_phase;int xgpon_activation_error,serdes_error;unsigned char *mac;void *serdes_init,*control;struct device *ni_dev;struct rtl_xgtc_puc_saved xgpon_puc_saved;struct work_struct xgpon_recovery_work;bool xgpon_enabled,xgpon_omcc_ready,xgpon_omcc_pending,omci_master_key_valid,xgpon_key_ready,mac_prepared,puc_configured,pdc_configured;unsigned long long itu_line_epoch;unsigned int xgpon_key_valid,xgpon_key_state,xgpon_last_state,xgpon_omcc_id;int omci_key_lock,mpcp_irq;void *tx_disable,*top_irq,*omci_device;bool xgpon_restore_pending,xgpon_watchdog_armed,xgpon_rogue_pending;unsigned int xgpon_health_state;unsigned long xgpon_health_at;struct work_struct xgpon_health_work;
 struct rtl_xgpon_mac_saved *xgpon_restart_saved;
 struct rtl_xgpon_omcc_aes xgpon_aes;
 bool xgpon_restart_control_valid;u32 xgpon_restart_mac,xgpon_restart_burst;
 bool xgpon_restart_pending,xgpon_pending_valid;
 u32 xgpon_reset_reason,xgpon_health_grants,xgpon_health_matches,xgpon_health_no_grants;
 u32 xgpon_restore_tcont[32],xgpon_mac_resets,xgpon_health_fec,xgpon_health_sn;
 unsigned long xgpon_restore_at;
 void *dev,*gpon_control,*optical_status;
 unsigned char xgpon_serial[8],xgpon_registration[36];
};
#define netdev_priv(p) (p)
#define dev_get_drvdata(d) ((d)->data)
#define spin_lock_irqsave(p,f) do{assert(!*(p));*(p)=1;(f)=0;}while(0)
#define spin_unlock_irqrestore(p,f) do{assert(*(p));*(p)=0;(void)(f);}while(0)
static u32 regs[0xc000/4],ni[0x10000/4],control,sds;
static u32 tables[5][256][5];
static const unsigned int access_reg[5]={0x8000,0x8060,0x81c4,0x81ec,0x80e8};
static const unsigned int data_reg[5]={0x8014,0x8074,0x81cc,0x81f4,0x80ec};
static const unsigned int count[5]={5,5,2,2,1};
static unsigned int flushes,initializations,accesses,fail_access;
static unsigned long now;
static int serdes_result,pdc_result;
static bool fail_tcont;
static int invalidate_error;
#define spin_lock_bh(p) ((void)(p))
#define spin_unlock_bh(p) ((void)(p))
static void cancel_delayed_work(struct work_struct *w){w->pending=0;}
static void synchronize_irq(int irq){(void)irq;}
static void rtl_pon_dying_gasp_stop(struct rtl9617c_pon *p){(void)p;}
static int rtl_pon_itu_paths_invalidate(struct rtl9617c_pon *p,enum rtl_pon_mode mode){assert(p->lock && p->mode==mode);return invalidate_error;}
static void netif_carrier_off(void *dev){(void)dev;}
static void netif_carrier_on(void *dev){(void)dev;}
static void rtl_pon_dying_gasp_prepare(struct rtl9617c_pon *p){(void)p;}
static void rtl_pon_itu_carrier(struct rtl9617c_pon *p){(void)p;}
static void dev_err(void *dev,const char *fmt,...){(void)dev;(void)fmt;}
static bool netif_running(void *dev){(void)dev;return true;}
static void gpiod_set_value_cansleep(void *gpio,int value){*(int*)gpio=value;}
static void mutex_lock(int *p){assert(!*p);*p=1;}
static void mutex_unlock(int *p){assert(*p);*p=0;}
static void udelay(unsigned int n){assert(n==500);}
static void msleep(unsigned int n){assert(n==1 || n==5);}
/* The separate activation replay executes the actual CDR/gearbox sequence. */
static int rtl_pon_serdes_restart_locked(struct rtl9617c_pon *p){assert(p->control_lock && p->lock);return serdes_result;}
static u32 get_random_u32(void){return 0;}
static u32 readl(const void *p){
 assert((uintptr_t)p-(uintptr_t)regs>=sizeof(regs) || (control&0x300)==0x300);
 return *(const u32*)p;
}
static void writel(u32 value,void *p){
 uintptr_t at=(uintptr_t)p-(uintptr_t)regs;
 assert(at>=sizeof(regs) || (control&0x300)==0x300);
 *(u32*)p=value;
 if(at==0x4004 && (value&BIT(31))){flushes++;*(u32*)p=value&~BIT(31);}
 for(unsigned int t=0;t<5;t++)if(at==access_reg[t] && (value&BIT(31))){
  assert(!(ni[0x610c/4]&65535) && !(regs[0x4004/4]&3));
  if(++accesses==fail_access)return;
  unsigned int i=value&255;
  for(unsigned int w=0;w<count[t];w++){
   if(value&BIT(30))tables[t][i][w]=regs[(data_reg[t]-w*4)/4];
   else regs[(data_reg[t]-w*4)/4]=tables[t][i][w];
  }
  *(u32*)p=value&~BIT(31);
 }
 if(at==0x4618 || at==0x9020 || (at==0x4838 && !fail_tcont)) *(u32*)p=value&~BIT(31);
}
static void rtl_pon_update(void *p,u32 mask,u32 value){writel((readl(p)&~mask)|value,p);}
static void schedule_delayed_work(struct work_struct *w,unsigned int delay){assert(delay==HZ || delay==10);w->pending=delay;}
static int rtl_pon_pdc_configure_locked(struct rtl9617c_pon *p) {
 assert(p->control_lock && !p->lock && !(ni[0x610c/4]&65535));return pdc_result;
}
static int rtl_pon_puc_configure_locked(struct rtl9617c_pon *p){
 assert(p->control_lock && !p->lock && !(ni[0x610c/4]&65535));
 initializations++;
 for(unsigned int i=0;i<5;i++)regs[rtl_xgtc_control_regs[i]/4]=0x44000000;
 for(unsigned int i=0;i<5;i++)for(unsigned int j=0;j<256;j++)for(unsigned int k=0;k<5;k++)tables[i][j][k]=0x8000e000;
 return 0;
}
'''
cases=r'''
int main(void){
 setvbuf(stdout,NULL,_IOLBF,0);
 for(unsigned int mode=RTL_PON_XGPON;mode<=RTL_PON_XGSPON;mode++){
  memset(regs,0,sizeof(regs));memset(tables,0,sizeof(tables));memset(ni,0,sizeof(ni));
  control=BIT(8)|0x30e;sds=BIT(4)|3;ni[0x610c/4]=0xa5c36db5;
  struct rtl_xram engine={.ni=ni};struct device dev={&engine};
  struct rtl9617c_pon pon={.mode=mode,.mac=(void*)regs,.control=&control,.serdes_init=&sds,.ni_dev=&dev,.xgpon_recover=true,.fe_enabled=true};
  int gpio=0;u32 top[2]={0,1};pon.tx_disable=&gpio;pon.top_irq=top;
  pon.mac_prepared=pon.puc_configured=pon.pdc_configured=true;
  mutex_lock(&pon.control_lock);
  assert(rtl_pon_xgpon_activation_locked(&pon,true)==-EBUSY);
  mutex_unlock(&pon.control_lock);
  assert(!pon.xgpon_enabled && !pon.xgpon_omcc_ready && !regs[0x4004/4]);
  regs[0x4004/4]=mode==RTL_PON_XGPON?0x41:0x82;regs[0x4600/4]=BIT(2)|0x7800;
  regs[0x4d0c/4]=0x12345;regs[0x4d10/4]=0x6789a;regs[0x4d30/4]=1;
  for(unsigned int i=0;i<5;i++)regs[rtl_xgtc_control_regs[i]/4]=0xa59c1234+i;
  for(unsigned int i=0;i<16;i++)regs[(0x8090+i*4)/4]=0x12345678+i;
  for(unsigned int i=0;i<3;i++)regs[(0x80d0+i*4)/4]=0xabc+13*i;
  for(unsigned int i=0;i<8;i++)regs[(0x81bc-i*4)/4]=0xfeed0000+i;
  for(unsigned int i=0;i<32;i++){
   tables[0][i][0]=0xc1a0b048;tables[0][i][1]=0x1c0a0300;
   tables[0][i][2]=0x05031083;tables[0][i][3]=9;tables[0][i][4]=0;
  }
  for(unsigned int i=0;i<256;i++){
   tables[2][i][0]=0x12340000+i;tables[2][i][1]=0x02340000+i;
   tables[3][i][0]=0x77770000+i;tables[3][i][1]=0x0fff0000+i;
   tables[4][i][0]=0xabcdef00|i;
  }
  flushes=initializations=accesses=0;
  /* Fail the first indirect command of restore, after the original snapshot
   * and PUC initialization. The subsequent attempt must use that snapshot. */
  fail_access=32+256*2+192+1;
  rtl_pon_xgpon_recovery(&pon.xgpon_recovery_work);
  assert(pon.xgpon_recover && pon.xgpon_activation_error==-ETIMEDOUT && pon.xgpon_recovery_phase==3);
  assert(initializations==1 && flushes==32 && (ni[0x610c/4]&65535)==0 && !(regs[0x4004/4]&3));
  assert(pon.fe_enabled);
  struct rtl_xgtc_puc_saved snapshot=pon.xgpon_puc_saved;
  unsigned int pending=pon.xgpon_recovery_work.pending;
  mutex_lock(&pon.control_lock);assert(rtl_pon_xgpon_activation_locked(&pon,true)==-EBUSY);mutex_unlock(&pon.control_lock);
  assert(pon.xgpon_activation_error==-ETIMEDOUT && pon.xgpon_recovery_work.pending==pending &&
         !(regs[0x4004/4]&3) && !(ni[0x610c/4]&65535));
  pon.fe_enabled=false;fail_access=0;regs[0x8000/4]&=~BIT(31);
  rtl_pon_xgpon_recovery(&pon.xgpon_recovery_work);
  assert(!pon.xgpon_recover && !pon.xgpon_activation_error && !pon.xgpon_recovery_phase);
  assert(!pon.fe_enabled && initializations==1 && flushes==32);
  assert(!memcmp(&snapshot,&pon.xgpon_puc_saved,sizeof(snapshot)));
  assert(ni[0x610c/4]==0xa5c36db5 && sds==(BIT(4)|3));
  assert(regs[0x4004/4]==snapshot.mac && regs[0x4d0c/4]==snapshot.to1 && regs[0x4d10/4]==snapshot.to2);
  for(unsigned int i=0;i<5;i++)assert((regs[rtl_xgtc_control_regs[i]/4]&rtl_xgtc_control_masks[i])==(snapshot.control[i]&rtl_xgtc_control_masks[i]));
  for(unsigned int i=0;i<32;i++)for(unsigned int j=0;j<5;j++){
   unsigned int masks[5]={~0U,~0U,0xffff10ff,~0U,65535};
   assert((tables[0][i][j]&masks[j])==(snapshot.pvt[i][j]&masks[j]));
  }
  for(unsigned int i=0;i<256;i++){
   assert(tables[2][i][0]==snapshot.cir[i][0] && (tables[2][i][1]&0x7fffffff)==snapshot.cir[i][1]);
   assert(tables[3][i][0]==snapshot.pir[i][0] && (tables[3][i][1]&0x7fffffff)==snapshot.pir[i][1]);
   assert((tables[4][i][0]&255)==(i<192?(snapshot.backpressure[i]&255):0));
   assert((tables[4][i][0]&~255U)==0x8000e000);
  }
  for(unsigned int i=0;i<8;i++)assert(regs[(0x81bc-i*4)/4]==snapshot.valid[i]);
  mutex_lock(&pon.control_lock);assert(!rtl_pon_xgpon_activation_locked(&pon,true));mutex_unlock(&pon.control_lock);
  assert(pon.xgpon_enabled && !pon.xgpon_omcc_ready && (regs[0x4004/4]&3)==(mode==RTL_PON_XGPON?1U:2U));
  const struct rtl_dq_io io={&pon,rtl_xgpon_read,rtl_xgpon_write,rtl_xgpon_indirect};
  for(unsigned int state=0;state<7;state++)for(unsigned int sub=0;sub<2;sub++){
   u32 value=0xa5030000|state|sub<<4;regs[0x4d30/4]=value;
   rtl_xgtc_restart_sync(&io);
   assert(regs[0x4d30/4]==((state==0||state==6)&&sub?(value&~(3U<<16))|BIT(16):value));
  }
  regs[0x4d30/4]=3;pon.xgpon_recover=true;
  unsigned int prior_accesses=accesses;
  rtl_pon_xgpon_recovery(&pon.xgpon_recovery_work);
  assert(!pon.xgpon_recover && accesses==prior_accesses && ni[0x610c/4]==0xa5c36db5);
  regs[0x4d30/4]=1;pon.xgpon_recover=true;fail_access=accesses+1;
  rtl_pon_xgpon_recovery(&pon.xgpon_recovery_work);
  assert(pon.xgpon_recovery_phase==1 && pon.xgpon_activation_error==-ETIMEDOUT);
  assert(pon.xgpon_puc_saved.mac==snapshot.mac && !(ni[0x610c/4]&65535));
  mutex_lock(&pon.control_lock);rtl_pon_xgpon_stop_locked(&pon);mutex_unlock(&pon.control_lock);
  assert(!pon.xgpon_recovery_phase && !pon.xgpon_recover && gpio==1 && ni[0x610c/4]==0xa5c36db5);
  assert(!pon.lock && !pon.control_lock && !engine.tx_lock);
 }
 memset(regs,0,sizeof(regs));
 struct rtl_xram engine={.ni=ni};struct device dev={&engine};
 u32 top[2]={0,1},gpon=0x305,optical=0;
 int gpio=0;
 struct rtl9617c_pon pon={.mode=RTL_PON_XGSPON,.mac=(void*)regs,.ni_dev=&dev,
  .control=&control,.gpon_control=&gpon,.top_irq=top,.optical_status=&optical,
  .serdes_init=&sds,.tx_disable=&gpio,.mac_prepared=true,.xgpon_enabled=true};
 ni[0x610c/4]=0xa5c36db5;
 regs[0x4004/4]=2;regs[0x4d0c/4]=0x1234;sds=BIT(4)|3;
 regs[0x4afc/4]=BIT(31);pon.xgpon_watchdog_armed=true;
 pdc_result=-ETIMEDOUT;
 rtl_pon_xgpon_health(&pon.xgpon_health_work);
 assert(!pon.xgpon_enabled && pon.xgpon_restart_pending && pon.mac_prepared && gpio==1);
 assert(pon.xgpon_restart_saved->complete && pon.xgpon_health_work.pending==HZ);
 assert(!(ni[0x610c/4]&65535) && pon.xgpon_restart_saved->puc.to1==0x1234);
 pdc_result=0;regs[0x4afc/4]=0;
 rtl_pon_xgpon_health(&pon.xgpon_health_work);
 assert(pon.xgpon_enabled && !pon.xgpon_restart_pending && !pon.xgpon_restart_saved && gpio==1);
 assert(pon.xgpon_mac_resets==1 && ni[0x610c/4]==0xa5c36db5 && regs[0x4d0c/4]==0x1234);
 regs[0x4d30/4]=3;pon.xgpon_restore_tcont[1]=BIT(24)|42;fail_tcont=true;
 rtl_pon_xgpon_health(&pon.xgpon_health_work);
 assert(pon.xgpon_enabled && pon.xgpon_restore_pending && pon.xgpon_health_work.pending==HZ);
 fail_tcont=false;regs[0x4838/4]=0;
 rtl_pon_xgpon_health(&pon.xgpon_health_work);
 assert(pon.xgpon_restore_at && (regs[0x483c/4]&0x3fff)==42);
 pon.xgpon_rogue_pending=true;gpio=1;serdes_result=-ETIMEDOUT;
 rtl_pon_xgpon_health(&pon.xgpon_health_work);
 assert(!pon.xgpon_enabled && pon.xgpon_rogue_pending && pon.xgpon_health_work.pending==HZ && gpio==1);
 serdes_result=0;
 rtl_pon_xgpon_health(&pon.xgpon_health_work);
 assert(pon.xgpon_enabled && !pon.xgpon_rogue_pending && (regs[0x4d30/4]&7)==5 && gpio==1);
 pon.xgpon_restart_pending=true;pon.xgpon_reset_reason=1;serdes_result=-ETIMEDOUT;
 rtl_pon_xgpon_health(&pon.xgpon_health_work);
 assert(!pon.mac_prepared && !(control&0x300) && pon.xgpon_health_work.pending==HZ);
 rtl_pon_xgpon_health(&pon.xgpon_health_work);
 assert(!pon.mac_prepared && !(control&0x300) && pon.xgpon_restart_pending);
 mutex_lock(&pon.control_lock);rtl_pon_xgpon_stop_locked(&pon);mutex_unlock(&pon.control_lock);
 assert(!pon.xgpon_health_work.pending && !pon.xgpon_enabled && !pon.xgpon_restart_saved && gpio==1);
 /* Before the table snapshot exists, neither failure may erase the
  * original MAC/burst state, including across a different second failure. */
 for(unsigned mode=RTL_PON_XGPON;mode<=RTL_PON_XGSPON;mode++)
  for(unsigned failure=0;failure<2;failure++)
   for(unsigned stop=0;stop<2;stop++) {
    memset(regs,0,sizeof(regs));memset(tables,0,sizeof(tables));
    control=0x300;gpon=0x305;sds=BIT(4)|3;ni[0x610c/4]=0xa5c36db5;
    serdes_result=pdc_result=0;accesses=fail_access=0;gpio=0;
    pon=(struct rtl9617c_pon){.mode=mode,.mac=(void*)regs,.ni_dev=&dev,
     .control=&control,.gpon_control=&gpon,.top_irq=top,.optical_status=&optical,
     .serdes_init=&sds,.tx_disable=&gpio,.mac_prepared=true,.xgpon_enabled=true,
     .xgpon_watchdog_armed=true};
    u32 original=mode==RTL_PON_XGPON?0x41:0x82;
    regs[0x4004/4]=original;regs[0x4afc/4]=BIT(31);
    for(unsigned attempt=0;attempt<2;attempt++) {
     fail_alloc=(failure^attempt)==0;invalidate_error=fail_alloc?0:-EIO;
     rtl_pon_xgpon_health(&pon.xgpon_health_work);
     assert(!pon.xgpon_enabled&&pon.xgpon_restart_pending&&!pon.xgpon_restart_saved);
     assert(pon.xgpon_restart_control_valid&&pon.xgpon_restart_mac==original);
     assert(pon.xgpon_restart_burst==BIT(4)&&!(regs[0x4004/4]&3)&&!(sds&BIT(4))&&gpio==1);
    }
    fail_alloc=false;invalidate_error=0;regs[0x4afc/4]=0;
    if(stop) {
     mutex_lock(&pon.control_lock);rtl_pon_xgpon_stop_locked(&pon);mutex_unlock(&pon.control_lock);
     assert(!pon.xgpon_restart_control_valid&&!pon.xgpon_restart_pending);
    } else {
     rtl_pon_xgpon_health(&pon.xgpon_health_work);
     assert(pon.xgpon_enabled&&!pon.xgpon_restart_pending&&!pon.xgpon_restart_saved);
     assert(!pon.xgpon_restart_control_valid&&regs[0x4004/4]==original&&(sds&BIT(4)));
    }
   }
 puts("XGTC early failures: invalidation/allocation, mixed retries, XG/XGS and stop passed");
 puts("XGTC recovery: O6, T-CONT flush, MAC snapshot retry, SerDes retry, O7 laser gate and stop passed");
}
'''
src=(drivers/'rtl9617c-pon-xgpon.c').read_text()
text=model+function((drivers/'rtl9617c-xram.c').read_text(),'rtl9617c_ni_pon_gate')+''.join(function(src,n) for n in ('rtl_xgpon_read','rtl_xgpon_write','rtl_xgpon_indirect','rtl_xgpon_assign_omcc','rtl_pon_xgpon_stop_locked','rtl_pon_xgpon_activation_locked','rtl_pon_xgpon_recovery','rtl_xgpon_mac_snapshot_locked','rtl_xgpon_mac_restart_locked','rtl_xgpon_health_check','rtl_xgpon_update_omcc_aes','rtl_pon_xgpon_health'))+cases
with tempfile.TemporaryDirectory(prefix='xgtc-queue-recovery-',dir=root/'artifacts') as temp:
 work=Path(temp);c=work/'test.c';binary=work/'test';c.write_text(text)
 subprocess.run(['cc','-O1','-g','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',str(drivers),str(c),'-o',str(binary)],check=True)
 subprocess.run([str(binary)],check=True)
