#!/usr/bin/env python3
"""Exercise production flow teardown and rollback with shared MAC and interface tables."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
drivers = root / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/ethernet/realtek'
native = (drivers / 'rtl9617c-fe.c').read_text()
def function(name):
    start = re.search(r'^.*\b' + name + r'\([^;]*?\)\s*\{',native,re.M).start()
    end = native.index('{',start)+1
    depth = 1
    while depth:
        depth += (native[end]=='{')-(native[end]=='}')
        end += 1
    return native[start:end]+'\n'

common = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stddef.h>
#include <string.h>
#include "rtl9617c-fe-pipeline.h"
typedef uint8_t u8;typedef uint16_t u16;typedef uint32_t u32;
typedef uint32_t __le32;typedef uint64_t u64;
#define ETH_ALEN 6
#define FE_SOURCE_MACS 15
#define ether_addr_copy(dst,src) memcpy(dst,src,ETH_ALEN)
#define BIT(n) (1U<<(n))
#define dma_wmb() ((void)0)
#define kfree(p) free(p)
struct list_head {struct list_head *next,*prev;};
static void init_list(struct list_head *h){h->next=h->prev=h;}
static void list_add_tail(struct list_head *n,struct list_head *h){n->prev=h->prev;n->next=h;h->prev->next=n;h->prev=n;}
#define list_for_each_entry_safe(p,n,h,m) for(struct list_head *cursor=(h)->next,*next_cursor=cursor->next;cursor!=(h) && ((p)=container_of(cursor,__typeof__(*(p)),m));cursor=next_cursor,next_cursor=cursor->next)
static void list_del(struct list_head *n){n->prev->next=n->next;n->next->prev=n->prev;}
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define list_for_each_entry(p,h,m) for(struct list_head *cursor=(h)->next;cursor!=(h) && ((p)=container_of(cursor,__typeof__(*(p)),m));cursor=cursor->next)
static void __clear_bit(unsigned int bit,unsigned long *words){words[bit/64]&=~(1UL<<(bit%64));}
static void set_bit(unsigned int bit,unsigned long *words){words[bit/64]|=1UL<<(bit%64);}
static bool test_bit(unsigned int bit,unsigned long *words){return (words[bit/64]>>(bit%64))&1;}
static bool ether_addr_equal(const u8 *a,const u8 *b){return !memcmp(a,b,6);}
struct rb_node {bool erased;};
struct rb_root {unsigned int erases;};
static void rb_erase(struct rb_node *n,struct rb_root *r){assert(!n->erased);n->erased=true;r->erases++;}
static bool list_empty(struct list_head *h){return h->next==h;}
struct rtl_fe;
struct net_device {};
struct rtl_fe_port {struct list_head list;struct rtl_fe *fe;struct net_device *netdev;unsigned int source,destination,llid,bindings;bool retired;};
struct rtl_fe_mac {unsigned int users,saved[5];u8 address[6];bool ready;};
struct rtl_fe_interface {unsigned int users,saved,source_mac,pppoe;bool counted,ready;};
struct rtl_fe_mtu {unsigned int users,size,saved;};
struct work_struct {int unused;};
struct delayed_work {struct work_struct work;unsigned int queued;};
#define to_delayed_work(w) container_of(w,struct delayed_work,work)
struct rtl_fe {
 struct list_head flows,ports,retries;
 struct rb_root cookies;
 void *memory;
 struct rtl_fe_mac source_macs[15];
 struct rtl_fe_interface interfaces[RTL_FE_INTERFACES];
 struct rtl_fe_mtu mtus[16];
 unsigned long hashes[RTL_FE_HASH_ENTRIES/64],counters[1];
 u64 deletes;
 unsigned int registers[0x4000/4],ages[RTL_FE_HASH_ENTRIES/32][4],cam[5];
 unsigned int deletes_FDB,restores_CAM,restores_IF,cache_invalidates;
 unsigned int fdb[4],fdb_calls,fdb_fail_at,fdb_status;
 bool fdb_present,fdb_applied;
 bool fail_CAM,fail_IF,fail_age,fail_cache;
 struct delayed_work cleanup_work;
 int lock;
};
#define system_wq 0
#define HZ 100
static bool queue_delayed_work(int queue,struct delayed_work *work,unsigned int delay){assert(queue==0 && delay==HZ);if(work->queued)return false;work->queued++;return true;}
static void mutex_lock(int *lock){assert(!*lock);*lock=1;}
static void mutex_unlock(int *lock){assert(*lock);*lock=0;}
static unsigned int fe_read(void *context,unsigned int reg){return ((struct rtl_fe *)context)->registers[reg/4];}
static void fe_write(void *context,unsigned int reg,unsigned int value){((struct rtl_fe *)context)->registers[reg/4]=value;}
static int fe_access(void *context,unsigned int reg,unsigned int value){
 struct rtl_fe *fe=context;
 if(reg==0x3928){
  if(fe->fail_age){fe->fail_age=false;return -ETIMEDOUT;}
  unsigned int row=value&(RTL_FE_HASH_ENTRIES/32-1);
  for(unsigned int i=0;i<4;i++) {
   if(value&BIT(30))fe->ages[row][i]=fe_read(fe,0x3938-i*4);
   else fe_write(fe,0x3938-i*4,fe->ages[row][i]);
  }
 } else if(reg==0x38b0){
  if(fe->fail_cache){fe->fail_cache=false;return -ETIMEDOUT;}
  fe->cache_invalidates++;
 }
 else if(reg==0x1ca0){
  unsigned int command=value&255,status=5;
  bool fault=++fe->fdb_calls==fe->fdb_fail_at;
  assert(!(fe_read(fe,reg)&BIT(31)));
  if(command==4){
   status=fe->fdb_present?5:15;
   if(fe->fdb_present)for(unsigned int i=0;i<4;i++)fe_write(fe,0x1cb0-i*4,fe->fdb[i]);
  }else if(command==0x45){
   if(!fault || fe->fdb_applied){
    for(unsigned int i=0;i<4;i++)fe->fdb[i]=fe_read(fe,0x1cb0-i*4);
    fe->fdb_present=true;
   }
  }else{
   assert(command==0x85);fe->deletes_FDB++;
   status=fe->fdb_present?5:15;
   if(!fault || fe->fdb_applied)fe->fdb_present=false;
  }
  if(fault && !fe->fdb_status){fe_write(fe,reg,value);return -ETIMEDOUT;}
  fe_write(fe,0x1c2c,(17<<4)|(fault?fe->fdb_status:status));
 }
 else if(reg==0x3200){
  if(!(value&BIT(30))){
   for(unsigned int i=0;i<5;i++)fe_write(fe,0x3214-i*4,fe->cam[i]);
   return 0;
  }
  if(fe->fail_CAM){fe->fail_CAM=false;return -ETIMEDOUT;}
  fe->restores_CAM++;
  for(unsigned int i=0;i<5;i++)fe->cam[i]=fe_read(fe,0x3214-i*4);
 } else if(reg==0x3000){
  if(fe->fail_IF){fe->fail_IF=false;return -ETIMEDOUT;}
  fe->restores_IF++;
 }
 else assert(0);
 return 0;
}
static struct rtl_dq_io fe_io(struct rtl_fe *fe){return (struct rtl_dq_io){fe,fe_read,fe_write,fe_access};}
'''
test = r'''
static void check_fdb(bool existing,unsigned int stage,unsigned int status,bool applied){
 struct rtl_fe fe={.fdb_present=existing,.fdb_fail_at=stage,.fdb_status=status,.fdb_applied=applied};
 const u8 addr[6]={2,3,4,5,6,7};
 unsigned int saved[4];
 /* 借用真实有效的动态条目；无效记录应被拒绝，不能用它检验写入后的超时回滚。 */
 rtl_fe_fdb_key(saved,addr);saved[0]&=~(BIT(19)|BIT(20)|BIT(21));
 memcpy(fe.fdb,saved,sizeof(saved));
 init_list(&fe.flows);init_list(&fe.retries);
 fe.memory=calloc(1,RTL_FE_MEMORY_BYTES);assert(fe.memory);
 struct rtl_fe_flow *flow=calloc(1,sizeof(*flow)),peer={};assert(flow);
 init_list(&flow->retry);list_add_tail(&flow->list,&fe.flows);set_bit(0,fe.hashes);
 int ret=fe_destination_get(&fe,flow,addr);
 assert(ret==(!status?-ETIMEDOUT:stage==2?-ENOSPC:-EIO));
 if(stage==1 || (stage==2 && status==10)){
  assert(!flow->destination_owned && fe.fdb_calls==stage);
 }else{
  assert(flow->destination_owned);
  if(!status){
   fe_write(&fe,0x1cb0,0xa5a5);
   assert(fe_delete(&fe,flow)==-EBUSY && fe_read(&fe,0x1cb0)==0xa5a5);
   fe_write(&fe,0x1ca0,0);
  }
  fe.fdb_fail_at=fe.fdb_calls+1;fe.fdb_status=10;fe.fdb_applied=false;
  assert(fe_delete(&fe,flow)==-EIO && flow->destination_owned && test_bit(0,fe.hashes));
  assert(fe_destination_get(&fe,&peer,addr)==-EBUSY && !peer.destination_owned);
 }
 assert(!fe_delete(&fe,flow) && !test_bit(0,fe.hashes) && list_empty(&fe.retries));
 assert(fe.fdb_present==existing && (!existing || !memcmp(fe.fdb,saved,sizeof(saved))));
 assert(!fe_destination_get(&fe,&peer,addr) && peer.destination_index==17);
 peer.installed=true;list_add_tail(&peer.list,&fe.flows);
 struct rtl_fe_flow shared={};unsigned int calls=fe.fdb_calls;
 assert(!fe_destination_get(&fe,&shared,addr) && shared.destination_index==17 && fe.fdb_calls==calls);
 list_add_tail(&shared.list,&fe.flows);
 assert(!fe_destination_put(&fe,&peer) && fe.fdb_calls==calls);
 list_del(&peer.list);
 /* 外部条目最后释放先查询当前内容再写回，自建条目仍只需一次删除。 */
 assert(!fe_destination_put(&fe,&shared) && fe.fdb_calls==calls+(existing?2:1));
 assert(fe.fdb_present==existing && (!existing || !memcmp(fe.fdb,saved,sizeof(saved))));
 free(fe.memory);
}
int main(void){
 for(unsigned int existing=0;existing<2;existing++){
  check_fdb(existing,2,0,true);
  check_fdb(existing,2,0,false);
  check_fdb(existing,3,0,true);
  check_fdb(existing,1,11,false);
  check_fdb(existing,2,4,true);
  check_fdb(existing,2,11,true);
  check_fdb(existing,2,10,false);
 }
 puts("Destination FDB: applied and unapplied timeouts, limit/full status, shared index and exact rollback passed");
 struct rtl_fe fe={};init_list(&fe.flows);init_list(&fe.ports);init_list(&fe.retries);
 struct rtl_fe_port *port=calloc(1,sizeof(*port));assert(port);port->retired=true;list_add_tail(&port->list,&fe.ports);
 fe.memory=calloc(1,RTL_FE_MEMORY_BYTES);assert(fe.memory);
 fe.source_macs[0].users=2;
 for(unsigned int i=0;i<5;i++)fe.source_macs[0].saved[i]=0x51000000+i;
 struct rtl_fe_flow *a=calloc(1,sizeof(*a)),*b=calloc(1,sizeof(*b));assert(a&&b);
 *a=(struct rtl_fe_flow){.hash_index=1280,.counter=31,.source_mac=0,.crc16=0x5141,
  .destination_created=true,.published=true,.installed=true,.counted=true,.source_owned=true,.destination_owned=true,.interface_owned=true,
  .destination={2,0x77,0x66,0x55,0x44,0x33}};
 a->input=port;
 *b=*a;init_list(&a->retry);init_list(&b->retry);b->hash_index=65344;b->counter=30;b->crc16=0xff4b;
 fe_write(&fe,0x3520,0x23451234);
 assert(!fe_mtu_get(&fe,a,1492) && !fe_mtu_get(&fe,b,1492));
 assert(a->mtu_index==b->mtu_index && fe.mtus[0].users==2);
 assert(fe_read(&fe,0x3520)==0x234505d4);
 fe.interfaces[31]=(struct rtl_fe_interface){.users=1,.counted=true};
 fe.interfaces[30]=(struct rtl_fe_interface){.users=1,.counted=true};
 list_add_tail(&a->list,&fe.flows);list_add_tail(&b->list,&fe.flows);
 set_bit(a->hash_index,fe.hashes);set_bit(b->hash_index,fe.hashes);
 set_bit(a->counter,fe.counters);set_bit(b->counter,fe.counters);
 ((u32 *)fe.memory)[1280]=0x12345678;((u32 *)fe.memory)[65344]=0x87654321;
 fe_collect_ports(&fe);assert(fe.ports.next==&port->list);
 assert(!fe_delete(&fe,a));
 fe_collect_ports(&fe);assert(fe.ports.next==&port->list);
 assert(fe.source_macs[0].users==1 && !fe.deletes_FDB && !fe.restores_CAM);
 assert(!test_bit(1280,fe.hashes) && test_bit(65344,fe.hashes));
 /* FDB migration may meet a failed age/cache withdrawal. Keep every
  * live hardware owner until the existing cleanup can finish withdrawal. */
 fe.fail_age=true;
 assert(fe_delete(&fe,b)==-ETIMEDOUT && b->published && b->deleting);
 assert(b->source_owned && b->destination_owned && b->interface_owned);
 assert(test_bit(65344,fe.hashes) && test_bit(30,fe.counters));
 fe.fail_cache=true;
 assert(fe_delete(&fe,b)==-ETIMEDOUT && b->published && b->destination_owned);
 assert(!fe.deletes_FDB && fe.source_macs[0].users==1);
 fe.fail_IF=true;
 assert(fe_delete(&fe,b)==-ETIMEDOUT);
 fe_collect_ports(&fe);assert(fe.ports.next==&port->list);
 assert(fe.deletes_FDB==1 && fe.source_macs[0].users==1);
 assert(!b->published && !b->destination_owned && b->source_owned && b->interface_owned);
 assert(test_bit(65344,fe.hashes) && test_bit(30,fe.counters));
 fe.fail_CAM=true;
 assert(fe_delete(&fe,b)==-ETIMEDOUT && !b->interface_owned && b->source_owned);
 assert(!test_bit(30,fe.counters) && fe.restores_IF==2);
 struct rtl_fe_flow new_flow={};
 assert(fe_source_get(&fe,fe.source_macs[0].address,&new_flow)==-EBUSY && !new_flow.source_owned);
 assert(!((u32 *)fe.memory)[65344]);
 port->bindings=1;
 assert(b->deleting && fe.cleanup_work.queued==1);
 assert(fe.retries.next==&b->retry && b->retry.next==&fe.retries);
 fe_cleanup_work(&fe.cleanup_work.work);
 fe_collect_ports(&fe);assert(fe.ports.next==&port->list);
 port->bindings=0;
 fe_collect_ports(&fe);assert(fe.ports.next==&fe.ports);
 assert(fe.source_macs[0].users==0 && fe.deletes_FDB==1 && fe.restores_CAM==1);
 assert(fe.cache_invalidates==2 && fe.restores_IF==2 && fe.deletes==2);
 for(unsigned int i=0;i<5;i++)assert(fe.cam[i]==0x51000000+i);
 assert(fe.flows.next==&fe.flows && !test_bit(65344,fe.hashes) && !test_bit(30,fe.counters));
 assert(list_empty(&fe.retries) && fe.cookies.erases==2);
 free(fe.memory);
 assert(!fe.mtus[0].users && fe_read(&fe,0x3520)==0x23451234);
 u8 source[6]={2,3,4,5,6,7};
 fe_write(&fe,0x3200,BIT(31));
 assert(fe_source_get(&fe,source,&new_flow)==-EBUSY && !new_flow.source_owned);
 fe_write(&fe,0x3200,0);
 fe.fail_CAM=true;
 assert(fe_source_get(&fe,source,&new_flow)==-ETIMEDOUT && new_flow.source_owned);
 struct rtl_fe_flow other={};
 assert(fe_source_get(&fe,source,&other)==-EBUSY && !other.source_owned);
 assert(!fe_source_put(&fe,new_flow.source_mac));
 for(unsigned int i=0;i<5;i++)assert(fe.cam[i]==0x51000000+i);
 assert(!fe_source_get(&fe,source,&other) && other.source_owned);
 assert(!fe_source_put(&fe,other.source_mac));
 puts("Native FE teardown:shared FDB/source MAC,last-owner restore,failed CAM retry and DMA/hash/counter ownership passed");
}
'''
parts = [common,re.search(r'struct rtl_fe_flow \{.*?\n\};',native,re.S)[0]]
parts += [function(n) for n in ('fe_collect_ports','fe_source_get','fe_source_put','fe_interface_put','fe_mtu_get','fe_mtu_put','fe_destination_get','fe_destination_put','fe_delete','fe_cleanup_work')]
parts.append(test)
with tempfile.TemporaryDirectory(dir=root/'artifacts',prefix='fe-release-') as work:
    source=Path(work)/'release.c';binary=Path(work)/'release'
    source.write_text('\n'.join(parts))
    subprocess.run(['cc','-g','-fsanitize=address,undefined','-fno-omit-frame-pointer',
        '-I'+str(drivers),str(source),'-o',str(binary)],check=True)
    subprocess.run([str(binary)],check=True)
(root/'logs/fe-flow-release.json').write_text(json.dumps({
    'production_source_sha256':hashlib.sha256(native.encode()).hexdigest(),
    'shared_MAC_last_owner_release':True,'retired_port_retained_until_failed_flow_cleanup_retries_finish':True,'CAM_restore_failure_retried_without_double_release':True,
    'hash_and_counter_slots_retained_until_release_completed':True,
    'sanitizers':['ASan','UBSan'],'hardware_fault_injection':False,
},indent=2)+'\n')
