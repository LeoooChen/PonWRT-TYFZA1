#!/usr/bin/env python3
"""提取真实 FDB 租约函数做故障注入；验证软件逻辑，不把寄存器桩当实机结果。"""
import hashlib  # 记录被测真实生产源码摘要，保证负例和修复版可区分。
import json  # 输出可复核证据，不读取设备配置。
import argparse  # 可分别对旧版验证元数据覆盖和超时丢 owner，避免首个断言遮住后续问题。
import os  # 只读取可选 CC，不改变系统编译器配置。
from pathlib import Path  # 从脚本位置定位仓库。
import re  # 原样抽取生产函数及结构，不重写被测算法。
import shlex  # 将 CC 安全拆分为参数，不启动 shell。
import subprocess  # 编译及断言失败必须返回非零。
import tempfile  # 自动清理生成的 C 文件和二进制。

ROOT = Path(__file__).resolve().parents[1]
DRIVERS = ROOT / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/ethernet/realtek'


def function(source, name):
    """按括号提取此快照中的简单 C 函数，保留生产正文。"""
    match = re.search(r'^static[^\n]*\b' + re.escape(name) + r'\([^;]*?\)\s*\{', source, re.M)
    if match is None:
        raise ValueError('未找到生产函数：' + name)
    end, depth = source.index('{', match.start()) + 1, 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[match.start():end] + '\n'


COMMON = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#define BIT(n) (1U << (n))
#include "rtl9617c-fe-pipeline.h" /* 真实生产 FDB key 与寄存器事务函数。 */
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64;
#define ETH_ALEN 6
struct rb_node { unsigned int unused; }; /* 完整生产 flow 结构需要此类型，FDB 函数不访问树。 */
struct rtl_fe_port;
struct list_head { struct list_head *next,*prev; };
static void init_list(struct list_head *h) { h->next=h->prev=h; }
static void list_add_tail(struct list_head *n,struct list_head *h) {
 n->prev=h->prev; n->next=h; h->prev->next=n; h->prev=n;
}
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define list_for_each_entry(p,h,m) for(struct list_head *n=(h)->next; n!=(h) && ((p)=container_of(n,__typeof__(*(p)),m)); n=n->next)
static bool ether_addr_equal(const u8 *a,const u8 *b) { return !memcmp(a,b,ETH_ALEN); }
static void ether_addr_copy(u8 *a,const u8 *b) { memcpy(a,b,ETH_ALEN); }

