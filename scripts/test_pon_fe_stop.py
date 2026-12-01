#!/usr/bin/env python3
"""A failed NI teardown must retain ownership until a PON mode switch can finish."""
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
drivers = root / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/ethernet/realtek'
source = (drivers / 'rtl9617c-pon-pdc.c').read_text()
start = source.index('int rtl_pon_fe_configure_locked(')
end = source.index('{', start) + 1
depth = 1
while depth:
    depth += (source[end] == '{') - (source[end] == '}')
    end += 1
function = source[start:end]
store = (drivers / 'rtl9617c-pon.c').read_text().split('static ssize_t fe_store(', 1)[1].split('\nstatic DEVICE_ATTR_RW(fe);', 1)[0]
model = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include "rtl9617c-pon-mode.h"
typedef uint32_t u32;
#define BIT(n) (1U<<(n))
struct rtl9617c_pon {int mode,lock,control_lock;bool fe_enabled,pdc_configured,puc_configured,traffic_enabled,pdc_to_fe;void *ni_dev,*mac;unsigned char pdc_source[64];};
static int rtl_pdc_epon_refresh(struct rtl9617c_pon *p,bool force){assert(p->lock && force);return -EIO;}
static void rtl_pon_oam_carrier(struct rtl9617c_pon *p){assert(p->lock);}
static int failure,disables,enables;
static void mutex_lock(int *lock){assert(!*lock);*lock=1;}
static void mutex_unlock(int *lock){assert(*lock);*lock=0;}
#define lockdep_assert_held(lock) assert(*(lock))
static int rtl9617c_ni_fe_enable(void *dev){(void)dev;enables++;return failure;}
static int rtl9617c_ni_fe_disable(void *dev){(void)dev;disables++;return failure;}
static int rtl_pdc_access(struct rtl9617c_pon *p,unsigned int entry,bool write){(void)p;(void)entry;(void)write;return -EIO;}
static void writel(u32 v,void *p){(void)v;(void)p;}
static u32 readl(void *p){(void)p;return 0;}
struct device {struct rtl9617c_pon *data;};struct device_attribute {int unused;};
#define dev_get_drvdata(d) ((d)->data)
static bool sysfs_streq(const char *s,const char *expected){size_t n=strcspn(s,"\n");return strlen(expected)==n&&!strncmp(s,expected,n);}
static int kstrtobool(const char *s,bool *value){*value=sysfs_streq(s,"1");return *value||sysfs_streq(s,"0")?0:-EINVAL;}
'''
test = r'''
int main(void){
 struct rtl9617c_pon idle={};struct device dev={&idle};
 assert(fe_store(&dev,NULL,"lan-1\n",6)==6 && enables==1 && !idle.fe_enabled);
 assert(fe_store(&dev,NULL,"lan-0\n",6)==6 && disables==1 && !idle.fe_enabled);
 failure=-EIO;assert(fe_store(&dev,NULL,"lan-1\n",6)==-EIO);failure=0;
 for(int mode=RTL_PON_EPON_1G;mode<RTL_PON_MODE_COUNT;mode++){
  struct rtl9617c_pon pon={.mode=mode,.control_lock=1,.fe_enabled=true};
  pon.fe_enabled=false;failure=0;enables=0;
  assert(!rtl_pon_fe_configure_locked(&pon,true) && enables==1 && !pon.fe_enabled && !pon.pdc_configured);
  pon.fe_enabled=true;
  failure=-ETIMEDOUT;disables=0;
  assert(rtl_pon_fe_configure_locked(&pon,false)==-ETIMEDOUT);
  assert(pon.fe_enabled && disables==1 && !pon.lock);
  failure=0;
  assert(rtl_pon_fe_configure_locked(&pon,false)==0);
  assert(!pon.fe_enabled && disables==2 && !pon.lock);
  unsigned char mac[0xc000]={};pon.mac=mac;
  memset(pon.pdc_source,32,sizeof(pon.pdc_source));
  pon.pdc_configured=pon.puc_configured=pon.traffic_enabled=true;
  assert(rtl_pon_fe_configure_locked(&pon,true)==-EIO);
  assert(pon.fe_enabled && !pon.lock);
  pon.pdc_configured=false;
  assert(rtl_pon_fe_configure_locked(&pon,false)==0 && !pon.fe_enabled && disables==3);
 }
 puts("Actual PON FE ownership: all six modes retain NI after PDC setup failure or NI cleanup failure and release it only on successful cleanup");
}
'''
constants = '\n'.join(re.findall(r'^#define .*$', source, re.M))
with tempfile.TemporaryDirectory(prefix='pon-fe-stop-', dir=root / 'artifacts') as directory:
    directory = Path(directory)
    cfile = directory / 'test.c'
    binary = directory / 'test'
    cfile.write_text(model + constants + '\n' + function + '\nstatic ssize_t fe_store(' + store + test)
    subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-Wno-sign-compare', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    '-I', str(drivers), str(cfile), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
