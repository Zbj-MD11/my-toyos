#!/usr/bin/env python3
"""Lab5: isolated builds and evidence checks. Run in the Linux VM."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parent.parent
HEADER = r'''
#include "sys.h"
#define P 4096UL
#define TOP (1UL<<38)
#define TF (TOP-2*P)
#define ST (TF-P)
#define END (TF-4096*P)
#define BEGIN (END-16384*P)
#define CHECK(x) do { if(!(x)) { syscall(7, __LINE__); for(;;); } } while(0)
int main(void) {
'''


def user(body):
    return HEADER + body + '\nsyscall(7,0); for(;;) asm volatile("nop"); }\n'


def cases():
    rows = []
    def add(name, category, body='', panic=None, kernel=False, variants=None, tokens=()):
        rows.append(dict(id=name, category=category, body=body, panic=panic,
                         kernel=kernel, variants=variants or [], tokens=list(tokens)))
    add('01_syscall_roundtrip','basic',r'''
        int a[5]; CHECK(syscall(SYS_copyout,a)==5);
        for(int i=0;i<5;i++) CHECK(a[i]==i+1);
        CHECK(syscall(SYS_copyin,a,5)==0);
        CHECK(syscall(SYS_copyinstr,"lab5-ready")==0);
        long h=syscall(SYS_brk,0); CHECK(h==8192);
        CHECK(syscall(SYS_brk,h)==h);
        long m=syscall(SYS_mmap,0,P); CHECK(m==BEGIN);
        CHECK(syscall(SYS_munmap,m,P)==0);
    ''',tokens=['sys_copyin: 1 2 3 4 5','sys_copyinstr: lab5-ready'])
    add('02_syscall_repeat','path','for(int i=0;i<32;i++) CHECK(syscall(SYS_brk,0)==8192);')
    add('03_unknown_syscall','exception',variants=[
        dict(body=f'syscall({n});',panic='syscall',tokens=[f'unknown syscall {n} from pid = 0'])
        for n in [0,8,-1,2147483647]])
    add('04_copy_lengths','boundary',r'''
        int a[7]={91,0,0,0,0,0,92}; CHECK(syscall(SYS_copyout,a+1)==5);
        CHECK(a[0]==91 && a[6]==92);
        for(int i=1;i<=5;i++) CHECK(a[i]==i);
        CHECK(syscall(SYS_copyin,a+1,1)==0); CHECK(syscall(SYS_copyin,a+1,5)==0);
    ''',tokens=['sys_copyin: 1','sys_copyin: 1 2 3 4 5'])
    add('05_copy_cross_page','path',r'''
        long h=syscall(SYS_brk,0); CHECK(syscall(SYS_brk,h+2*P)==h+2*P);
        unsigned char *a=(void*)(h+P-9); a[-1]=81; a[20]=82;
        CHECK(syscall(SYS_copyout,a)==5); CHECK(a[-1]==81 && a[20]==82);
        for(int i=0;i<5;i++) { unsigned int x=0; for(int j=0;j<4;j++) x|=(unsigned int)a[4*i+j]<<(8*j); CHECK(x==(unsigned int)i+1); }
        CHECK(syscall(SYS_copyin,a,5)==0);
        CHECK(syscall(SYS_copyout,(void*)(h+P-20))==5);
    ''',tokens=['sys_copyin: 1 2 3 4 5'])
    add('06_copy_strings','basic',r'''
        CHECK(syscall(SYS_copyinstr,"")==0); CHECK(syscall(SYS_copyinstr,"hello, world")==0);
        long h=syscall(SYS_brk,0); CHECK(syscall(SYS_brk,h+2*P)==h+2*P);
        char *s=(void*)(h+P-2); s[0]='a';s[1]='b';s[2]='c';s[3]=0;
        CHECK(syscall(SYS_copyinstr,s)==0);
    ''',tokens=['sys_copyinstr: hello, world','sys_copyinstr: abc'])
    add('07_string_limit','boundary',variants=[
        dict(body='char s[127]; for(int i=0;i<126;i++) s[i]=\'x\'; s[126]=0; CHECK(syscall(SYS_copyinstr,s)==0);'),
        dict(body='char s[128]; for(int i=0;i<127;i++) s[i]=\'x\'; s[127]=0; syscall(SYS_copyinstr,s);',panic='uvm_copyin_str:String too long')])
    add('08_copy_bad_length','exception',variants=[dict(body=f'int a[5]; syscall(SYS_copyin,a,{n});',panic='sys_copyin: invalid array length') for n in [0,6,-1]])
    add('09_copy_bad_address','exception',variants=[
        dict(body='syscall(SYS_copyin,0,1);',panic='uvm_copyin: invalid PTE permissions'),
        dict(body='syscall(SYS_copyout,P);',panic='uvm_copyout: invalid PTE permissions'),
        dict(body='syscall(SYS_copyin,TF,1);',panic='uvm_copyin: invalid PTE permissions'),
        dict(body='syscall(SYS_copyout,TOP);',panic='uvm_copyout: Invalid dst range'),
        dict(body='long h=syscall(SYS_brk,0); CHECK(syscall(SYS_brk,h+P)==h+P); syscall(SYS_copyout,h+P-8);',panic='uvm_copyout: invalid PTE permissions')])
    add('10_heap_query','basic','CHECK(syscall(SYS_brk,0)==8192); CHECK(syscall(SYS_brk,8192)==8192);')
    add('11_heap_growth','boundary',r'''
        long h=syscall(SYS_brk,0); CHECK(syscall(SYS_brk,h+1)==h+1);
        volatile char *p=(void*)h; p[0]=42;
        CHECK(syscall(SYS_brk,h+P)==h+P); CHECK(p[0]==42); p[P-1]=43;
        CHECK(syscall(SYS_brk,h+3*P+1)==h+3*P+1);
        CHECK(p[0]==42 && p[P-1]==43); p[3*P]=44; CHECK(p[3*P]==44);
    ''')
    add('12_heap_shrink','path',r'''
        long h=syscall(SYS_brk,0); CHECK(syscall(SYS_brk,h+4*P)==h+4*P);
        volatile char *p=(void*)h; p[0]=51; p[P]=52;
        CHECK(syscall(SYS_brk,h+P+1)==h+P+1); CHECK(p[0]==51 && p[P]==52);
        CHECK(syscall(SYS_brk,h+1)==h+1); CHECK(p[0]==51);
        CHECK(syscall(SYS_brk,h)==h);
    ''')
    add('13_heap_regrow','path',r'''
        long h=syscall(SYS_brk,0); CHECK(syscall(SYS_brk,h+2*P)==h+2*P);
        volatile char *p=(void*)h; p[0]=9; p[P]=8;
        CHECK(syscall(SYS_brk,h+P)==h+P); CHECK(p[0]==9);
        CHECK(syscall(SYS_brk,h+2*P)==h+2*P); CHECK(p[P]==0 && p[0]==9);
    ''')
    add('14_heap_invalid','exception',r'''
        CHECK(syscall(SYS_brk,8191)==-1); CHECK(syscall(SYS_brk,BEGIN+1)==-1);
        CHECK(syscall(SYS_brk,8192UL+0x100000000UL)==-1);
        CHECK(syscall(SYS_brk,0)==8192);
    ''')
    add('15_stack_store','path','volatile char *p=(void*)(ST-1); *p=61; CHECK(*p==61);',tokens=['[fault] cause=15'])
    add('16_stack_load','path','volatile char *p=(void*)(ST-P); CHECK(*p==0); *p=62; CHECK(*p==62);',tokens=['[fault] cause=13'])
    add('17_stack_multi','path','volatile char *p=(void*)(ST-3*P); p[0]=71; p[P]=72; p[2*P]=73; CHECK(p[0]==71 && p[P]==72 && p[2*P]==73);',tokens=['[fault] cause=15'])
    add('18_stack_boundary','boundary',variants=[
        dict(body='volatile char *p=(void*)END; *p=74; CHECK(*p==74);',tokens=['[fault] cause=15']),
        dict(body='*(volatile char*)(END-1)=1;',panic='trap_user_handler: invalid user stack page fault',fault=(15, ((1<<38)-2*4096-4096*4096)-1)),
        dict(body='*(volatile char*)P=1;',panic='trap_user_handler: invalid user stack page fault',fault=(15,4096))])
    add('19_depot_capacity','boundary',kernel=True)
    add('20_depot_reuse','path',kernel=True)
    add('21_depot_exhaust','exception',kernel=True,panic='mmap_region_alloc: depot is empty')
    add('22_depot_invalid_free','exception',kernel=True,variants=[dict(variant=i,panic=p) for i,p in enumerate(['mmap_region_free: NULL pointer','mmap_region_free: invalid mmap pointer','mmap_region_free: double free'])])
    add('23_depot_smp','concurrent',kernel=True)
    add('24_mmap_merge','path',r'''
        CHECK(syscall(SYS_mmap,BEGIN+4*P,3*P)==BEGIN+4*P);
        CHECK(syscall(SYS_mmap,BEGIN+10*P,2*P)==BEGIN+10*P);
        CHECK(syscall(SYS_mmap,BEGIN+2*P,2*P)==BEGIN+2*P);
        CHECK(syscall(SYS_mmap,BEGIN+12*P,P)==BEGIN+12*P);
        CHECK(syscall(SYS_mmap,BEGIN+7*P,3*P)==BEGIN+7*P);
        CHECK(syscall(SYS_mmap,BEGIN,2*P)==BEGIN);
        for(int i=0;i<13;i++) { volatile char *p=(void*)(BEGIN+i*P); *p=i+1; CHECK(*p==i+1); }
    ''')
    add('25_mmap_first_fit','path',r'''
        CHECK(syscall(SYS_mmap,BEGIN+2*P,2*P)==BEGIN+2*P);
        CHECK(syscall(SYS_mmap,BEGIN+8*P,P)==BEGIN+8*P);
        CHECK(syscall(SYS_mmap,0,P)==BEGIN);
        CHECK(syscall(SYS_mmap,0,3*P)==BEGIN+4*P);
        CHECK(syscall(SYS_mmap,0,2*P)==BEGIN+9*P);
    ''')
    add('26_munmap_shapes','path',r'''
        CHECK(syscall(SYS_mmap,BEGIN,10*P)==BEGIN);
        CHECK(syscall(SYS_mmap,BEGIN+20*P,4*P)==BEGIN+20*P);
        CHECK(syscall(SYS_munmap,BEGIN+3*P,2*P)==0);
        CHECK(syscall(SYS_munmap,BEGIN,P)==0);
        CHECK(syscall(SYS_munmap,BEGIN+8*P,2*P)==0);
        CHECK(syscall(SYS_munmap,BEGIN+20*P,4*P)==0);
        CHECK(syscall(SYS_munmap,BEGIN+P,2*P)==0);
    ''')
    add('27_mmap_reuse','path',r'''
        CHECK(syscall(SYS_mmap,BEGIN,3*P)==BEGIN); volatile char *p=(void*)BEGIN;
        p[0]=81;p[2*P]=82;p[P]=83;
        CHECK(syscall(SYS_munmap,BEGIN+P,P)==0); CHECK(p[0]==81 && p[2*P]==82);
        CHECK(syscall(SYS_mmap,0,P)==BEGIN+P); CHECK(p[P]==0); p[P]=84; CHECK(p[P]==84);
    ''')
    add('28_mmap_endpoints','boundary',r'''
        CHECK(syscall(SYS_mmap,BEGIN,P)==BEGIN); CHECK(syscall(SYS_mmap,END-P,P)==END-P);
        volatile char *a=(void*)BEGIN,*b=(void*)(END-P); a[0]=1;a[P-1]=2;b[0]=3;b[P-1]=4;
        CHECK(a[0]==1 && a[P-1]==2 && b[0]==3 && b[P-1]==4);
        CHECK(syscall(SYS_munmap,BEGIN,P)==0); CHECK(syscall(SYS_munmap,END-P,P)==0);
    ''')
    add('29_mmap_invalid_args','exception',r'''
        long a[5]={BEGIN- P,BEGIN+1,END,END-P,BEGIN};
        long n[5]={P,P,P,2*P,0};
        for(int i=0;i<5;i++){ CHECK(syscall(SYS_mmap,a[i],n[i])==-1); CHECK(syscall(SYS_munmap,a[i],n[i])==-1); }
        CHECK(syscall(SYS_mmap,BEGIN,P+1)==-1); CHECK(syscall(SYS_munmap,BEGIN,P+1)==-1);
    ''')
    add('30_mmap_overlap','exception',variants=[
        dict(body='CHECK(syscall(SYS_mmap,BEGIN+P,2*P)==BEGIN+P); syscall(SYS_mmap,BEGIN+2*P,P);',panic='uvm_mmap: overlap with previous region'),
        dict(body='CHECK(syscall(SYS_mmap,BEGIN+P,2*P)==BEGIN+P); syscall(SYS_mmap,BEGIN,2*P);',panic='uvm_mmap: overlap with next region')])
    add('31_munmap_invalid_range','exception',variants=[
        dict(body='syscall(SYS_munmap,BEGIN,P);',panic='uvm_munmap: mmap region not found'),
        dict(body='CHECK(syscall(SYS_mmap,BEGIN,P)==BEGIN); CHECK(syscall(SYS_munmap,BEGIN,P)==0); syscall(SYS_munmap,BEGIN,P);',panic='uvm_munmap: mmap region not found'),
        dict(body='CHECK(syscall(SYS_mmap,BEGIN,P)==BEGIN); CHECK(syscall(SYS_mmap,BEGIN+2*P,P)==BEGIN+2*P); syscall(SYS_munmap,BEGIN,3*P);',panic='uvm_munmap: unmapped or cross-region range')])
    add('32_mmap_no_space','exception',kernel=True,panic='uvm_mmap: no available mmap region')
    add('33_copy_minimal','basic',kernel=True)
    add('34_copy_regions','path',kernel=True)
    add('35_destroy_recovery','path',kernel=True)
    add('36_copy_destroy_repeat','path',kernel=True)
    assert len(rows)==36
    return rows


def replace_once(path, old, new):
    s=path.read_text(encoding='utf-8-sig')
    if s.count(old)!=1:
        raise RuntimeError(f'injection anchor changed: {path}: {old!r}')
    path.write_text(s.replace(old,new),encoding='utf-8',newline='\n')


def prepare(work, row, trial):
    work.mkdir(parents=True)
    for name in ['Makefile','common.mk','kernel.ld']:
        shutil.copy2(ROOT/name,work/name)
    shutil.copytree(ROOT/'src',work/'src')
    num=int(row['id'][:2])
    source=user(trial.get('body',row['body']))
    (work/'src/user/initcode.c').write_text(source,encoding='utf-8')
    probe=(ROOT/'tests/probe.c').read_text(encoding='utf-8')
    (work/'src/kernel/mem/lab5_probe.c').write_text(f'#define TEST_CASE {num}\n#define VARIANT {trial.get("variant",0)}\n'+probe,encoding='utf-8')
    replace_once(work/'src/kernel/syscall/type.h','#define SYS_MAX_NUM 6','#define SYS_MAX_NUM 7')
    replace_once(work/'src/kernel/syscall/syscall.c','static uint64 (*syscalls[])(void) = {','extern uint64 lab5_done(void);\nstatic uint64 (*syscalls[])(void) = {\n    [7] lab5_done,')
    replace_once(work/'src/kernel/main.c','        proc_make_first();','        extern void lab5_run(void); lab5_run();\n        proc_make_first();')
    replace_once(work/'src/kernel/proc/proc.c','swtch(&cpu->ctx, &proczero.ctx);','extern void lab5_created(void); lab5_created();\n    swtch(&cpu->ctx, &proczero.ctx);')
    if num==23:
        replace_once(work/'src/kernel/main.c','    trap_kernel_inithart();','    trap_kernel_inithart();\n    extern void lab5_smp(void); lab5_smp();')
    replace_once(work/'src/kernel/trap/trap_user.c','            uint64 flag=uvm_ustack_grow', '            printf("[fault] cause=%d addr=%x pc=%x\\n", (int)trap_id, stval, p->tf->user_to_kern_epc);\n            uint64 flag=uvm_ustack_grow')
    with (work/'src/kernel/mem/pmem.c').open('a',encoding='utf-8') as f:
        f.write('\nuint32 lab5_free_pages(bool kernel) { alloc_region_t *r=kernel?&kern_region:&user_region; spinlock_acquire(&r->lk); uint32 n=r->allocable; spinlock_release(&r->lk); return n; }\n')
    with (work/'src/kernel/mem/mmap.c').open('a',encoding='utf-8') as f:
        f.write('\nuint32 lab5_free_nodes(void) { spinlock_acquire(&list_lk); uint32 n=0; for(mmap_region_node_t *p=list_head.next;p;p=p->next) { assert(++n<=N_MMAP,"TEST: depot cycle"); } spinlock_release(&list_lk); return n; }\n')


def execute(row,trial,index,run,timeout):
    label=row['id']+(f'-{index+1:02}' if row['variants'] else '')
    work=run/'builds'/label
    log=run/(label+'.log')
    errors=[]
    try:
        prepare(work,row,trial)
        with (run/(label+'.build.log')).open('wb') as out:
            subprocess.run(['make','clean'],cwd=work,stdout=out,stderr=subprocess.STDOUT,check=True,timeout=30)
            subprocess.run(['make','build'],cwd=work,stdout=out,stderr=subprocess.STDOUT,check=True,timeout=120)
        elf=work/'target/kernel/kernel-qemu.elf'
        syms=subprocess.check_output(['riscv64-linux-gnu-nm','-n',str(elf)],text=True)
        if not any(s.split()==['0000000080000000','T','_entry'] for s in syms.splitlines()):
            raise RuntimeError('_entry is not at 0x80000000')
        if (work/'target/user/initcode').stat().st_size>4096:
            raise RuntimeError('user binary exceeds one code page')
        cmd=['qemu-system-riscv64','-machine','virt','-bios','none','-m','128M','-smp','2' if row['id'].startswith('23') else '1','-nographic','-monitor','none','-kernel',str(elf)]
        with log.open('wb') as out:
            out.write(('Command: '+' '.join(cmd)+'\n').encode()); out.flush()
            proc=subprocess.Popen(cmd,cwd=work,stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT)
            try:
                proc.wait(timeout=timeout)
                errors.append(f'QEMU exited early: {proc.returncode}')
            except subprocess.TimeoutExpired:
                proc.terminate()
                try: proc.wait(timeout=3)
                except subprocess.TimeoutExpired: proc.kill(); proc.wait()
        s=log.read_text(errors='replace')
        expected=trial.get('panic',row['panic'])
        panics=re.findall(r'^panic! (.*)$',s,re.M)
        if expected:
            if [p.strip() for p in panics]!=[expected]: errors.append('wrong/missing panic: '+repr(panics))
            if '[lab5] PASS' in s: errors.append('unexpected success marker before expected panic')
        else:
            if panics or 'unexpected user' in s: errors.append('unexpected trap/panic')
            if s.count(f'[lab5] PASS case={int(row["id"][:2])}\n')!=1: errors.append('success marker missing/duplicated')
        for token in row['tokens']+trial.get('tokens',[]):
            if token not in s: errors.append('missing '+token)
        if 'fault' in trial:
            cause,addr=trial['fault']
            faults=re.findall(r'\[fault\] cause=(\d+) addr=(?:0x)?([0-9a-fA-F]+)',s)
            if not any(int(c)==cause and int(a,16)==addr for c,a in faults): errors.append('wrong fault cause/address')
        if 'TEST:' in s: errors.append('test assertion failed')
    except (OSError,RuntimeError,subprocess.SubprocessError) as e:
        errors.append(str(e))
    status='FAIL' if errors else 'PASS'
    with log.open('a',encoding='utf-8') as out: out.write('\n[check] '+status+' '+('; '.join(errors) or 'all assertions satisfied')+'\n')
    print(f'  {label} {status}',flush=True)
    return dict(id=label,status=status,reasons=errors,log=log.name,build_log=label+'.build.log')


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--case',action='append',default=[])
    ap.add_argument('--list',action='store_true')
    ap.add_argument('--timeout',type=int,default=10)
    ap.add_argument('--prepare-only',type=Path,help='generate isolated sources, without building or running')
    args=ap.parse_args()
    rows=cases()
    if args.list:
        for r in rows: print(r['id'],r['category'],'runs='+str(len(r['variants']) or 1))
        return 0
    if set(args.case)-{r['id'] for r in rows}: ap.error('unknown case')
    if args.timeout<3: ap.error('timeout must be >=3')
    if args.case: rows=[r for r in rows if r['id'] in args.case]
    if args.prepare_only:
        for r in rows:
            for i,t in enumerate(r['variants'] or [{}]): prepare(args.prepare_only/(r['id']+f'-{i+1:02}'),r,t)
        print('Prepared sources only; no kernel tests executed.'); return 0
    base=ROOT/'tests/results'; base.mkdir(parents=True,exist_ok=True)
    run=base/time.strftime('%Y%m%d-%H%M%S'); run.mkdir(exist_ok=False)
    (base/'latest.txt').write_text(run.name,encoding='utf-8')
    metadata={'batch':run.name,'selected_cases':[r['id'] for r in rows],'full_batch':len(rows)==36,
              'source_note':'VM working copy; may contain local PMP adaptation. Per-case test injection is in builds/.',
              'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'src').rglob('*')) if p.is_file()}}
    for cmd in [['qemu-system-riscv64','--version'],['riscv64-linux-gnu-gcc','--version'],['git','rev-parse','HEAD']]:
        result=subprocess.run(cmd,cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        metadata[' '.join(cmd)]={'exit_code':result.returncode,'output':result.stdout}
    (run/'metadata.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    results=[]
    for r in rows:
        trials=[execute(r,t,i,run,args.timeout) for i,t in enumerate(r['variants'] or [{}])]
        results.append(dict(id=r['id'],category=r['category'],status='PASS' if all(t['status']=='PASS' for t in trials) else 'FAIL',trials=trials))
        (run/'status.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
    summary='LAB5 '+run.name+' | '+('FULL' if len(rows)==36 else 'PARTIAL')+'\n'
    summary+='\n'.join(r['id']+' '+r['status'] for r in results)
    summary+=f'\nPASS={sum(r["status"]=="PASS" for r in results)} FAIL={sum(r["status"]=="FAIL" for r in results)} CASES={len(results)} RUNS={sum(len(r["trials"]) for r in results)}\n'
    (run/'summary.txt').write_text(summary,encoding='utf-8'); print(summary)
    return int(any(r['status']=='FAIL' for r in results))


if __name__=='__main__': raise SystemExit(main())
