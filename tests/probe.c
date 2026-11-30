/* Injected only into isolated case builds. No production source modifications. */
#include "mod.h"
#include "../proc/mod.h"
extern uint32 lab5_free_pages(bool kernel);
extern uint32 lab5_free_nodes(void);
extern pgtbl_t proc_pgtbl_init(uint64 tf);
extern char trampoline[];
static mmap_region_t *nodes[N_MMAP];
static uint64 node_addresses[2][N_MMAP/2];
static int ready[2], finished[2];

static void ok(bool value) { assert(value, "TEST: lab5 invariant failed"); }
static void pass(void) { printf("[lab5] PASS case=%d\n", TEST_CASE); }
static bool mapped(pgtbl_t t,uint64 va)
{
    pte_t *p=vm_getpte(t,va,false);
    return p && (*p & PTE_V);
}
static uint64 physical(pgtbl_t t,uint64 va)
{
    pte_t *p=vm_getpte(t,va,false); ok(p && (*p & PTE_V));
    return PTE_TO_PA(*p);
}
static void flags(pgtbl_t t,uint64 va,int expected)
{
    pte_t *p=vm_getpte(t,va,false); ok(p && (*p & PTE_V));
    ok((*p & (PTE_U|PTE_R|PTE_W|PTE_X))==(uint64)expected);
}
static void region(proc_t *p,uint64 *begins,uint32 *sizes,int n)
{
    mmap_region_t *r=p->mmap;
    for(int i=0;i<n;i++) { ok(r!=NULL); ok(r->begin==begins[i] && r->npages==sizes[i]); r=r->next; }
    ok(r==NULL);
    ok(lab5_free_nodes()==N_MMAP-(uint32)n);
    printf("[probe] exact region list and depot count OK\n");
}

uint64 lab5_done(void)
{
    proc_t *p=myproc();
    printf("[probe] user completion argument=%d\n",(int)p->tf->a0);
    ok(p->tf->a0==0);
    uint64 b[4]; uint32 n[4];
    if(TEST_CASE==12) {
        ok(p->heap_top==USER_BASE+PGSIZE);
        for(int i=0;i<4;i++) ok(!mapped(p->pgtbl,USER_BASE+PGSIZE+i*PGSIZE));
        printf("[probe] shrunk heap mappings absent\n");
    }
    if(TEST_CASE==13) ok(mapped(p->pgtbl,USER_BASE+2*PGSIZE));
    if(TEST_CASE==14) { ok(p->heap_top==USER_BASE+PGSIZE); ok(!mapped(p->pgtbl,USER_BASE+PGSIZE)); }
    if(TEST_CASE>=15 && TEST_CASE<=18) {
        uint64 count=TEST_CASE==17?4:(TEST_CASE==18?(TRAPFRAME-MMAP_END)/PGSIZE:2);
        ok(p->ustack_npage==count);
        uint64 bottom=TRAPFRAME-count*PGSIZE;
        for(uint64 a=bottom;a<TRAPFRAME;a+=PGSIZE) flags(p->pgtbl,a,PTE_R|PTE_W|PTE_U);
        printf("[probe] stack page count and permissions OK\n");
    }
    if(TEST_CASE==24) { b[0]=MMAP_BEGIN;n[0]=13;region(p,b,n,1); }
    if(TEST_CASE==25) {
        b[0]=MMAP_BEGIN;n[0]=1;b[1]=MMAP_BEGIN+2*PGSIZE;n[1]=5;
        b[2]=MMAP_BEGIN+8*PGSIZE;n[2]=3;region(p,b,n,3);
    }
    if(TEST_CASE==26) {
        b[0]=MMAP_BEGIN+5*PGSIZE;n[0]=3;region(p,b,n,1);
        for(int i=0;i<24;i++) ok(mapped(p->pgtbl,MMAP_BEGIN+i*PGSIZE)==(i>=5 && i<8));
        printf("[probe] unmapped holes and retained PTEs OK\n");
    }
    if(TEST_CASE==27) { b[0]=MMAP_BEGIN;n[0]=3;region(p,b,n,1); }
    if(TEST_CASE==1 || TEST_CASE==28 || TEST_CASE==29) region(p,b,n,0);
    uint64 end=MMAP_BEGIN;
    for(mmap_region_t *r=p->mmap;r;r=r->next) {
        ok(r->begin>=end && r->npages>0);
        for(uint32 i=0;i<r->npages;i++) flags(p->pgtbl,r->begin+i*PGSIZE,PTE_U|PTE_R|PTE_W);
        end=r->begin+(uint64)r->npages*PGSIZE;
    }
    pass(); return 0;
}

