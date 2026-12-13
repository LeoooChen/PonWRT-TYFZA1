#!/usr/bin/env python3
"""Check production MIB-to-conntrack byte accounting and idle timestamps."""
from pathlib import Path
import re
import subprocess
import tempfile

root=Path(__file__).resolve().parents[1]
source=(root/'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/ethernet/realtek/rtl9617c-fe.c').read_text()
start=re.search(r'^static int fe_stats\(',source,re.M).start()
end=source.index('{',start)+1;depth=1
while depth:
    depth+=(source[end]=='{')-(source[end]=='}');end+=1
common=r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
typedef uint64_t u64;typedef uint32_t u32;
#define ETH_HLEN 14
#define FLOW_ACTION_HW_STATS_DELAYED 1
static unsigned long jiffies=100;
struct rtl_fe {u64 bytes;u32 packets,non_uc;unsigned int age;};
struct rtl_fe_flow {bool published,counted;unsigned int counter,hash_index,ethernet_bytes;u64 bytes;u32 packets;unsigned long lastused;};
struct flow_cls_offload {struct {u64 bytes,packets;unsigned long lastused;} stats;};
struct rtl_dq_io {struct rtl_fe *fe;};
static struct rtl_dq_io fe_io(struct rtl_fe *fe){return (struct rtl_dq_io){fe};}
static int rtl_fe_main_age_read(struct rtl_dq_io *io,unsigned int index,unsigned int *age){(void)index;*age=io->fe->age;return 0;}
static int rtl_fe_main_age(struct rtl_dq_io *io,unsigned int index,unsigned int age){(void)index;io->fe->age=age;return 0;}
static int rtl_fe_tx_counter_read(struct rtl_dq_io *io,unsigned int counter,unsigned int *words){
 assert(counter==31);words[0]=io->fe->bytes;words[1]=io->fe->bytes>>32;words[2]=io->fe->packets;words[3]=io->fe->non_uc;return 0;
}
#define flow_stats_update(s,b,p,d,u,h) do{assert((d)==0 && (h)==1);(s)->bytes+=(b);(s)->packets+=(p);(s)->lastused=(u);}while(0)
'''
test=r'''
int main(void){
 struct rtl_fe fe={.bytes=5355,.packets=22,.age=1};
 struct rtl_fe_flow flow={.published=true,.counted=true,.counter=31,.ethernet_bytes=14,.bytes=5000,.packets=17,.lastused=80};
 struct flow_cls_offload cls={};
 assert(!fe_stats(&fe,&flow,&cls));
 assert(cls.stats.packets==5 && cls.stats.bytes==285 && cls.stats.lastused==100);
 jiffies=120;assert(!fe_stats(&fe,&flow,&cls));
 assert(cls.stats.packets==5 && cls.stats.bytes==285 && cls.stats.lastused==100);
 flow.packets=UINT32_MAX-2;fe.packets=2;flow.bytes=6000;fe.bytes=6355;
 assert(!fe_stats(&fe,&flow,&cls));
 assert(cls.stats.packets==10 && cls.stats.bytes==570 && cls.stats.lastused==120);
 flow.counted=false;fe.age=6;jiffies=150;
 assert(!fe_stats(&fe,&flow,&cls));
 assert(fe.age==1 && cls.stats.lastused==150 && cls.stats.packets==10 && cls.stats.bytes==570);
 jiffies=180;assert(!fe_stats(&fe,&flow,&cls));
 assert(cls.stats.lastused==150); /* An idle shared interface must not renew this flow. */
 flow.counted=true;flow.ethernet_bytes=22;flow.packets=0;flow.bytes=0;fe.packets=5;fe.bytes=395;
 cls.stats.bytes=cls.stats.packets=0;
 assert(!fe_stats(&fe,&flow,&cls));
 assert(cls.stats.bytes==285 && cls.stats.packets==5); /* Output QinQ header excluded. */
 flow.ethernet_bytes=26;flow.packets=0;flow.bytes=0;fe.bytes=415;
 cls.stats.bytes=cls.stats.packets=0;
 assert(!fe_stats(&fe,&flow,&cls));
 assert(cls.stats.bytes==285 && cls.stats.packets==5); /* PPPoE plus one VLAN excluded. */
 /* MC1 GEM mapping uses the non-UC counter while the wire byte total stays shared. */
 flow.ethernet_bytes=26;flow.packets=0;flow.bytes=0;fe.packets=0;fe.non_uc=5;fe.bytes=415;
 cls.stats.bytes=cls.stats.packets=0;
 assert(!fe_stats(&fe,&flow,&cls));
 assert(cls.stats.bytes==285 && cls.stats.packets==5);
 /* Mixed classes and wrap in their combined 32-bit total preserve byte adjustment. */
 flow.packets=UINT32_MAX-2;flow.bytes=6000;fe.packets=UINT32_MAX;fe.non_uc=3;fe.bytes=6415;
 assert(!fe_stats(&fe,&flow,&cls));
 assert(cls.stats.bytes==570 && cls.stats.packets==10);
 jiffies=200;fe.bytes=0;fe.packets=0;fe.non_uc=0;
 assert(fe_stats(&fe,&flow,&cls)==-EIO);
 assert(!flow.bytes && !flow.packets && flow.lastused==180);
 assert(cls.stats.bytes==570 && cls.stats.packets==10 && cls.stats.lastused==180);
 fe.bytes=10;fe.packets=1;
 assert(fe_stats(&fe,&flow,&cls)==-EIO && flow.lastused==180);
 assert(cls.stats.bytes==570 && cls.stats.packets==10);
 fe.bytes=93;fe.packets=2;jiffies=210;
 assert(!fe_stats(&fe,&flow,&cls) && cls.stats.lastused==210);
 assert(cls.stats.bytes==627 && cls.stats.packets==11);
 flow.bytes=UINT64_MAX-40;fe.bytes=42;fe.packets=3;
 assert(!fe_stats(&fe,&flow,&cls));
 assert(cls.stats.bytes==684 && cls.stats.packets==12);
 flow.published=false;assert(fe_stats(&fe,&flow,&cls)==-ENOENT);
 puts("Native FE stats: header adjustment, idle timestamps, counter reset, inconsistent samples and 32/64-bit wrap passed");
}
'''
with tempfile.TemporaryDirectory(dir=root/'artifacts',prefix='fe-stats-') as work:
    path=Path(work)/'stats.c';binary=Path(work)/'stats'
    path.write_text(common+source[start:end]+test)
    subprocess.run(['cc','-fsanitize=address,undefined','-g',str(path),'-o',str(binary)],check=True)
    subprocess.run([str(binary)],check=True)
