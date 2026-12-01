#!/usr/bin/env python3
"""用32物理行验证生产EIF函数；--source可对旧版作失败反证。"""
from pathlib import Path
import argparse
import hashlib
import json
import re
import subprocess
import tempfile

# 不改生产代码；旧版和候选共用同一个5位硬件模型，防止测试跟着错误假设走。
root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source', type=Path, help='另一份rtl9617c-fe.c，例如第一版备份')
args = parser.parse_args()
source = args.source or root / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/ethernet/realtek/rtl9617c-fe.c'
native = source.read_text()
digest = hashlib.sha256(native.encode()).hexdigest()


def constant(name):
    # 容量从被测文件读取，不能硬编码32掩盖生产仍使用64的错误。
    match = re.search(r'^#define\s+' + name + r'\s+(\d+)\b', native, re.M)
    if not match or not 0 < int(match.group(1)) <= 64:
        raise SystemExit(f'无法读取受支持的数值常量 {name}：{source}')
    return int(match.group(1))


def function(name):
    # 提取并编译真实get/put，而不是在测试中重写一个正确实现。
    start = re.search(r'^static int ' + name + r'\(', native, re.M).start()
    end = native.index('{', start) + 1
    depth = 1
    while depth:
        depth += (native[end] == '{') - (native[end] == '}')
        end += 1
    return native[start:end]