void lab5_created(void)
{
    if(TEST_CASE!=32) return;
    /* Synthetic metadata tests address-space search failure without allocating 64 MiB. */
    proc_t *p=myproc(); mmap_region_t *r=mmap_region_alloc();
    r->begin=MMAP_BEGIN;r->npages=(MMAP_END-MMAP_BEGIN)/PGSIZE;r->next=NULL;p->mmap=r;
    printf("[probe] synthetic full mmap metadata; testing search only\n");
    uvm_mmap(0,1,PTE_R|PTE_W);
    panic("TEST: mmap no-space accepted");
}

static void map_page(pgtbl_t t,uint64 va,int perm,unsigned char byte)
{
    void *page=pmem_alloc(false);memset(page,byte,PGSIZE);
    vm_mappages(t,va,(uint64)page,PGSIZE,perm);
}
static void copy_check(pgtbl_t a,pgtbl_t b,uint64 va)
{
    pte_t *x=vm_getpte(a,va,false),*y=vm_getpte(b,va,false);
    ok(x && y && (*x&PTE_V) && (*y&PTE_V));
    ok(PTE_FLAGS(*x)==PTE_FLAGS(*y));
    unsigned char *s=(void*)PTE_TO_PA(*x),*d=(void*)PTE_TO_PA(*y);
    ok(s!=d);for(uint32 i=0;i<PGSIZE;i++) ok(s[i]==d[i]);
    unsigned char v=s[0];d[0]^=0xAA;ok(s[0]==v);
    unsigned char w=d[1];s[1]^=0x55;ok(d[1]==w);
}
static void copy_destroy(bool rich,bool verify_recovery)
{
    uint32 k=lab5_free_pages(true),u=lab5_free_pages(false),nodes_before=lab5_free_nodes();
    pgtbl_t a=proc_pgtbl_init((uint64)pmem_alloc(true));
    pgtbl_t b=proc_pgtbl_init((uint64)pmem_alloc(true));
    uint64 bt=physical(b,TRAPFRAME),at=physical(a,TRAPFRAME);
    ((unsigned char*)bt)[0]=0xA3;((unsigned char*)at)[0]=0xA4;
    uint64 vas[8];int cnt=0;
    vas[cnt++]=USER_BASE;map_page(a,USER_BASE,PTE_U|PTE_R|PTE_X,0x11);
    vas[cnt++]=USTACK;map_page(a,USTACK,PTE_U|PTE_R|PTE_W,0x22);
    uint64 heap=USER_BASE+PGSIZE,stack=1;
    mmap_region_t *r=NULL,*s=NULL;
    if(rich) {
        heap+=PGSIZE+1;stack=2;
        vas[cnt++]=USER_BASE+PGSIZE;map_page(a,vas[cnt-1],PTE_U|PTE_R|PTE_W,0x33);
        vas[cnt++]=USER_BASE+2*PGSIZE;map_page(a,vas[cnt-1],PTE_U|PTE_R|PTE_W,0x34);
        vas[cnt++]=USTACK-PGSIZE;map_page(a,vas[cnt-1],PTE_U|PTE_R|PTE_W,0x44);
        r=mmap_region_alloc();s=mmap_region_alloc();
        r->begin=MMAP_BEGIN;r->npages=1;r->next=s;
        s->begin=MMAP_BEGIN+3*PGSIZE;s->npages=1;s->next=NULL;
        vas[cnt++]=r->begin;map_page(a,r->begin,PTE_U|PTE_R|PTE_W,0x55);
        vas[cnt++]=s->begin;map_page(a,s->begin,PTE_U|PTE_R|PTE_W,0x66);
    }
    uvm_copy_pgtbl(a,b,heap,stack,r);
    for(int i=0;i<cnt;i++) copy_check(a,b,vas[i]);
    ok(!mapped(b,MMAP_BEGIN+PGSIZE));
    ok(physical(b,TRAPFRAME)==bt && ((unsigned char*)bt)[0]==0xA3);
    ok(physical(a,TRAPFRAME)==at && ((unsigned char*)at)[0]==0xA4 && bt!=at);
    ok(physical(a,TRAMPOLINE)==(uint64)trampoline && physical(b,TRAMPOLINE)==(uint64)trampoline);
    printf("[probe] full page bytes, flags, independence, holes and special mappings OK\n");
    uint64 first=physical(a,USER_BASE);unsigned char value=*(unsigned char*)first;
    uvm_destroy_pgtbl(b);
    ok(physical(a,USER_BASE)==first && *(unsigned char*)first==value);
    printf("[probe] source remains valid after destroying copy\n");
    uvm_destroy_pgtbl(a);
    if(r) { mmap_region_free(r);mmap_region_free(s); }
    if(verify_recovery) {
        ok(lab5_free_pages(true)==k && lab5_free_pages(false)==u && lab5_free_nodes()==nodes_before);
        printf("[probe] kernel/user free page counts and node count restored\n");
    }
}

