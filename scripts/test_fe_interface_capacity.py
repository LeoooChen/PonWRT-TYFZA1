#!/usr/bin/env python3
"""Check live PPPoE and source MAC selections against the five-bit EIF address."""
from pathlib import Path
import hashlib
import json
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
drivers = root / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/ethernet/realtek'
native = (drivers / 'rtl9617c-fe.c').read_text()
def function(name):
    start = re.search(r'^static int ' + name + r'\(', native, re.M).start()
    end = native.index('{', start) + 1
    depth = 1
    while depth:
        depth += (native[end] == '{') - (native[end] == '}')
        end += 1
    return native[start:end]

common = '#include "rtl9617c-fe-pipeline.h"\n'
common += '\n'.join(re.findall(r'^#define FE_(?:INTERFACES|COUNTERS) .*$', native, re.M))
common += r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#define BIT(n) (1U<<(n))
/* aal-77c/include/aal_l3_if.h: fe_l3e_if_tbl_entry_t, SDK field order. */
union sdk_eif {
 unsigned int word;
 struct {unsigned int pppoe_set:1,pppoe_vld:1,pppoe_session_id:16,
  mac_sa_vld:1,mac_sa_an_sel:4,pppoe_len_control:1,reserved:8;} fields;
};
_Static_assert(sizeof(union sdk_eif)==4,"SDK EIF row width");
struct rtl_fe_interface {unsigned int users,saved,source_mac,pppoe;bool counted,ready;};
struct rtl_fe_flow {unsigned int source_mac,counter,pppoe;bool counted,interface_owned;};
struct rtl_fe {unsigned long counters[1];struct rtl_fe_interface interfaces[FE_INTERFACES];
 unsigned int table[32],data;bool fail_read,fail_write,applied,busy;};