capacity = constant('FE_INTERFACES')
common = f'#define FE_INTERFACES {capacity}\n#define FE_COUNTERS {constant("FE_COUNTERS")}\n' + r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#define BIT(n) (1U << (n))
struct rtl_fe_interface {unsigned int users,saved,source_mac,pppoe;bool counted;};
struct rtl_fe_flow {unsigned int source_mac,counter,pppoe;bool counted,interface_owned;};
struct rtl_fe {
 /* 软件保留64个owner，旧版能暴露别名问题，而非先发生数组越界。 */
 unsigned long counters[1];struct rtl_fe_interface interfaces[64];
 /* 目标0x3000.addr只有bits4:0，物理行数不能跟随软件容量宏变大。 */
 unsigned int table[32],data,writes;bool fail_read,fail_write,apply_before_timeout;
};
_Static_assert(sizeof(unsigned long)>=8,"测试的64位owner位图需要64位宿主");
static unsigned int find_first_zero_bit(unsigned long *bits,unsigned int size){
 for(unsigned int i=0;i<size;i++)if(!(bits[0]&(1UL<<i)))return i;
 return size;
}
static void __set_bit(unsigned int i,unsigned long *bits){bits[0]|=1UL<<i;}
static void __clear_bit(unsigned int i,unsigned long *bits){bits[0]&=~(1UL<<i);}
static unsigned int fe_read(struct rtl_fe *fe,unsigned int reg){assert(reg==0x3004);return fe->data;}
static void fe_write(struct rtl_fe *fe,unsigned int reg,unsigned int value){assert(reg==0x3004);fe->data=value;}
static int fe_access(struct rtl_fe *fe,unsigned int reg,unsigned int value){
 assert(reg==0x3000);
 unsigned int index=value&31; /* 关键：逻辑32寻址物理0，不能再使用&63。 */
 if(value&BIT(30)) {
  fe->writes++;
  if(fe->fail_write) {
   fe->fail_write=false;
   /* 超时可能已生效：两种结果都要留owner，直到恢复原行成功。 */
   if(fe->apply_before_timeout)fe->table[index]=fe->data;
   return -ETIMEDOUT;
  }
  fe->table[index]=fe->data;
 } else {
  if(fe->fail_read){fe->fail_read=false;return -ETIMEDOUT;}
  fe->data=fe->table[index];
 }
 return 0;
}
static unsigned int expected(const struct rtl_fe_flow *flow){
 /* 比较全部有效字段：PAD、源MAC有效/选择器、PPP状态及会话。 */
 return BIT(23)|BIT(18)|((flow->source_mac+1)<<19)|flow->pppoe;
}
static void initialize(struct rtl_fe *fe){
 for(unsigned int i=0;i<32;i++)fe->table[i]=0x50000000+i;
}
static void check_rows(struct rtl_fe *fe,struct rtl_fe_flow *flows,unsigned int count){
 for(unsigned int i=0;i<count;i++) {
  unsigned int actual=fe->table[flows[i].counter&31];
  if(actual!=expected(&flows[i])) {
   /* 旧版反证指出被覆盖的旧流；正常退出，避免assert生成core dump。 */
   fprintf(stderr,"EIF_ALIAS allocation_count=%u victim_flow=%u logical_if=%u physical_if=%u expected=%08x actual=%08x\n",
           count,i,flows[i].counter,flows[i].counter&31,expected(&flows[i]),actual);
   exit(10);
  }
 }
}
static void check_restored(struct rtl_fe *fe){
 assert(!fe->counters[0]);
 for(unsigned int i=0;i<32;i++)assert(!fe->interfaces[i].users && fe->table[i]==0x50000000+i);
}
'''
test = r'''
int main(void){
 /* 每次新增后重查所有存活流，保证不会只验证新流而漏掉被覆盖的旧流。 */
 {
  struct rtl_fe fe={};struct rtl_fe_flow flows[96]={};initialize(&fe);
  for(unsigned int i=0;i<96;i++) {
   flows[i].source_mac=i%15;flows[i].pppoe=i%2?0:3U|(47167U<<2);
   assert(!fe_interface_get(&fe,&flows[i]));check_rows(&fe,flows,i+1);
   assert(flows[i].counter<32); /* 真正交给action的索引必须在物理范围内。 */
  }
  for(unsigned int i=0;i<96;i++)assert(!fe_interface_put(&fe,&flows[i]));
  check_restored(&fe);puts("PASS: 5-bit hardware addresses preserve every live EIF recipe");
 }
 /* 32种配方占满后，第33种无匹配配方拒绝，已有配方仍可共享。 */
 {
  struct rtl_fe fe={};struct rtl_fe_flow flows[32]={};initialize(&fe);
  for(unsigned int i=0;i<32;i++) {
   flows[i].source_mac=1;flows[i].pppoe=3U|((i+1)<<2);
   assert(!fe_interface_get(&fe,&flows[i]));check_rows(&fe,flows,i+1);
  }
  struct rtl_fe_flow incompatible={.source_mac=1,.pppoe=3U|(33U<<2)};
  unsigned int writes=fe.writes;
  assert(fe_interface_get(&fe,&incompatible)==-ENOSPC && !incompatible.interface_owned);
  assert(fe.writes==writes);check_rows(&fe,flows,32);
  struct rtl_fe_flow shared={.source_mac=1,.pppoe=flows[0].pppoe};
  assert(!fe_interface_get(&fe,&shared) && !shared.counted && shared.counter==0);
  assert(!fe_interface_put(&fe,&flows[0])); /* 计数owner退出，共享者保住物理行。 */
  struct rtl_fe_flow replacement={.source_mac=1,.pppoe=shared.pppoe};writes=fe.writes;
  assert(!fe_interface_get(&fe,&replacement) && replacement.counted && replacement.counter==0);
  assert(fe.writes==writes && fe.table[0]==expected(&shared)); /* 接管计数不改共享配置。 */
  assert(!fe_interface_put(&fe,&replacement));
  assert(fe.interfaces[0].users==1 && fe.table[0]==expected(&shared));
  assert(!fe_interface_put(&fe,&shared));
  for(unsigned int i=1;i<32;i++)assert(!fe_interface_put(&fe,&flows[i]));
  check_restored(&fe);puts("PASS: distinct-capacity boundary and counter-owner reassignment");
 }
 /* 先覆盖30种配方；4096连接全部取得合法EIF，后续引用共享而非软件回退。 */
 {
  struct rtl_fe fe={};struct rtl_fe_flow *flows=calloc(4096,sizeof(*flows));assert(flows);initialize(&fe);
  unsigned int counted=0;
  for(unsigned int i=0;i<4096;i++) {
   flows[i].source_mac=i%15;flows[i].pppoe=3U|((i%2?1234U:3456U)<<2);
   assert(!fe_interface_get(&fe,&flows[i]) && flows[i].interface_owned && flows[i].counter<32);
   assert(flows[i].counted==(i<32));counted+=flows[i].counted;check_rows(&fe,flows,i+1);
  }
  assert(counted==32);
  for(unsigned int i=0;i<4096;i++)assert(!fe_interface_put(&fe,&flows[i]));
  check_restored(&fe);free(flows);
  puts("PASS: 4096 accepted flows / 30 seeded recipes / 32 counted + 4064 shared uncounted");
 }
 /* 如前32流都同配方，后来的第二种也可能ENOSPC：明确既有顺序边界，不夸大容量。 */
 {
  struct rtl_fe fe={};struct rtl_fe_flow flows[32]={};initialize(&fe);
  for(unsigned int i=0;i<32;i++){flows[i].source_mac=1;assert(!fe_interface_get(&fe,&flows[i]));}
  struct rtl_fe_flow next={.source_mac=2};unsigned int writes=fe.writes;
  assert(fe_interface_get(&fe,&next)==-ENOSPC && !next.interface_owned && fe.writes==writes);
  check_rows(&fe,flows,32);
  for(unsigned int i=0;i<32;i++)assert(!fe_interface_put(&fe,&flows[i]));
  check_restored(&fe);puts("PASS: existing recipe-arrival-order limit is explicit and non-destructive");
 }
 /* 读失败不占资源；写入和恢复分别模拟已生效/未生效超时的全部组合。 */
 for(unsigned int setup_applied=0;setup_applied<2;setup_applied++) {
  for(unsigned int restore_applied=0;restore_applied<2;restore_applied++) {
   struct rtl_fe fe={};struct rtl_fe_flow flow={.source_mac=3,.pppoe=3U|(47167U<<2)};initialize(&fe);
   fe.fail_read=true;
   assert(fe_interface_get(&fe,&flow)==-ETIMEDOUT && !flow.interface_owned && !fe.counters[0]);
   fe.fail_write=true;fe.apply_before_timeout=setup_applied;
   assert(fe_interface_get(&fe,&flow)==-ETIMEDOUT && flow.interface_owned);
   assert(fe.interfaces[0].users==1 && fe.interfaces[0].saved==0x50000000 && fe.counters[0]==1);
   assert(fe.table[0]==(setup_applied?expected(&flow):0x50000000));
   fe.fail_write=true;fe.apply_before_timeout=restore_applied;
   assert(fe_interface_put(&fe,&flow)==-ETIMEDOUT);
   assert(fe.interfaces[0].users==1 && fe.interfaces[0].saved==0x50000000 && fe.counters[0]==1);
   assert(!fe_interface_put(&fe,&flow));check_restored(&fe); /* 只在恢复成功后释放资源。 */
  }
 }
 puts("PASS: applied/unapplied setup and restore timeouts retain ownership until recovery");
 for(unsigned int pppoe=0;pppoe<=1;pppoe++) {
  struct rtl_fe fe={};struct rtl_fe_flow flow={.source_mac=14,.pppoe=pppoe};initialize(&fe);
  assert(!fe_interface_get(&fe,&flow));check_rows(&fe,&flow,1);
  assert(!fe_interface_put(&fe,&flow));check_restored(&fe);
 }
 puts("PASS: plain/keep-PPPoE rows preserve source selector and padding policy");
 return 0;
}
'''
print(f'source={source}\nsha256={digest}\nsoftware_interfaces={capacity} hardware_rows=32', flush=True)
# 干净检出也可直接运行：临时构建和结果目录均由测试自身准备。
(root / 'artifacts').mkdir(exist_ok=True)
(root / 'logs').mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / 'artifacts', prefix='fe-interface-') as work:
    path = Path(work) / 'interfaces.c'
    binary = Path(work) / 'interfaces'
    path.write_text(common + function('fe_interface_get') + function('fe_interface_put') + test)
    # 检查宿主内存与未定义行为；本地模型通过不代表现网已验证。
    subprocess.run(['cc', '-g', '-fsanitize=address,undefined', str(path), '-o', str(binary)], check=True)
    result = subprocess.run([str(binary)])

# 旧源码反证另存，不覆盖候选的正式通过日志。
log = root / 'logs' / (f'fe-interface-capacity-source-{digest[:12]}.json' if args.source else 'fe-interface-capacity.json')
log.write_text(json.dumps({
    'production_source': str(source.resolve()), 'production_source_sha256': digest,
    'passed': result.returncode == 0, 'returncode': result.returncode,
    'software_interfaces': capacity, 'physical_interfaces': 32, 'hardware_address_bits': 5,
    'flows': 4096, 'seeded_recipes': 30, 'exact_MIB_owners': 32,
    'checks_completed': result.returncode == 0, 'recipe_arrival_order_limit_preserved': True,
    'sanitizers': ['ASan', 'UBSan'], 'hardware_verified': False,
}, indent=2) + '\n')
raise SystemExit(result.returncode if result.returncode >= 0 else 1)