void lab5_run(void)
{
    if(TEST_CASE>=19 && TEST_CASE<=22) {
        ok(lab5_free_nodes()==N_MMAP);
        if(TEST_CASE==22) {
            if(VARIANT==0) mmap_region_free(NULL);
            if(VARIANT==1) { static mmap_region_t fake; mmap_region_free(&fake); }
            if(VARIANT==2) { mmap_region_t *r=mmap_region_alloc();mmap_region_free(r);mmap_region_free(r); }
            panic("TEST: invalid free accepted");
        }
        for(int i=0;i<N_MMAP;i++) {
            nodes[i]=mmap_region_alloc();ok(nodes[i]!=NULL);
            ok(nodes[i]->begin==0 && nodes[i]->npages==0 && nodes[i]->next==NULL);
            for(int j=0;j<i;j++) ok(nodes[i]!=nodes[j]);
        }
        ok(lab5_free_nodes()==0);printf("[probe] allocated 256 unique cleared nodes\n");
        if(TEST_CASE==21) { mmap_region_alloc();panic("TEST: capacity exceeded"); }
        for(int i=0;i<N_MMAP;i++) {
            nodes[i]->begin=PGSIZE;nodes[i]->npages=1;nodes[i]->next=nodes[0];
            mmap_region_free(nodes[i]);
        }
        ok(lab5_free_nodes()==N_MMAP);
        if(TEST_CASE==20) {
            for(int i=0;i<N_MMAP;i++) {
                mmap_region_t *r=mmap_region_alloc();ok(r==nodes[N_MMAP-1-i]);
                ok(r->begin==0 && r->npages==0 && r->next==NULL);
            }
            for(int i=0;i<N_MMAP;i++) mmap_region_free(nodes[i]);
            ok(lab5_free_nodes()==N_MMAP);printf("[probe] full depot reuse and clear OK\n");
        }
    } else if(TEST_CASE>=33) {
        int rounds=TEST_CASE==36?16:1;
        for(int i=0;i<rounds;i++) copy_destroy(TEST_CASE!=33,TEST_CASE>=35);
        printf("[probe] copy/destroy rounds=%d\n",rounds);
    } else return;
    pass();for(;;) asm volatile("nop");
}

void lab5_smp(void)
{
    int id=mycpuid();ok(id==0 || id==1);
    for(int i=0;i<N_MMAP/2;i++) node_addresses[id][i]=(uint64)mmap_region_alloc();
    __atomic_store_n(&ready[id],1,__ATOMIC_RELEASE);
    while(!__atomic_load_n(&ready[1-id],__ATOMIC_ACQUIRE));
    if(id==0) {
        ok(lab5_free_nodes()==0);
        for(int h=0;h<2;h++) for(int i=0;i<N_MMAP/2;i++)
            for(int hh=0;hh<=h;hh++) for(int j=0;j<(hh==h?i:N_MMAP/2);j++)
                ok(node_addresses[h][i]!=node_addresses[hh][j]);
        printf("[probe] two harts allocated 256 unique nodes\n");
        __atomic_store_n(&finished[0],1,__ATOMIC_RELEASE);
    }
    while(!__atomic_load_n(&finished[0],__ATOMIC_ACQUIRE));
    for(int i=0;i<N_MMAP/2;i++) mmap_region_free((mmap_region_t*)node_addresses[id][i]);
    if(id==1) __atomic_store_n(&finished[1],1,__ATOMIC_RELEASE);
    else {
        while(!__atomic_load_n(&finished[1],__ATOMIC_ACQUIRE));
        ok(lab5_free_nodes()==N_MMAP);printf("[probe] two-hart depot count restored\n");pass();
    }
    for(;;) asm volatile("nop");
}