struct fdb_entry { bool present; unsigned int words[4]; }; /* 键只从 words 解码，不另存可能失配的 MAC。 */
struct rtl_fe {
 struct list_head flows;
 struct fdb_entry fdb[8]; /* 仅模拟查询、添加、删除和其副作用，不模拟整个硬件。 */
 unsigned int reg[0x4000/4];
 unsigned int queries,appends,deletes,mutations;
 unsigned int fail_query,fail_deletes;
 bool fail_append_before,fail_append_after;
};
static unsigned int fe_read(void *context,unsigned int reg) {
 return ((struct rtl_fe *)context)->reg[reg/4];
}
static void fe_write(void *context,unsigned int reg,unsigned int value) {
 ((struct rtl_fe *)context)->reg[reg/4]=value;
}
static bool same_key(const unsigned int *a,const unsigned int *b) {
 /* Taurus SDK：word1 bits3..31 包含 dot1p/scind/VID/MAC低13位，word2与word3低3位为剩余MAC。 */
 return (a[1]&~7U)==(b[1]&~7U) && a[2]==b[2] && (a[3]&7U)==(b[3]&7U);
}
static int fe_access(void *context,unsigned int reg,unsigned int command) {
 struct rtl_fe *fe=context;
 unsigned int words[4],index;
 assert(reg==0x1ca0); /* 新出现的寄存器访问不能被小桩默默忽略。 */
 for(unsigned int i=0;i<4;i++) words[i]=fe_read(fe,0x1cb0-i*4);
 for(index=0;index<8;index++) if(fe->fdb[index].present && same_key(fe->fdb[index].words,words)) break;
 switch(command&255) {
 case 4:
  fe->queries++;
  if(fe->queries==fe->fail_query) return -ETIMEDOUT;
  break;
 case 0x45:
  fe->appends++;
  if(fe->fail_append_before) { fe->fail_append_before=false; return -ETIMEDOUT; }
  if(index==8) for(index=0;index<8;index++) if(!fe->fdb[index].present) break;
  assert(index<8);
  fe->fdb[index].present=true; memcpy(fe->fdb[index].words,words,sizeof(words)); fe->mutations++;
  if(fe->fail_append_after) { fe->fail_append_after=false; return -ETIMEDOUT; }
  break;
 case 0x85:
  fe->deletes++;
  if(fe->fail_deletes) { fe->fail_deletes--; return -ETIMEDOUT; }
  if(index<8) { fe->fdb[index].present=false; fe->mutations++; }
  break;
 default: assert(!"unexpected FDB command");
 }
 fe_write(fe,0x1c2c,index<8?5U|(index<<4):15U);
 if(index<8) for(unsigned int i=0;i<4;i++) fe_write(fe,0x1cb0-i*4,fe->fdb[index].words[i]);
 return 0;
}
static struct rtl_dq_io fe_io(struct rtl_fe *fe) {
 return (struct rtl_dq_io){fe,fe_read,fe_write,fe_access};
}
'''

CASES = r'''
/* 与真实fe_install一致：只有资源准备成功的流，才允许后续共享它的FDB。 */
static int acquire(struct rtl_fe *fe,struct rtl_fe_flow *flow,const u8 *address) {
 int ret=fe_destination_get(fe,flow,address); /* 原样调用被测生产函数。 */
 if(!ret)flow->installed=true; /* 这只是调用者状态，不修改FDB算法或错误码。 */
 return ret;
}

