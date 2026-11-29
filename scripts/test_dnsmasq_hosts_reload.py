#!/usr/bin/env python3
"""Exercise dnsmasq's directory expansion with real scandir and allocation faults."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tarfile
import tempfile

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--before', action='store_true', help='Reproduce the unpatched leak')
parser.add_argument('--source', type=Path, default=root / 'sources/openwrt/dl/dnsmasq-2.93.tar.xz')
args = parser.parse_args()
assert hashlib.sha256(args.source.read_bytes()).hexdigest() == '0c00d4e5c97c8306e5fb932b348b34269c9c29a0e7df0e8e82958b407092bc19'

with tempfile.TemporaryDirectory(prefix='dnsmasq-hosts-') as directory:
    work = Path(directory)
    with tarfile.open(args.source) as archive:
        archive.extractall(work, filter='data')
    source = work / 'dnsmasq-2.93'
    package = work / 'package/network/services/dnsmasq'
    package.mkdir(parents=True)
    openwrt = root / 'sources/openwrt'
    makefile = 'package/network/services/dnsmasq/Makefile'
    (package / 'Makefile').write_bytes(subprocess.check_output(['git', '-C', str(openwrt), 'show', 'HEAD:' + makefile]))
    change = root / 'port/openwrt-patches/182-dnsmasq-hosts-reload.patch'
    subprocess.run(['git', 'init', '-q', str(work)], check=True)
    subprocess.run(['git', '-c', 'core.whitespace=', 'apply', str(change)], cwd=work, check=True)
    subprocess.run(['git', 'apply', '--reverse', '--check', str(change)], cwd=work, check=True)
    assert 'PKG_RELEASE:=4\n' in (package / 'Makefile').read_text()
    if not args.before:
        subprocess.run(['patch', '-s', '-p1', '--fuzz=0', '-i', str(package / 'patches/210-free-scandir-entries.patch')], cwd=source, check=True)

    option = (source / 'src/option.c').read_text()
    functions = option[option.index('static int file_filter('):option.index('\nvoid read_servers_file(')]
    test = r'''
#include "dnsmasq.h"
#include <assert.h>
#undef free

static void *scan_allocs[128];
static int scan_count, fail_scan, fail_alloc, errors;

void *whine_malloc_real(const char *func, unsigned int line, size_t size)
{
  (void)func; (void)line;
  if (fail_alloc && !--fail_alloc)
    return NULL;
  return calloc(1, size);
}

void my_syslog(int priority, const char *format, ...)
{
  (void)priority; (void)format;
  errors++;
}

static void checked_free(void *ptr)
{
  for (int i = 0; i < scan_count; i++)
    if (scan_allocs[i] == ptr)
      scan_allocs[i] = NULL;
  free(ptr);
}

static void scans_released(void)
{
  for (int i = 0; i < scan_count; i++)
    assert(!scan_allocs[i] && "scandir allocation leaked on hosts reload");
  scan_count = 0;
}

static int checked_scandir(const char *path, struct dirent ***names,
                          int (*filter)(const struct dirent *),
                          int (*compare)(const struct dirent **, const struct dirent **))
{
  scans_released();
  if (fail_scan) {
    /* The output is not valid on error; exercise failure after a successful scan. */
    errno = fail_scan;
    return -1;
  }
  int n = scandir(path, names, filter, compare);
  assert(n >= 0 && n + 1 <= (int)(sizeof(scan_allocs) / sizeof(*scan_allocs)));
  for (int i = 0; i < n; i++)
    scan_allocs[scan_count++] = (*names)[i];
  scan_allocs[scan_count++] = *names;
  return n;
}

#define free checked_free
#define scandir checked_scandir
''' + functions + r'''
#undef scandir
#undef free

static void clear_list(struct hostsfile *list)
{
  while (list) {
    struct hostsfile *next = list->next;
    free(list->fname);
    free(list);
    list = next;
  }
}

static struct hostsfile *new_directory(const char *path)
{
  struct hostsfile *entry = calloc(1, sizeof(*entry));
  assert(entry);
  entry->fname = strdup(path);
  entry->index = SRC_AH;
  return entry;
}

int main(int argc, char **argv)
{
  assert(argc == 2);
  char file[1024];
  snprintf(file, sizeof(file), "%s/hosts", argv[1]);
  FILE *f = fopen(file, "w");
  assert(f);
  fputs("192.0.2.1 router.test\n", f);
  fclose(f);
  /* Directory entries ignored by dnsmasq must not appear in the list. */
  char ignored[1024];
  snprintf(ignored, sizeof(ignored), "%s/.ignored", argv[1]);
  f = fopen(ignored, "w"); assert(f); fclose(f);

  struct hostsfile *list = new_directory(argv[1]);
  for (int i = 0; i < 10000; i++) {
    list = expand_filelist(list);
    scans_released();
    assert(list->flags & AH_INACTIVE);
    assert(list->next && !list->next->next);
    assert(!strcmp(list->next->fname, file));
    assert(!(list->next->flags & AH_INACTIVE));
  }
  for (int i = 0; i < 2; i++) {
    fail_scan = i ? EACCES : ENOMEM;
    int before = errors;
    list = expand_filelist(list);
    scans_released();
    assert(errors == before + 1);
  }
  fail_scan = 0;
  list = expand_filelist(list);
  scans_released();
  assert(!(list->next->flags & AH_INACTIVE));
  clear_list(list);

  /* Both the hostsfile and its path allocation can fail inside the scan. */
  for (int i = 1; i <= 2; i++) {
    list = new_directory(argv[1]);
    fail_alloc = i;
    list = expand_filelist(list);
    scans_released();
    assert(!list->next);
    fail_alloc = 0;
    list = expand_filelist(list);
    scans_released();
    assert(list->next && !(list->next->flags & AH_INACTIVE));
    clear_list(list);
  }
  assert(!unlink(file) && !unlink(ignored));
  list = expand_filelist(new_directory(argv[1]));
  scans_released();
  assert(!list->next);
  clear_list(list);
  puts("PASS: 10000 reloads, empty directory, scan errors, allocation failures and recovery");
}
'''
    (work / 'test.c').write_text(test)
    subprocess.run(['cc', '-std=gnu11', '-g', '-O1', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-I', str(source / 'src'),
                    str(work / 'test.c'), '-o', str(work / 'test')], check=True)
    hosts = work / 'hosts'
    hosts.mkdir()
    subprocess.run([str(work / 'test'), str(hosts)], check=True)