static unsigned int find_first_zero_bit(unsigned long *bits,unsigned int size){
 for(unsigned int i=0;i<size;i++)if(!(bits[i/64]&(1UL<<(i%64))))return i;
 return size;
}
static void __set_bit(unsigned int i,unsigned long *b){b[i/64]|=1UL<<(i%64);}
static void __clear_bit(unsigned int i,unsigned long *b){b[i/64]&=~(1UL<<(i%64));}
static unsigned int fe_read(void *context,unsigned int reg){
 struct rtl_fe *fe=context;
 if(reg==0x3000)return fe->busy?BIT(31):0;
 assert(reg==0x3004);return fe->data;
}
static void fe_write(void *context,unsigned int reg,unsigned int value){
 struct rtl_fe *fe=context;assert(!fe->busy && reg==0x3004);fe->data=value;
}
static int fe_access(void *context,unsigned int reg,unsigned int value){
 struct rtl_fe *fe=context;
 assert(!fe->busy && reg==0x3000);unsigned int index=value&31;
 if(value&BIT(30)) {
  if(!fe->fail_write || fe->applied)fe->table[index]=fe->data;
  if(fe->fail_write){fe->fail_write=false;return -ETIMEDOUT;}
 } else {
  if(fe->fail_read){fe->fail_read=false;return -ETIMEDOUT;}
  fe->data=fe->table[index];
 }
 return 0;
}
static struct rtl_dq_io fe_io(struct rtl_fe *fe){return (struct rtl_dq_io){fe,fe_read,fe_write,fe_access};}
'''
test = r'''
int main(void){
 struct rtl_fe fe={};struct rtl_fe_flow *flows=calloc(4096,sizeof(*flows));assert(flows);
 struct rtl_dq_io io=fe_io(&fe);
 unsigned int word=123;
 for(unsigned int index=32;index<64;index++){
  assert(rtl_fe_interface_read(&io,index,&word)==-EINVAL && word==123);
  assert(rtl_fe_interface_write(&io,index,123)==-EINVAL && !fe.data);
 }
 fe.busy=true;
 assert(rtl_fe_interface_read(&io,0,&word)==-EBUSY && word==123);
 assert(rtl_fe_interface_write(&io,0,123)==-EBUSY);
 fe.busy=false;
 for(unsigned int i=0;i<32;i++)fe.table[i]=0x50000000+i;
 for(unsigned int i=0;i<4096;i++) {
  flows[i].source_mac=i%15;
  flows[i].pppoe=3U|((i%2?1234U:3456U)<<2);
  assert(!fe_interface_get(&fe,&flows[i]));
  assert(flows[i].counter<32);
  if(i<64)for(unsigned int owner=0;owner<=i;owner++){
   unsigned int expected=BIT(23)|BIT(18)|((flows[owner].source_mac+1)<<19)|flows[owner].pppoe;
   assert(fe.table[flows[owner].counter]==expected);
  }
  assert(fe.interfaces[flows[i].counter].source_mac==i%15);
  assert(fe.interfaces[flows[i].counter].pppoe==flows[i].pppoe);
  assert(flows[i].counted==(i<32));
  union sdk_eif row={.word=fe.table[flows[i].counter]};
  assert(row.fields.pppoe_set==1 && row.fields.pppoe_vld==1);
  assert(row.fields.pppoe_session_id==(i%2?1234U:3456U));
  assert(row.fields.mac_sa_vld==1 && row.fields.mac_sa_an_sel==i%15+1);
  assert(row.fields.pppoe_len_control==1 && !row.fields.reserved);
 }
 struct rtl_fe_flow other_session={.source_mac=0,.pppoe=3U|(65534U<<2)};
 assert(fe_interface_get(&fe,&other_session)==-ENOSPC && !other_session.interface_owned);
 for(unsigned int i=0;i<32;i++)assert(!fe_interface_put(&fe,&flows[i]));
 /* Reusing an EIF for exact counting must not restore it while shared flows remain. */
 struct rtl_fe_flow replacement={.source_mac=0,.pppoe=3U|(3456U<<2)};
 assert(!fe_interface_get(&fe,&replacement) && replacement.counted);
 assert(!fe_interface_put(&fe,&replacement));
 for(unsigned int i=32;i<4096;i++)assert(!fe_interface_put(&fe,&flows[i]));
 assert(!fe.counters[0]);
 for(unsigned int i=0;i<32;i++)assert(!fe.interfaces[i].users && fe.table[i]==0x50000000+i);
 struct rtl_fe_flow same[32]={},shared={},different={.pppoe=3U|(77U<<2)};
 for(unsigned int index=0;index<32;index++)
  assert(!fe_interface_get(&fe,&same[index]) && same[index].counted && same[index].counter==index);
 assert(fe_interface_get(&fe,&different)==-ENOSPC && !different.interface_owned);
 assert(!fe_interface_get(&fe,&shared) && !shared.counted && shared.counter==0);
 assert(!fe_interface_put(&fe,&same[0]) && fe.interfaces[0].users==1);
 assert(fe_interface_get(&fe,&different)==-ENOSPC && !different.interface_owned);
 assert(!fe_interface_put(&fe,&shared) && fe.table[0]==0x50000000);
 assert(!fe_interface_get(&fe,&different) && different.counted && different.counter==0);
 assert(!fe_interface_put(&fe,&different));
 for(unsigned int index=1;index<32;index++)assert(!fe_interface_put(&fe,&same[index]));
 assert(!fe.counters[0]);
 struct rtl_fe_flow failed={.source_mac=3};fe.fail_read=true;
 assert(fe_interface_get(&fe,&failed)==-ETIMEDOUT && !failed.interface_owned && !fe.counters[0]);
 for(unsigned int applied=0;applied<2;applied++){
  struct rtl_fe_flow owners[32]={},extra={.source_mac=1,.pppoe=3U|(33U<<2)};
  for(unsigned int index=0;index<32;index++){
   owners[index].source_mac=1;owners[index].pppoe=3U|((index+1)<<2);
   assert(!fe_interface_get(&fe,&owners[index]));
  }
  assert(fe_interface_get(&fe,&extra)==-ENOSPC && !extra.interface_owned);
  extra.pppoe=owners[0].pppoe;
  fe.applied=applied;fe.fail_write=true;
  assert(fe_interface_put(&fe,&owners[0])==-ETIMEDOUT && fe.interfaces[0].users==1);
  assert(fe_interface_get(&fe,&extra)==-ENOSPC && !extra.interface_owned);
  assert(!fe_interface_put(&fe,&owners[0]));
  fe.fail_write=true;
  assert(fe_interface_get(&fe,&extra)==-ETIMEDOUT && extra.interface_owned);
  struct rtl_fe_flow retry={.source_mac=1,.pppoe=extra.pppoe};
  assert(fe_interface_get(&fe,&retry)==-ENOSPC && !retry.interface_owned);
  assert(!fe_interface_put(&fe,&extra));
  for(unsigned int index=1;index<32;index++)assert(!fe_interface_put(&fe,&owners[index]));
  assert(!fe.counters[0] && fe.table[0]==0x50000000);
 }
 /* Native REMOVE/KEEP rows use the same padding policy without changing SID. */
 for(unsigned int pppoe=0;pppoe<=1;pppoe++) {
  struct rtl_fe_flow plain={.source_mac=14,.pppoe=pppoe};
  assert(!fe_interface_get(&fe,&plain));
  union sdk_eif row={.word=fe.table[plain.counter]};
  assert(row.fields.pppoe_set==pppoe && !row.fields.pppoe_vld);
  assert(!row.fields.pppoe_session_id && row.fields.pppoe_len_control==1);
  assert(row.fields.mac_sa_vld==1 && row.fields.mac_sa_an_sel==15);
  assert(!fe_interface_put(&fe,&plain) && fe.table[0]==0x50000000);
 }
 free(flows);
 puts("Native EIF: 4096 flows, 15 MACs, two PPPoE sessions, 32 physical rows, full table and timeout isolation passed");
}
'''
with tempfile.TemporaryDirectory(prefix='fe-interface-') as work:
    path = Path(work) / 'interfaces.c'
    binary = Path(work) / 'interfaces'
    path.write_text(common + function('fe_interface_get') + function('fe_interface_put') + test)
    subprocess.run(['cc', '-g', '-I', str(drivers), '-fsanitize=address,undefined', str(path), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
(root / 'logs').mkdir(exist_ok=True)
(root / 'logs/fe-interface-capacity.json').write_text(json.dumps({
    'production_source_sha256': hashlib.sha256(native.encode()).hexdigest(),
    'flows': 4096, 'source_MACs': 15, 'forwarding_interfaces': 32, 'exact_MIB_owners': 32,
    'PPPoE_sessions_isolated_with_identical_source_MAC': True,
    'SDK_EIF_fields_and_exclude_padding_policy': True,
    'shared_interface_refcounts_and_last_owner_restore': True,
    'counter_reassignment_without_cross_flow_accounting': True,
    'failed_register_restore_retains_owner_until_retry': True,
    'sanitizers': ['ASan', 'UBSan'], 'hardware_verified': False,
}, indent=2) + '\n')