static const u8 mac[ETH_ALEN]={2,1,2,3,4,5}; /* 合成目的地址，未读取用户网络。 */
#define VALID BIT(9) /* SDK 单播有效位，绝不能把它误称为静态位。 */
#define STATIC BIT(19)
#define DA_PERMIT BIT(20)
#define SA_PERMIT BIT(21)
#define AGE_MASK (255U<<11)
static unsigned int age(const struct fdb_entry *entry) { return (entry->words[0]>>11)&255; }
static void setup(struct rtl_fe *fe,struct rtl_fe_flow *a,struct rtl_fe_flow *b) {
 memset(fe,0,sizeof(*fe)); memset(a,0,sizeof(*a)); init_list(&fe->flows); list_add_tail(&a->list,&fe->flows);
 if(b) { memset(b,0,sizeof(*b)); list_add_tail(&b->list,&fe->flows); }
}
static void seed(struct rtl_fe *fe,bool dynamic) {
 struct fdb_entry *entry=&fe->fdb[3]; /* index=3 可发现没有实际读取索引就返回默认0的错误。 */
 entry->present=true; rtl_fe_fdb_key(entry->words,mac);
 entry->words[0]=(entry->words[0]&~(63U|AGE_MASK))|2U|(37U<<11);
 if(dynamic) entry->words[0]&=~STATIC; /* 正常 dynamic 条目仍有 VALID 位与非零年龄。 */
}
static int release(struct rtl_fe *fe,struct rtl_fe_flow *flow) {
 int ret=fe_destination_put(fe,flow);
 if(!ret) flow->destination_owned=false; /* 模拟真实 fe_delete：只有成功才放弃清理责任。 */
 return ret;
}
static void changed_metadata(struct fdb_entry *entry) {
 entry->words[0]=(entry->words[0]&~63U)|5U; /* 模拟当前学习端口从2变为5。 */
 rtl_fe_bits_set(entry->words,23,12,867); /* SDK 学习VID跨 word0高9位及word1低3位，不是key VID。 */
 entry->words[3]|=BIT(3); /* 全局99位为 lrned_untag_vld，保留MAC所在51..98位。 */
}
static void test_dynamic(void) {
 struct rtl_fe fe; struct rtl_fe_flow a;
 setup(&fe,&a,NULL); seed(&fe,true);
 assert(!acquire(&fe,&a,mac)); /* 核心要求：正常动态MAC必须仍能获得硬件资源。 */
 assert(a.destination_owned && !a.destination_created && a.destination_index==3);
 assert(fe.fdb[3].present && (fe.fdb[3].words[0]&(VALID|STATIC))==(VALID|STATIC));
 assert(fe.appends==1 && age(&fe.fdb[3])==37);
 assert(!release(&fe,&a) && !(fe.fdb[3].words[0]&STATIC) && fe.fdb[3].present);
 setup(&fe,&a,NULL); seed(&fe,false);
 assert(!acquire(&fe,&a,mac) && !release(&fe,&a));
 assert(!fe.appends && !fe.deletes); /* 完整静态条目只读借用。 */
 puts("PASS dynamic MAC acquires a valid hardware index; unchanged static entries are read-only");
}
static void test_shared(void) {
 struct rtl_fe fe; struct rtl_fe_flow a,b;
 setup(&fe,&a,&b); seed(&fe,true);
 assert(!acquire(&fe,&a,mac) && !acquire(&fe,&b,mac));
 assert(a.destination_index==b.destination_index && fe.appends==1);
 assert(!release(&fe,&a) && b.destination_owned && (fe.fdb[3].words[0]&STATIC));
 assert(fe.appends==1); /* 同 MAC 另一个引用还在，不能提前 unpin。 */
 assert(!release(&fe,&b) && !(fe.fdb[3].words[0]&STATIC) && fe.appends==2);
 puts("PASS shared MAC lease remains pinned until its final owner");
}
static void test_metadata(void) {
 struct rtl_fe fe; struct rtl_fe_flow a; unsigned int expected[4];
 setup(&fe,&a,NULL); seed(&fe,true); assert(!acquire(&fe,&a,mac));
 changed_metadata(&fe.fdb[3]); memcpy(expected,fe.fdb[3].words,sizeof(expected)); expected[0]&=~STATIC;
 assert(!release(&fe,&a));
 assert(!memcmp(expected,fe.fdb[3].words,sizeof(expected))); /* 旧版会写回保存的端口2和旧VID。 */
 puts("PASS release preserves the current port, learned VID and metadata instead of restoring an old snapshot");
}
static void test_permission(void) {
 struct rtl_fe fe; struct rtl_fe_flow a;
 setup(&fe,&a,NULL); seed(&fe,true); assert(!acquire(&fe,&a,mac));
 fe.fdb[3].words[0]&=~DA_PERMIT; /* DA原来为1、驱动未改变；外部后来禁用，释放不能重开。 */
 assert(!release(&fe,&a)); assert(!(fe.fdb[3].words[0]&(STATIC|DA_PERMIT)));
 assert(fe.fdb[3].words[0]&SA_PERMIT);
 setup(&fe,&a,NULL); seed(&fe,true); fe.fdb[3].words[0]&=~SA_PERMIT;
 assert(!acquire(&fe,&a,mac) && (fe.fdb[3].words[0]&SA_PERMIT));
 assert(!release(&fe,&a) && !(fe.fdb[3].words[0]&SA_PERMIT)); /* 自己置过的位必须正确恢复。 */
 puts("PASS release restores only flags changed by this lease and preserves later external permission changes");
}
static void test_age(void) {
 struct rtl_fe fe; struct rtl_fe_flow a;
 const unsigned int current[]={29,0,0},start[]={73,73,0},expected[]={29,73,255};
 for(unsigned int i=0;i<3;i++) {
  setup(&fe,&a,NULL); seed(&fe,true); assert(!acquire(&fe,&a,mac));
  fe.fdb[3].words[0]=(fe.fdb[3].words[0]&~AGE_MASK)|(current[i]<<11);
  fe.reg[0x1c00/4]=start[i]<<3; /* SDK L2E_CTRL aging_start_val 的真实位段。 */
  assert(!release(&fe,&a) && !(fe.fdb[3].words[0]&STATIC));
  assert(age(&fe.fdb[3])==expected[i]); /* 只在age=0时使用配置或公开默认255。 */
 }
 puts("PASS unpin preserves nonzero age and repairs zero age using configured start or SDK default 255");
}
static void test_replaced(void) {
 struct rtl_fe fe; struct rtl_fe_flow a; struct fdb_entry expected[8];
 for(unsigned int mode=0;mode<4;mode++) {
  setup(&fe,&a,NULL); seed(&fe,true); assert(!acquire(&fe,&a,mac));
  if(mode==0) fe.fdb[3].present=false; /* 原键消失，不可复活旧快照。 */
  if(mode==1) { fe.fdb[5]=fe.fdb[3]; fe.fdb[3].present=false; } /* 同键换index，不能改替代条目。 */
  if(mode==2) rtl_fe_bits_set(fe.fdb[3].words,39,12,42); /* 当前槽变为另一硬件key VID。 */
  if(mode==3) fe.fdb[3].words[0]&=~VALID; /* 查询仍返回槽，但条目已经失效。 */
  memcpy(expected,fe.fdb,sizeof(expected)); unsigned int writes=fe.mutations;
  assert(!release(&fe,&a) && !a.destination_owned);
  assert(fe.mutations==writes && !memcmp(expected,fe.fdb,sizeof(expected)));
 }
 puts("PASS vanished, relocated, rekeyed and invalid borrowed entries are left untouched");
}
static void test_acquire(void) {
 struct rtl_fe fe; struct rtl_fe_flow a;
 setup(&fe,&a,NULL); seed(&fe,true); fe.fail_query=1;
 assert(acquire(&fe,&a,mac)==-ETIMEDOUT && !a.destination_owned && !fe.mutations);
 setup(&fe,&a,NULL); seed(&fe,true); fe.fail_append_after=true;
 assert(acquire(&fe,&a,mac)==-ETIMEDOUT);
 assert(a.destination_owned && (fe.fdb[3].words[0]&STATIC));
 assert(!release(&fe,&a) && !(fe.fdb[3].words[0]&STATIC)); /* APPEND已生效后超时仍能撤销pin。 */
 setup(&fe,&a,NULL); seed(&fe,true); fe.fail_query=2;
 assert(acquire(&fe,&a,mac)==-ETIMEDOUT && a.destination_owned);
 assert(!release(&fe,&a) && !(fe.fdb[3].words[0]&STATIC));
 puts("PASS pin timeout after hardware effect and readback failure retain rollback ownership");
}
static void test_retry(void) {
 struct rtl_fe fe; struct rtl_fe_flow a;
 for(unsigned int mode=0;mode<3;mode++) {
  setup(&fe,&a,NULL); seed(&fe,true); assert(!acquire(&fe,&a,mac));
  if(mode==0) fe.fail_query=fe.queries+1;
  if(mode==1) fe.fail_append_before=true;
  if(mode==2) fe.fail_append_after=true;
  assert(release(&fe,&a)==-ETIMEDOUT && a.destination_owned);
  changed_metadata(&fe.fdb[3]); /* 两次尝试之间的新学习结果，也不能被旧重试覆盖。 */
  unsigned int expected[4]; memcpy(expected,fe.fdb[3].words,sizeof(expected)); expected[0]&=~STATIC;
  assert(!release(&fe,&a) && !a.destination_owned);
  assert(!memcmp(expected,fe.fdb[3].words,sizeof(expected)));
 }
 puts("PASS query/restore failures retain the lease and retry from fresh hardware data");
}
static void test_created(void) {
 struct rtl_fe fe; struct rtl_fe_flow a,b;
 setup(&fe,&a,&b); assert(!acquire(&fe,&a,mac) && !acquire(&fe,&b,mac));
 assert(a.destination_created && b.destination_created && a.destination_index==b.destination_index && fe.appends==1);
 assert(!release(&fe,&a) && !fe.deletes && b.destination_owned);
 fe.fail_deletes=12;
 for(unsigned int i=0;i<12;i++) assert(release(&fe,&b)==-ETIMEDOUT && b.destination_owned && fe.fdb[b.destination_index].present);
 assert(!release(&fe,&b) && !fe.fdb[b.destination_index].present && fe.deletes==13);
 setup(&fe,&a,NULL); fe.fail_append_after=true;
 assert(acquire(&fe,&a,mac)==-ETIMEDOUT && a.destination_owned && a.destination_created);
 assert(fe.fdb[0].present && !release(&fe,&a) && !fe.fdb[0].present);
 puts("PASS created entries share ownership, survive repeated deletion failures and roll back timed-out creation");
}
static void test_invalid(void) {
 struct rtl_fe fe;struct rtl_fe_flow a;unsigned int saved[4];
 setup(&fe,&a,NULL);seed(&fe,true);fe.fdb[3].words[0]&=~VALID; /* 命中但有效位已被外部清除。 */
 memcpy(saved,fe.fdb[3].words,sizeof(saved)); /* 记录原数据，拒绝时必须完全不写硬件。 */
 assert(acquire(&fe,&a,mac)==-EAGAIN && !a.destination_owned);
 assert(!fe.appends && !fe.deletes && !memcmp(saved,fe.fdb[3].words,sizeof(saved)));
 puts("PASS invalid borrowed entry is rejected without reactivation or ownership");
}
int main(int argc,char **argv) {
 assert(argc==2);
 if(!strcmp(argv[1],"all") || !strcmp(argv[1],"metadata")) test_metadata(); /* 旧版默认先暴露真实快照覆盖缺陷。 */
 if(!strcmp(argv[1],"all") || !strcmp(argv[1],"dynamic")) test_dynamic();
 if(!strcmp(argv[1],"all") || !strcmp(argv[1],"invalid")) test_invalid();
 if(!strcmp(argv[1],"all") || !strcmp(argv[1],"shared")) test_shared();
 if(!strcmp(argv[1],"all") || !strcmp(argv[1],"permission")) test_permission();
 if(!strcmp(argv[1],"all") || !strcmp(argv[1],"age")) test_age();
 if(!strcmp(argv[1],"all") || !strcmp(argv[1],"replaced")) test_replaced();
 if(!strcmp(argv[1],"all") || !strcmp(argv[1],"acquire")) test_acquire();
 if(!strcmp(argv[1],"all") || !strcmp(argv[1],"retry")) test_retry();
 if(!strcmp(argv[1],"all") || !strcmp(argv[1],"created")) test_created();
 return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=DRIVERS / 'rtl9617c-fe.c')
    parser.add_argument('--case', default='all', choices=('all', 'dynamic', 'invalid', 'shared', 'metadata',
                        'permission', 'age', 'replaced', 'acquire', 'retry', 'created'))
    args = parser.parse_args()
    source = args.source.read_text()
    flow = re.search(r'^struct rtl_fe_flow \{.*?^\};', source, re.M | re.S)
    if flow is None:
        raise ValueError('未找到生产 rtl_fe_flow 结构')
    code = COMMON + flow.group(0) + '\n'
    code += function(source, 'fe_destination_get') + function(source, 'fe_destination_put') + CASES
    with tempfile.TemporaryDirectory(prefix='fe-destination-lease-') as directory:
        temp = Path(directory)
        (temp / 'test.c').write_text(code)
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-g',
                       '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-I'+str(DRIVERS),
                       str(temp/'test.c'), '-o', str(temp/'test')], check=True)
        environment = dict(os.environ, UBSAN_OPTIONS='halt_on_error=1')  # 失败立即报出未定义行为。
        if os.sys.platform.startswith('linux'):
            environment['ASAN_OPTIONS'] = 'detect_leaks=1'  # Linux同时做退出时泄漏检查。
        subprocess.run([str(temp/'test'), args.case], check=True, env=environment)
    print(json.dumps({'production_source_sha256': hashlib.sha256(source.encode()).hexdigest(),
                      'case': args.case, 'sanitizers': ['ASan', 'UBSan'],
                      'hardware_tested': False}, ensure_ascii=False))


if __name__ == '__main__':
    main()
