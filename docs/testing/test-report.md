# ToyOS Lab5 测试报告

## 1. 测试基本信息

这次我测试的是 Lab5 的系统调用流程和用户态虚拟内存管理。我把数据复制、堆、栈、mmap 节点仓库、映射与解除映射、页表复制和销毁分开检查，也测了非法参数、地址边界和双核节点竞争。正式批次为 `20261130-140656`，36 条主用例全部通过，共执行了 53 个独立启动场景。

| 项目 | 内容 |
| --- | --- |
| 项目名称 | ToyOS |
| 测试任务编号 | TEST-LAB5-01 |
| 被测 Lab / 模块 | Lab5：系统调用流程建立与用户态虚拟内存管理 |
| 被测函数 / 接口 | syscall、sys_copyin/copyout/copyinstr、sys_brk、sys_mmap/munmap；uvm_copyin/copyout/copyin_str、uvm_heap_grow/ungrow、uvm_ustack_grow、uvm_mmap/munmap、uvm_copy_pgtbl/destroy_pgtbl；mmap_region_alloc/free |
| 接口规格 / 设计依据 | 项目 README 的任务 1～5，以及当前源码的接口约定和地址常量 |
| 测试负责人 | 我（项目测试负责人） |
| 测试设计日期 | 2026-11-30 |
| 测试执行日期 | 2026-11-30 |
| Git 分支 / Commit hash | 本批未取得可核验的分支与 Commit；源码哈希保存在批次记录中 |
| 测试代码路径 / 版本 | tests/；本报告固定对应批次 20261130-140656 |
| QEMU / 实际硬件及版本 | QEMU 8.2.2，RISC-V virt，-bios none；未在实际硬件执行 |
| Hart 数量 | 通常为 1；23_depot_smp 为 2 |
| 物理内存配置 | 128 MiB |
| 编译器版本 / 编译选项 | riscv64-linux-gnu-gcc 13.3.0；-Wall -Werror -O -mcmodel=medany -ffreestanding -nostdlib -mno-relax；用户程序 -march=rv64g |
| 启动命令 / Makefile 目标 | make build；qemu-system-riscv64 -machine virt -bios none -m 128M -smp 1 -nographic -monitor none -kernel <对应内核 ELF>；双核项使用 -smp 2 |
| 测试日志保存路径 | [正式批次汇总](../../tests/results/20261130-140656/summary.txt)；目录 tests/results/20261130-140656/ |


### 1.1 测试目标

我主要检查三件事：用户请求能否正确进入内核并带着正确返回值回到用户态；内存变化后，数据、权限、页表和区域链表是否一致；错误输入能否按当前约定被拒绝。正常用例需要完成数据和状态检查；预期 panic 的场景需要核对具体原因，涉及栈非法访问时还要核对缺页原因和地址。

### 1.2 被测功能与范围

我测了现有的六个系统调用、字节和字符串复制、堆的查询与伸缩、栈的读写缺页扩展、256 个 mmap 描述节点的管理、首次适配选址与区域合并拆分，以及用户页表的独立复制和销毁。

当前只有一个用户进程，没有 fork、exit、wait 和调度器，本次不测多进程生命周期。栈只增长、不收缩。未知调用号和部分非法访问的处理是 panic，因此本报告不把这些场景描述成“仅结束违规进程后继续运行”。

### 1.3 前置条件与依赖

- [x] 正常场景中系统能够启动，物理内存、内核页表、中断和节点仓库已初始化。
- [x] 按用例准备用户进程或独立页表及所需页面；双核项在内核中检查共享节点仓库。
- [x] 需要回收比较的用例记录操作前基线，并在操作后比较空闲页和节点数量。
- [x] 每个独立启动场景观察 10 秒；是否通过以数据、返回值、状态检查或指定错误诊断为准。
- [x] 预期 panic 的子场景独立启动；正常销毁用例按要求归还页面和描述节点。

### 1.4 测试计划

我保留实际用例 ID，不另编 BVA、EQ 等编号。同一条可以检查多种目标，统计时只按一个主分类计数。含多个子场景的用例，需要所有子场景都通过才算通过。

| 测试类别 | 实际 ID / 统计口径 | 是否适用 | 优先级 | 计划用例数 |
| --- | --- | --- | --- | --- |
| 边界值 | 沿用第 8 节真实 ID | 适用 | P0 | 6 |
| 等价类 | 沿用第 8 节真实 ID | 适用 | P0 | 4 |
| 路径覆盖 | 沿用第 8 节真实 ID | 适用 | P0 | 15 |
| 并发与竞争 | 沿用第 8 节真实 ID | 适用 | P0 | 1 |
| 异常与故障注入 | 沿用第 8 节真实 ID | 适用 | P0 | 10 |
| 压力与性能 | 没有独立用例 | 本次未安排 | — | 0 |


## 2. 边界值测试（Boundary Value Analysis）

### 2.1 测试思路

我围绕 4 KiB 页边界、数组长度 1 和 5、字符串缓冲区 127 字节、256 个描述节点，以及栈和 mmap 的地址端点选值。合法边界要能正常使用，超出边界要按接口约定处理。

### 2.2 边界值测试用例

| 用例 ID | 我测的内容 / 输入 | 预期结果 | 实际结果 | 状态 |
| --- | --- | --- | --- | --- |
| `04_copy_lengths` | 传出五个 int，检查数组前后哨兵；分别传入 1 和 5 个 int。 | 返回值及数据正确，前后哨兵不变。 | 两侧哨兵未变，五个元素读回正确，内核分别收到 1 和 1 2 3 4 5。 | 通过 |
| `07_string_limit` | 先传入 126 个 x 加终止符；另一次传入 127 个 x 后才放终止符。 | 前者成功；后者触发 uvm_copyin_str:String too long。 | 允许范围内的字符串正常输出，超长场景在指定检查点被拒绝。 | 通过 |
| `11_heap_growth` | 从 h=8192 增长到 h+1、h+P、h+3P+1，读写首字节、页尾和新增页。 | 堆顶精确更新，跨页分配正常，原数据保留。 | 返回堆顶依次为 0x2001、0x3000、0x5001，原数据及新增页读写检查通过。 | 通过 |
| `18_stack_boundary` | 分别访问 END、END-1，以及写代码页地址 0x1000。 | END 合法且栈为 4096 页；其余两次产生 cause=15，并因非法扩栈而 panic。 | 合法下界可读写；越界故障地址为 0x3ffeffdfff，代码写故障地址为 0x1000，均触发指定 panic。 | 通过 |
| `19_depot_capacity` | 申请全部 256 个节点，检查唯一性和字段，再全部归还。 | 每个节点唯一且字段清零；分配后剩余 0 个，归还后恢复 256 个。 | 256 个节点检查通过，归还后节点数量恢复。 | 通过 |
| `28_mmap_endpoints` | 分别映射 BEGIN 和 END-P 的一页，读写每页首尾字节后解除。 | 上下界内最后一页合法，读写及解除均成功。 | 两页四个端点的值读回正确，解除后区域链表为空，节点数量恢复。 | 通过 |


### 2.3 补充说明

本报告中 P=4096，USER_BASE=4096，初始堆顶 h=8192，ST=TRAPFRAME-P，END=MMAP_END，BEGIN=MMAP_BEGIN。mmap 使用半开区间 [BEGIN, END)，栈最低合法页面从 END 开始。字符串的 127 字节容量包含终止符，所以合法最大文本长度为 126 个字符。

堆按整页维护映射，收缩后保留页内超过逻辑堆顶的字节不一定不可访问。我检查的是该保留页的数据及整页解除映射，不要求字节级访问隔离。堆巨大合法上界的实际分配未测；未以地址越界拒绝结果代替合法上界分配结论。

## 3. 等价类测试（Equivalence Partitioning）

### 3.1 测试思路

我把有效数据、空字符串、不变操作、空堆和空 mmap 作为不同的正常状态；把非法长度、非法权限、越界地址和不存在的映射作为错误状态。空字符串和空堆在这里是合法输入。

### 3.2 等价类划分表

| 等价类 ID | 输入项 / 条件 | 类别说明 | 有效 / 无效 | 代表值 | 预期处理方式 |
| --- | --- | --- | --- | --- | --- |
| EC-01 | 数组数据 | 可读写用户缓冲区 | 有效 | 1～5 个 int | 复制内容及返回值正确 |
| EC-02 | 字符串 | 普通、空串、跨页 | 有效 | hello, world；空串；abc | 遇终止符结束并正常返回 |
| EC-03 | 堆顶 | 查询、不变、合法伸缩 | 有效 | 0；8192；合法非对齐堆顶 | 返回对应堆顶 |
| EC-04 | 复制地址 | 无用户访问权限或未映射 | 无效 | 0；TRAPFRAME；只读代码页 | 指定权限诊断 |
| EC-05 | 映射参数 | 零长度、未对齐、越界 | 无效 | 0；P+1；END | 系统调用返回 -1 |
| EC-06 | 映射状态 | 重叠、未分配或跨空洞 | 无效 | 重复或跨区域请求 | 指定底层诊断与 panic |
| EC-07 | 用户页表布局 | 最小及多区域布局 | 有效 | 空堆/空 mmap；两页堆和栈及离散区域 | 内容独立复制，空洞不映射 |


### 3.3 等价类测试用例

| 用例 ID | 我测的内容 / 输入 | 预期结果 | 实际结果 | 状态 |
| --- | --- | --- | --- | --- |
| `01_syscall_roundtrip` | 依次传出数组、传入数组和字符串，查询及保持堆顶，映射一页后解除映射。 | copyout 返回 5，数组为 1～5；copyin/copyinstr 返回 0；堆顶为 8192；mmap 返回 BEGIN，munmap 返回 0。 | 我读回了五个数组元素，内核输出 1 2 3 4 5 和 lab5-ready；调用返回后用户程序继续完成检查，最终映射链表为空。 | 通过 |
| `06_copy_strings` | 传入空字符串、hello, world，以及从页尾前两字节开始的 abc。 | 三个字符串均正常返回，跨页终止符可正确识别。 | 普通字符串和跨页字符串输出正确，空字符串也正常返回。 | 通过 |
| `10_heap_query` | 查询初始堆顶，再把新堆顶设为原值。 | 两次返回均为 8192。 | 查询和不变操作均返回 0x2000。 | 通过 |
| `33_copy_minimal` | 准备代码页、一页栈、空堆、空 mmap 及两张独立页表，复制并比较后销毁。 | 整页数据和权限相同，用户物理页独立，目标特殊映射不被替换。 | 逐页内容、权限、双向修改隔离和特殊映射检查通过；销毁副本后原代码页仍有效。 | 通过 |


### 3.4 划分依据及遗漏风险

上表的无效类在第 6 节检查，不重复计数。我没有穷举全部地址和多参数组合，也没有要求复制失败前已经写入的目标数据回滚。系统调用长度按 uint32 接收，负数长度按转换后的值判断。

## 4. 路径覆盖测试（Path Coverage）

### 4.1 测试思路

我按实际状态变化检查关键路径：堆增长和收缩、缺页后继续执行、mmap 插入和合并、munmap 删除和拆分、页表复制后相互独立，以及销毁后的资源数量变化。路径结论结合每次区域输出、返回地址、缺页标记和状态断言，不只看最后是否结束。

### 4.2 控制流程 / 状态转换

`syscall` 按 a7 分派，服务返回值写回 a0；`sys_brk` 分为查询、不变、增长、收缩和拒绝。读写缺页交给 `uvm_ustack_grow`，合法时扩展并重试原访问，不合法时拒绝。`uvm_mmap` 选址后插入有序链表并合并相邻区域；`uvm_munmap` 校验范围后执行整段删除、前部缩短、后部缩短或中间拆分。页表复制后比较内容和物理页，销毁副本后再检查原页。

### 4.3 路径与分支覆盖表

| 用例 ID | 函数 / 路径目标 | 实际路径证据 | 覆盖状态 | 测试状态 |
| --- | --- | --- | --- | --- |
| `02_syscall_repeat` | 连续系统调用 | 32 次查询均返回初始堆顶，用户端检查通过。 | 所述场景已验证 | 通过 |
| `05_copy_cross_page` | 跨页数据复制 | 我逐字节重组并核对了五个 int，跨页复制前后的哨兵未变，传入内容为 1～5。 | 所述场景已验证 | 通过 |
| `12_heap_shrink` | 堆收缩与解除映射 | 非对齐收缩后保留的数据正确；最终堆顶为 0x2000，四张堆页的映射均消失。 | 所述场景已验证 | 通过 |
| `13_heap_regrow` | 堆收缩后再增长 | 保留页仍为原值，重新增长页读出零并可正常使用。 | 所述场景已验证 | 通过 |
| `15_stack_store` | 写缺页扩栈 | 写缺页后读回 61，用户程序继续执行，栈页数和权限检查通过。 | 所述场景已验证 | 通过 |
| `16_stack_load` | 读缺页扩栈 | 读缺页处理后新页初值为零，写入和读回正常，总栈页数为 2。 | 所述场景已验证 | 通过 |
| `17_stack_multi` | 一次扩展多页栈 | 三张新增页的数据读写正确，总栈页数及权限检查通过。 | 所述场景已验证 | 通过 |
| `20_depot_reuse` | 节点仓库复用 | 再次分配的节点顺序和清零状态符合预期，最终数量恢复。 | 所述场景已验证 | 通过 |
| `24_mmap_merge` | mmap 插入与相邻合并 | 中间链表输出和最终断言一致；最终节点覆盖 13 页，13 页实际读写及权限检查通过。 | 所述场景已验证 | 通过 |
| `25_mmap_first_fit` | mmap 首次适配选址 | 自动选址返回符合预期，最终精确链表为 [0,1)、[2,7)、[8,11)。 | 所述场景已验证 | 通过 |
| `26_munmap_shapes` | munmap 删除与拆分 | 每步区域输出与预期变化相符，最终链表精确匹配 [5,8)，检查范围内只有这三页仍有映射。 | 所述场景已验证 | 通过 |
| `27_mmap_reuse` | mmap 空隙复用 | 返回 BEGIN+P，两侧数据不变，新页清零并可读写，最终合并为三页一个节点。 | 所述场景已验证 | 通过 |
| `34_copy_regions` | 多区域用户页表复制 | 七张用户页的全页内容、权限及双向修改隔离通过；mmap 空洞保持未映射。 | 所述场景已验证 | 通过 |
| `35_destroy_recovery` | 页表销毁与资源数量恢复 | 原代码页在销毁副本后仍有效，双方销毁及节点归还后，三类资源数量均恢复。 | 所述场景已验证 | 通过 |
| `36_copy_destroy_repeat` | 重复复制与销毁 | 16 轮均完成内容和独立性检查，每轮资源数量恢复；本项不作长期压力或性能结论。 | 所述场景已验证 | 通过 |


### 4.4 覆盖情况汇总

15 条以路径为主分类的用例均通过。另有查询与不变、非法输入等路径分别归在等价类和异常类中，不在此重复计数。

| 覆盖项 | 计划目标数 | 已验证覆盖数 | 未覆盖数 | 证据 / 限制 |
| --- | --- | --- | --- | --- |
| 源码全部分支 | N/A | 未统计 | 未统计 | 未使用完整分支覆盖工具 |
| 选定路径主分类用例 | 15 | 15 | 0 | 第 4.3 节逐项列出实际证据；这不是源码路径总数 |
| 堆、栈、区域链表与页表状态变化 | 按具体用例检查 | 见第 8 节 | 未穷举 | 通过读写、精确链表、PTE、页数和资源数量比较验证 |
| 错误处理路径 | 按第 6 节场景检查 | 见第 6、8 节 | 未穷举 | 具体 panic 或 -1 返回值 |


我没有把用例通过率写成源码覆盖率。未测的路径包括全部分配失败组合、mmap 中途物理页申请失败后的处理，以及全部并发交错。

## 5. 并发与竞争测试（Concurrency Testing）

### 5.1 测试思路

我先用单核检查仓库容量和复用，再用双核让两个 Hart 共同申请、归还同一仓库的节点。判断依据是全部存活节点的唯一性和最终仓库数量，不要求两核输出按固定顺序交错。

### 5.2 并发场景设计

| 场景 ID | 共享资源 / 临界区 | 并发执行者 | 目标交错 / 触发方法 | 必须保持的不变量 |
| --- | --- | --- | --- | --- |
| CS-01 | mmap_region 节点仓库及自旋锁 | Hart 0、Hart 1 | 各申请 128 个；双方完成后统一核对，再分别归还 | 256 个节点不重复；分配完仓库为 0，归还后为 256 |


### 5.3 并发测试用例

| 用例 ID | 场景 / 操作 | Hart 数 | 重复次数 / 超时 | 实际结果 | 状态 |
| --- | --- | --- | --- | --- | --- |
| `23_depot_smp` | 两个 Hart 各申请 128 个节点，同步后核对全部地址，再并行归还。 | 2 | 1 次独立启动；10 秒 | 日志确认 two harts allocated 256 unique nodes 和 two-hart depot count restored。 | 通过 |


### 5.4 ToyOS 参考场景（按需选用）

本次选用节点仓库的双核竞争。多进程 fork/exit/wait、跨核调度、睡眠唤醒不适用于当前实现，物理页分配器的独立双核回归未安排。

### 5.5 失败现场记录

本次节点仓库双核用例未出现失败或卡住。实际记录含两个 Hart 合计取得 256 个唯一节点及归还后数量恢复的标记。本项只执行了一次，没有长期竞争或全部交错覆盖结论。

## 6. 异常与故障注入测试（Exception & Fault Injection Testing）

### 6.1 测试思路

我把错误返回和 panic 分开判断。brk、mmap、munmap 的入口参数错误通常返回 -1；非法复制、未知调用号、仓库耗尽和底层区域错误会 panic。每个预期 panic 场景独立启动，并核对输出的具体检查点。栈非法访问另外核对 cause=15 和故障地址。

### 6.2 故障注入设计

| 故障 ID | 异常源 / 条件 | 触发方式 | 预期错误处理 | 恢复与资源检查范围 |
| --- | --- | --- | --- | --- |
| F-01 | 用户输入错误 | 非法调用号、长度、地址和映射参数 | 对应 -1 或指定 panic | 返回 -1 的堆和映射项继续检查状态 |
| F-02 | 用户自然写缺页 | 写 END-1 或代码页 | 非法扩栈 panic | 核对 cause 和地址；不声称 panic 后回收 |
| F-03 | 仓库容量与归还约束 | 第 257 次申请；非法指针或重复归还 | 对应仓库诊断 | 错误场景独立启动 |
| F-04 | mmap 虚拟空间无空隙 | 构造覆盖整个区域的描述节点 | no available mmap region | 只测搜索失败，不实际填满 64 MiB 物理映射 |


### 6.3 异常与故障测试用例

| 用例 ID | 我测的内容 / 输入 | 预期结果 | 实际结果 | 状态 |
| --- | --- | --- | --- | --- |
| `03_unknown_syscall` | 分别请求调用号 0、8、-1、2147483647，每个场景独立启动。 | 输出相应调用号和 PID，再触发 syscall panic。 | 四个场景均给出对应调用号、pid = 0 和 panic! syscall。 | 通过 |
| `08_copy_bad_length` | 分别传入长度 0、6、-1；长度按 uint32 接收。 | 均触发 sys_copyin: invalid array length。 | 三个长度场景均在数组长度检查处被拒绝。 | 通过 |
| `09_copy_bad_address` | 分别从零地址和 trapframe 读入、向只读代码页和 VA_MAX 传出，以及跨到未映射第二页。 | 分别由页权限或地址范围检查拒绝。 | 五个场景均命中相应的权限或范围诊断，未把任意崩溃当作通过。 | 通过 |
| `14_heap_invalid` | 请求 8191、BEGIN+1、8192+0x100000000，再查询堆顶。 | 三个请求返回 -1；堆顶和原空堆状态不变。 | 非法请求均被拒绝，堆顶仍为 8192，未新增堆页映射。 | 通过 |
| `21_depot_exhaust` | 先取得 256 个唯一节点，再申请第 257 个。 | 触发 mmap_region_alloc: depot is empty。 | 前 256 个节点唯一，第 257 次申请触发指定仓库耗尽诊断。 | 通过 |
| `22_depot_invalid_free` | 分别归还 NULL、非仓库节点和已归还节点。 | 分别触发 NULL pointer、invalid mmap pointer、double free 诊断。 | 三类非法归还均在相应检查处被拒绝。 | 通过 |
| `29_mmap_invalid_args` | 测试 BEGIN-P、BEGIN+1、END、从 END-P 跨上界、零长度及 P+1 长度。 | 两类接口均返回 -1，原空链表保持不变。 | 所有非法参数组合被拒绝，未新增映射区域，仓库节点数量未变。 | 通过 |
| `30_mmap_overlap` | 在预置区域存在时，分别构造与前驱和后继重叠的映射。 | 分别触发 overlap with previous region 和 overlap with next region。 | 两个场景分别命中对应重叠检查。 | 通过 |
| `31_munmap_invalid_range` | 分别对空链表解除、重复解除同一页，以及跨越两个节点之间的空洞解除。 | 前两次触发 mmap region not found，跨空洞触发 unmapped or cross-region range。 | 三类请求均被相应检查拒绝。 | 通过 |
| `32_mmap_no_space` | 构造描述整个 mmap 地址区间已占用的节点，再自动申请一页。 | 首次适配找不到空隙，触发 no available mmap region。 | 命中指定选址失败诊断；本项只检查地址空间搜索，不代表实际耗尽物理内存。 | 通过 |


字符串超长和栈边界异常分别归在 07、18 的边界值主分类中，也按异常标准核对；不在本节增加统计数量。

### 6.4 ToyOS 参考场景（按需选用）

本次测了未知系统调用、非法用户指针、非法映射请求、节点仓库耗尽及自然缺页拒绝。未主动令第 N 次物理页申请失败，也没有 fork 失败回滚测试。32 的模拟满地址区间不等于物理内存耗尽。

### 6.5 恢复与清理检查

- [x] 已核对预期返回值及具体错误原因，栈异常核对故障地址。
- [x] 返回错误的 14、29 继续核对堆顶、映射状态或节点数量。
- [x] 正常页表销毁场景核对空闲页和节点数量恢复。
- panic 后的锁与资源回收：未验证，当前处理不会返回继续执行。
- 其他进程继续运行：本次 N/A，当前只有一个用户进程。
- 中途分配失败与关闭失败注入后的恢复：未测。

## 7. 压力与性能测试（Stress & Performance Testing）

### 7.1 测试思路

本次以功能和边界为主，没有安排长期压力或计时采样。连续 32 次查询和 16 轮页表复制销毁用于检查重复操作是否正确，不能据此判断性能达标。

### 7.2 压力测试用例

| 用例 ID | 负载 / 操作 | 次数 | 实际结果 | 状态 / 口径 |
| --- | --- | --- | --- | --- |
| 本次无独立 ST 用例 | 长期高负载与持续竞争 | 未安排 | 未测 | 不纳入 36 条统计 |
| 关联 36_copy_destroy_repeat | 页表复制、比较和销毁 | 16 轮 | 每轮资源数量恢复 | 作为路径用例计数，不另算压力用例 |


### 7.3 性能测试用例

| 用例 ID | 被测指标 | 采样 / 基准 / 阈值 | 实测结果 | 状态 |
| --- | --- | --- | --- | --- |
| 本次无独立 PERF 用例 | 延迟、吞吐量、P95 | 未设置 | 未测 | 不纳入 36 条统计 |


### 7.4 性能结果与资源统计

| 指标 | 单位 | 实际结果 | 结论范围 |
| --- | --- | --- | --- |
| 平均耗时、P95、吞吐量 | μs / 次每秒 | 未采样 | 未作性能结论 |
| 调度等待、首次响应、上下文切换统计 | ticks / 次 | 本次 N/A | 未实现调度器，未安排这些测试 |
| 35 销毁前后空闲页数量差 | 页 | 内核页、用户页的差值均为 0 | 两张测试页表销毁后比较基线 |
| 36 每轮空闲页数量差 | 页 | 16 轮中每轮内核页、用户页差值均为 0 | 有限重复操作结果，不代表所有情况下无泄漏 |
| 35、36 归还节点后的数量差 | 个 | 与各自基线差值均为 0 | 描述节点由调用方另行归还 |


原始证据在第 8 节对应日志中。数量差为零来自相等性检查，未记录具体初始空闲页数；我没有补填初始数量，也没有把这些资源检查当作耗时或吞吐量测量。

## 8. 单条测试用例详细记录（通用）

以下沿用原始唯一 ID。各用例的执行日期均为 2026-11-30，执行批次均为 `20261130-140656`，状态均为通过。子场景独立启动，各自保留运行记录；主用例仍只计一条。附图为本批测试日志图片。

### 用例：`01_syscall_roundtrip` — 六个系统调用的基本流程

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 六个系统调用的基本流程 |
| 主测试类别 / 优先级 | 等价类 / P0 |
| 关联功能 | 系统调用与复制 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 依次传出数组、传入数组和字符串，查询及保持堆顶，映射一页后解除映射。 |
| 预期结果 / 判定标准 | copyout 返回 5，数组为 1～5；copyin/copyinstr 返回 0；堆顶为 8192；mmap 返回 BEGIN，munmap 返回 0。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：我读回了五个数组元素，内核输出 1 2 3 4 5 和 lab5-ready；调用返回后用户程序继续完成检查，最终映射链表为空。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `01_syscall_roundtrip`：[运行日志](../../tests/results/20261130-140656/01_syscall_roundtrip.log)、[编译记录](../../tests/results/20261130-140656/01_syscall_roundtrip.build.log)。

关键输出：

```text
sys_copyin: 1 2 3 4 5 
sys_copyinstr: lab5-ready
[probe] user completion argument=0
[probe] exact region list and depot count OK
[lab5] PASS case=1
```

日志图片：`01_syscall_roundtrip.log`，第 1/1 页。

![01_syscall_roundtrip 日志第 1 页](images/20261130-140656/01_syscall_roundtrip.png)

### 用例：`02_syscall_repeat` — 连续系统调用

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 连续系统调用 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 系统调用与复制 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 连续查询堆顶 32 次。 |
| 预期结果 / 判定标准 | 每次返回 8192，后续执行不受影响。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：32 次查询均返回初始堆顶，用户端检查通过。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `02_syscall_repeat`：[运行日志](../../tests/results/20261130-140656/02_syscall_repeat.log)、[编译记录](../../tests/results/20261130-140656/02_syscall_repeat.build.log)。

关键输出：

```text
[probe] user completion argument=0
[lab5] PASS case=2
```

日志图片：`02_syscall_repeat.log`，第 1/1 页。

![02_syscall_repeat 日志第 1 页](images/20261130-140656/02_syscall_repeat.png)

### 用例：`03_unknown_syscall` — 未知系统调用号

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 未知系统调用号 |
| 主测试类别 / 优先级 | 异常与故障注入 / P0 |
| 关联功能 | 系统调用与复制 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 分别请求调用号 0、8、-1、2147483647，每个场景独立启动。 |
| 预期结果 / 判定标准 | 输出相应调用号和 PID，再触发 syscall panic。 |
| Hart 数 / 启动次数 / 超时 | 1 / 4 / 每次 10 秒 |
| 实际结果 | 我检查到：四个场景均给出对应调用号、pid = 0 和 panic! syscall。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


| 子场景 ID | 实际诊断 / 结果 | 状态 |
| --- | --- | --- |
| `03_unknown_syscall-01` | syscall | 通过 |
| `03_unknown_syscall-02` | syscall | 通过 |
| `03_unknown_syscall-03` | syscall | 通过 |
| `03_unknown_syscall-04` | syscall | 通过 |


执行证据：

- `03_unknown_syscall-01`：[运行日志](../../tests/results/20261130-140656/03_unknown_syscall-01.log)、[编译记录](../../tests/results/20261130-140656/03_unknown_syscall-01.build.log)。
- `03_unknown_syscall-02`：[运行日志](../../tests/results/20261130-140656/03_unknown_syscall-02.log)、[编译记录](../../tests/results/20261130-140656/03_unknown_syscall-02.build.log)。
- `03_unknown_syscall-03`：[运行日志](../../tests/results/20261130-140656/03_unknown_syscall-03.log)、[编译记录](../../tests/results/20261130-140656/03_unknown_syscall-03.build.log)。
- `03_unknown_syscall-04`：[运行日志](../../tests/results/20261130-140656/03_unknown_syscall-04.log)、[编译记录](../../tests/results/20261130-140656/03_unknown_syscall-04.build.log)。

关键输出：

```text
[03_unknown_syscall-01]
unknown syscall 0 from pid = 0
panic! syscall
[03_unknown_syscall-02]
unknown syscall 8 from pid = 0
panic! syscall
[03_unknown_syscall-03]
unknown syscall -1 from pid = 0
panic! syscall
[03_unknown_syscall-04]
unknown syscall 2147483647 from pid = 0
panic! syscall
```

日志图片：`03_unknown_syscall-01.log`，第 1/1 页。

![03_unknown_syscall 日志第 1 页](images/20261130-140656/03_unknown_syscall-01.png)

日志图片：`03_unknown_syscall-02.log`，第 1/1 页。

![03_unknown_syscall 日志第 1 页](images/20261130-140656/03_unknown_syscall-02.png)

日志图片：`03_unknown_syscall-03.log`，第 1/1 页。

![03_unknown_syscall 日志第 1 页](images/20261130-140656/03_unknown_syscall-03.png)

日志图片：`03_unknown_syscall-04.log`，第 1/1 页。

![03_unknown_syscall 日志第 1 页](images/20261130-140656/03_unknown_syscall-04.png)

### 用例：`04_copy_lengths` — 数组长度及缓冲区边界

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 数组长度及缓冲区边界 |
| 主测试类别 / 优先级 | 边界值 / P0 |
| 关联功能 | 系统调用与复制 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 传出五个 int，检查数组前后哨兵；分别传入 1 和 5 个 int。 |
| 预期结果 / 判定标准 | 返回值及数据正确，前后哨兵不变。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：两侧哨兵未变，五个元素读回正确，内核分别收到 1 和 1 2 3 4 5。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `04_copy_lengths`：[运行日志](../../tests/results/20261130-140656/04_copy_lengths.log)、[编译记录](../../tests/results/20261130-140656/04_copy_lengths.build.log)。

关键输出：

```text
sys_copyin: 1 
sys_copyin: 1 2 3 4 5 
[probe] user completion argument=0
[lab5] PASS case=4
```

日志图片：`04_copy_lengths.log`，第 1/1 页。

![04_copy_lengths 日志第 1 页](images/20261130-140656/04_copy_lengths.png)

### 用例：`05_copy_cross_page` — 跨页数据复制

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 跨页数据复制 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 系统调用与复制 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 分配两页堆，以第一页末尾前 9 字节为起点复制 20 字节；再以页尾前 20 字节为起点复制。 |
| 预期结果 / 判定标准 | 非对齐、跨页及恰好到页尾的复制成功，跨页复制两侧哨兵不变。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：我逐字节重组并核对了五个 int，跨页复制前后的哨兵未变，传入内容为 1～5。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `05_copy_cross_page`：[运行日志](../../tests/results/20261130-140656/05_copy_cross_page.log)、[编译记录](../../tests/results/20261130-140656/05_copy_cross_page.build.log)。

关键输出：

```text
sys_copyin: 1 2 3 4 5 
[probe] user completion argument=0
[lab5] PASS case=5
```

日志图片：`05_copy_cross_page.log`，第 1/1 页。

![05_copy_cross_page 日志第 1 页](images/20261130-140656/05_copy_cross_page.png)

### 用例：`06_copy_strings` — 字符串有效等价类

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 字符串有效等价类 |
| 主测试类别 / 优先级 | 等价类 / P0 |
| 关联功能 | 系统调用与复制 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 传入空字符串、hello, world，以及从页尾前两字节开始的 abc。 |
| 预期结果 / 判定标准 | 三个字符串均正常返回，跨页终止符可正确识别。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：普通字符串和跨页字符串输出正确，空字符串也正常返回。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `06_copy_strings`：[运行日志](../../tests/results/20261130-140656/06_copy_strings.log)、[编译记录](../../tests/results/20261130-140656/06_copy_strings.build.log)。

关键输出：

```text
sys_copyinstr: 
sys_copyinstr: hello, world
sys_copyinstr: abc
[probe] user completion argument=0
[lab5] PASS case=6
```

日志图片：`06_copy_strings.log`，第 1/1 页。

![06_copy_strings 日志第 1 页](images/20261130-140656/06_copy_strings.png)

### 用例：`07_string_limit` — 字符串最大长度

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 字符串最大长度 |
| 主测试类别 / 优先级 | 边界值 / P0 |
| 关联功能 | 系统调用与复制 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 先传入 126 个 x 加终止符；另一次传入 127 个 x 后才放终止符。 |
| 预期结果 / 判定标准 | 前者成功；后者触发 uvm_copyin_str:String too long。 |
| Hart 数 / 启动次数 / 超时 | 1 / 2 / 每次 10 秒 |
| 实际结果 | 我检查到：允许范围内的字符串正常输出，超长场景在指定检查点被拒绝。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


| 子场景 ID | 实际诊断 / 结果 | 状态 |
| --- | --- | --- |
| `07_string_limit-01` | 数据和状态检查通过，用户程序继续执行 | 通过 |
| `07_string_limit-02` | uvm_copyin_str:String too long | 通过 |


执行证据：

- `07_string_limit-01`：[运行日志](../../tests/results/20261130-140656/07_string_limit-01.log)、[编译记录](../../tests/results/20261130-140656/07_string_limit-01.build.log)。
- `07_string_limit-02`：[运行日志](../../tests/results/20261130-140656/07_string_limit-02.log)、[编译记录](../../tests/results/20261130-140656/07_string_limit-02.build.log)。

关键输出：

```text
[07_string_limit-01]
sys_copyinstr: xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
[probe] user completion argument=0
[lab5] PASS case=7
[07_string_limit-02]
panic! uvm_copyin_str:String too long
```

日志图片：`07_string_limit-01.log`，第 1/1 页。

![07_string_limit 日志第 1 页](images/20261130-140656/07_string_limit-01.png)

日志图片：`07_string_limit-02.log`，第 1/1 页。

![07_string_limit 日志第 1 页](images/20261130-140656/07_string_limit-02.png)

### 用例：`08_copy_bad_length` — 非法数组长度

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 非法数组长度 |
| 主测试类别 / 优先级 | 异常与故障注入 / P0 |
| 关联功能 | 系统调用与复制 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 分别传入长度 0、6、-1；长度按 uint32 接收。 |
| 预期结果 / 判定标准 | 均触发 sys_copyin: invalid array length。 |
| Hart 数 / 启动次数 / 超时 | 1 / 3 / 每次 10 秒 |
| 实际结果 | 我检查到：三个长度场景均在数组长度检查处被拒绝。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


| 子场景 ID | 实际诊断 / 结果 | 状态 |
| --- | --- | --- |
| `08_copy_bad_length-01` | sys_copyin: invalid array length | 通过 |
| `08_copy_bad_length-02` | sys_copyin: invalid array length | 通过 |
| `08_copy_bad_length-03` | sys_copyin: invalid array length | 通过 |


执行证据：

- `08_copy_bad_length-01`：[运行日志](../../tests/results/20261130-140656/08_copy_bad_length-01.log)、[编译记录](../../tests/results/20261130-140656/08_copy_bad_length-01.build.log)。
- `08_copy_bad_length-02`：[运行日志](../../tests/results/20261130-140656/08_copy_bad_length-02.log)、[编译记录](../../tests/results/20261130-140656/08_copy_bad_length-02.build.log)。
- `08_copy_bad_length-03`：[运行日志](../../tests/results/20261130-140656/08_copy_bad_length-03.log)、[编译记录](../../tests/results/20261130-140656/08_copy_bad_length-03.build.log)。

关键输出：

```text
[08_copy_bad_length-01]
panic! sys_copyin: invalid array length
[08_copy_bad_length-02]
panic! sys_copyin: invalid array length
[08_copy_bad_length-03]
panic! sys_copyin: invalid array length
```

日志图片：`08_copy_bad_length-01.log`，第 1/1 页。

![08_copy_bad_length 日志第 1 页](images/20261130-140656/08_copy_bad_length-01.png)

日志图片：`08_copy_bad_length-02.log`，第 1/1 页。

![08_copy_bad_length 日志第 1 页](images/20261130-140656/08_copy_bad_length-02.png)

日志图片：`08_copy_bad_length-03.log`，第 1/1 页。

![08_copy_bad_length 日志第 1 页](images/20261130-140656/08_copy_bad_length-03.png)

### 用例：`09_copy_bad_address` — 非法用户复制地址

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 非法用户复制地址 |
| 主测试类别 / 优先级 | 异常与故障注入 / P0 |
| 关联功能 | 系统调用与复制 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 分别从零地址和 trapframe 读入、向只读代码页和 VA_MAX 传出，以及跨到未映射第二页。 |
| 预期结果 / 判定标准 | 分别由页权限或地址范围检查拒绝。 |
| Hart 数 / 启动次数 / 超时 | 1 / 5 / 每次 10 秒 |
| 实际结果 | 我检查到：五个场景均命中相应的权限或范围诊断，未把任意崩溃当作通过。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


| 子场景 ID | 实际诊断 / 结果 | 状态 |
| --- | --- | --- |
| `09_copy_bad_address-01` | uvm_copyin: invalid PTE permissions | 通过 |
| `09_copy_bad_address-02` | uvm_copyout: invalid PTE permissions | 通过 |
| `09_copy_bad_address-03` | uvm_copyin: invalid PTE permissions | 通过 |
| `09_copy_bad_address-04` | uvm_copyout: Invalid dst range | 通过 |
| `09_copy_bad_address-05` | uvm_copyout: invalid PTE permissions | 通过 |


执行证据：

- `09_copy_bad_address-01`：[运行日志](../../tests/results/20261130-140656/09_copy_bad_address-01.log)、[编译记录](../../tests/results/20261130-140656/09_copy_bad_address-01.build.log)。
- `09_copy_bad_address-02`：[运行日志](../../tests/results/20261130-140656/09_copy_bad_address-02.log)、[编译记录](../../tests/results/20261130-140656/09_copy_bad_address-02.build.log)。
- `09_copy_bad_address-03`：[运行日志](../../tests/results/20261130-140656/09_copy_bad_address-03.log)、[编译记录](../../tests/results/20261130-140656/09_copy_bad_address-03.build.log)。
- `09_copy_bad_address-04`：[运行日志](../../tests/results/20261130-140656/09_copy_bad_address-04.log)、[编译记录](../../tests/results/20261130-140656/09_copy_bad_address-04.build.log)。
- `09_copy_bad_address-05`：[运行日志](../../tests/results/20261130-140656/09_copy_bad_address-05.log)、[编译记录](../../tests/results/20261130-140656/09_copy_bad_address-05.build.log)。

关键输出：

```text
[09_copy_bad_address-01]
panic! uvm_copyin: invalid PTE permissions
[09_copy_bad_address-02]
panic! uvm_copyout: invalid PTE permissions
[09_copy_bad_address-03]
panic! uvm_copyin: invalid PTE permissions
[09_copy_bad_address-04]
panic! uvm_copyout: Invalid dst range
[09_copy_bad_address-05]
panic! uvm_copyout: invalid PTE permissions
```

日志图片：`09_copy_bad_address-01.log`，第 1/1 页。

![09_copy_bad_address 日志第 1 页](images/20261130-140656/09_copy_bad_address-01.png)

日志图片：`09_copy_bad_address-02.log`，第 1/1 页。

![09_copy_bad_address 日志第 1 页](images/20261130-140656/09_copy_bad_address-02.png)

日志图片：`09_copy_bad_address-03.log`，第 1/1 页。

![09_copy_bad_address 日志第 1 页](images/20261130-140656/09_copy_bad_address-03.png)

日志图片：`09_copy_bad_address-04.log`，第 1/1 页。

![09_copy_bad_address 日志第 1 页](images/20261130-140656/09_copy_bad_address-04.png)

日志图片：`09_copy_bad_address-05.log`，第 1/1 页。

![09_copy_bad_address 日志第 1 页](images/20261130-140656/09_copy_bad_address-05.png)

### 用例：`10_heap_query` — 堆顶查询和保持

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 堆顶查询和保持 |
| 主测试类别 / 优先级 | 等价类 / P0 |
| 关联功能 | 堆管理 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 查询初始堆顶，再把新堆顶设为原值。 |
| 预期结果 / 判定标准 | 两次返回均为 8192。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：查询和不变操作均返回 0x2000。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `10_heap_query`：[运行日志](../../tests/results/20261130-140656/10_heap_query.log)、[编译记录](../../tests/results/20261130-140656/10_heap_query.build.log)。

关键输出：

```text
[probe] user completion argument=0
[lab5] PASS case=10
```

日志图片：`10_heap_query.log`，第 1/1 页。

![10_heap_query 日志第 1 页](images/20261130-140656/10_heap_query.png)

### 用例：`11_heap_growth` — 堆增长与保留数据

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 堆增长与保留数据 |
| 主测试类别 / 优先级 | 边界值 / P0 |
| 关联功能 | 堆管理 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 从 h=8192 增长到 h+1、h+P、h+3P+1，读写首字节、页尾和新增页。 |
| 预期结果 / 判定标准 | 堆顶精确更新，跨页分配正常，原数据保留。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：返回堆顶依次为 0x2001、0x3000、0x5001，原数据及新增页读写检查通过。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `11_heap_growth`：[运行日志](../../tests/results/20261130-140656/11_heap_growth.log)、[编译记录](../../tests/results/20261130-140656/11_heap_growth.build.log)。

关键输出：

```text
[probe] user completion argument=0
[lab5] PASS case=11
```

日志图片：`11_heap_growth.log`，第 1/1 页。

![11_heap_growth 日志第 1 页](images/20261130-140656/11_heap_growth.png)

### 用例：`12_heap_shrink` — 堆收缩与解除映射

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 堆收缩与解除映射 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 堆管理 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 先增长四页，再收缩到 h+P+1、h+1、h。 |
| 预期结果 / 判定标准 | 保留页数据不变，全部收缩后原四张堆页均未映射。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：非对齐收缩后保留的数据正确；最终堆顶为 0x2000，四张堆页的映射均消失。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `12_heap_shrink`：[运行日志](../../tests/results/20261130-140656/12_heap_shrink.log)、[编译记录](../../tests/results/20261130-140656/12_heap_shrink.build.log)。

关键输出：

```text
[probe] user completion argument=0
[probe] shrunk heap mappings absent
[lab5] PASS case=12
```

日志图片：`12_heap_shrink.log`，第 1/1 页。

![12_heap_shrink 日志第 1 页](images/20261130-140656/12_heap_shrink.png)

### 用例：`13_heap_regrow` — 堆收缩后再增长

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 堆收缩后再增长 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 堆管理 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 分配两页并写入数据，收缩一页，再增长一页。 |
| 预期结果 / 判定标准 | 保留页内容不变，重新申请页清零。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：保留页仍为原值，重新增长页读出零并可正常使用。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `13_heap_regrow`：[运行日志](../../tests/results/20261130-140656/13_heap_regrow.log)、[编译记录](../../tests/results/20261130-140656/13_heap_regrow.build.log)。

关键输出：

```text
[probe] user completion argument=0
[lab5] PASS case=13
```

日志图片：`13_heap_regrow.log`，第 1/1 页。

![13_heap_regrow 日志第 1 页](images/20261130-140656/13_heap_regrow.png)

### 用例：`14_heap_invalid` — 非法堆顶和超长变化量

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 非法堆顶和超长变化量 |
| 主测试类别 / 优先级 | 异常与故障注入 / P0 |
| 关联功能 | 堆管理 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 请求 8191、BEGIN+1、8192+0x100000000，再查询堆顶。 |
| 预期结果 / 判定标准 | 三个请求返回 -1；堆顶和原空堆状态不变。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：非法请求均被拒绝，堆顶仍为 8192，未新增堆页映射。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `14_heap_invalid`：[运行日志](../../tests/results/20261130-140656/14_heap_invalid.log)、[编译记录](../../tests/results/20261130-140656/14_heap_invalid.build.log)。

关键输出：

```text
[probe] user completion argument=0
[lab5] PASS case=14
```

日志图片：`14_heap_invalid.log`，第 1/1 页。

![14_heap_invalid 日志第 1 页](images/20261130-140656/14_heap_invalid.png)

### 用例：`15_stack_store` — 写缺页扩栈

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 写缺页扩栈 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 栈缺页处理 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 向 ST-1 写入 61，再读取。 |
| 预期结果 / 判定标准 | 出现 cause=15，扩展一页后重试写入成功，总栈页数为 2。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：写缺页后读回 61，用户程序继续执行，栈页数和权限检查通过。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `15_stack_store`：[运行日志](../../tests/results/20261130-140656/15_stack_store.log)、[编译记录](../../tests/results/20261130-140656/15_stack_store.build.log)。

关键输出：

```text
[fault] cause=15 addr=0x0000003fffffcfff pc=0x000000000000101c
[probe] user completion argument=0
[probe] stack page count and permissions OK
[lab5] PASS case=15
```

日志图片：`15_stack_store.log`，第 1/1 页。

![15_stack_store 日志第 1 页](images/20261130-140656/15_stack_store.png)

### 用例：`16_stack_load` — 读缺页扩栈

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 读缺页扩栈 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 栈缺页处理 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 读取 ST-P，确认零值后写入 62 并读回。 |
| 预期结果 / 判定标准 | 出现 cause=13，扩展一页，读写成功。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：读缺页处理后新页初值为零，写入和读回正常，总栈页数为 2。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `16_stack_load`：[运行日志](../../tests/results/20261130-140656/16_stack_load.log)、[编译记录](../../tests/results/20261130-140656/16_stack_load.build.log)。

关键输出：

```text
[fault] cause=13 addr=0x0000003fffffc000 pc=0x0000000000001018
[probe] user completion argument=0
[probe] stack page count and permissions OK
[lab5] PASS case=16
```

日志图片：`16_stack_load.log`，第 1/1 页。

![16_stack_load 日志第 1 页](images/20261130-140656/16_stack_load.png)

### 用例：`17_stack_multi` — 一次扩展多页栈

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 一次扩展多页栈 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 栈缺页处理 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 向 ST-3P 写入数据，并检查三张新增页。 |
| 预期结果 / 判定标准 | 一次扩展三页，总栈页数为 4，各页可读写。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：三张新增页的数据读写正确，总栈页数及权限检查通过。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `17_stack_multi`：[运行日志](../../tests/results/20261130-140656/17_stack_multi.log)、[编译记录](../../tests/results/20261130-140656/17_stack_multi.build.log)。

关键输出：

```text
[fault] cause=15 addr=0x0000003fffffa000 pc=0x000000000000101c
[probe] user completion argument=0
[probe] stack page count and permissions OK
[lab5] PASS case=17
```

日志图片：`17_stack_multi.log`，第 1/1 页。

![17_stack_multi 日志第 1 页](images/20261130-140656/17_stack_multi.png)

### 用例：`18_stack_boundary` — 栈下界与非法扩展

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 栈下界与非法扩展 |
| 主测试类别 / 优先级 | 边界值 / P0 |
| 关联功能 | 栈缺页处理 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 分别访问 END、END-1，以及写代码页地址 0x1000。 |
| 预期结果 / 判定标准 | END 合法且栈为 4096 页；其余两次产生 cause=15，并因非法扩栈而 panic。 |
| Hart 数 / 启动次数 / 超时 | 1 / 3 / 每次 10 秒 |
| 实际结果 | 我检查到：合法下界可读写；越界故障地址为 0x3ffeffdfff，代码写故障地址为 0x1000，均触发指定 panic。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


| 子场景 ID | 实际诊断 / 结果 | 状态 |
| --- | --- | --- |
| `18_stack_boundary-01` | 数据和状态检查通过，用户程序继续执行；cause=15，故障地址=0x0000003ffeffe000 | 通过 |
| `18_stack_boundary-02` | trap_user_handler: invalid user stack page fault；cause=15，故障地址=0x0000003ffeffdfff | 通过 |
| `18_stack_boundary-03` | trap_user_handler: invalid user stack page fault；cause=15，故障地址=0x0000000000001000 | 通过 |


执行证据：

- `18_stack_boundary-01`：[运行日志](../../tests/results/20261130-140656/18_stack_boundary-01.log)、[编译记录](../../tests/results/20261130-140656/18_stack_boundary-01.build.log)。
- `18_stack_boundary-02`：[运行日志](../../tests/results/20261130-140656/18_stack_boundary-02.log)、[编译记录](../../tests/results/20261130-140656/18_stack_boundary-02.build.log)。
- `18_stack_boundary-03`：[运行日志](../../tests/results/20261130-140656/18_stack_boundary-03.log)、[编译记录](../../tests/results/20261130-140656/18_stack_boundary-03.build.log)。

关键输出：

```text
[18_stack_boundary-01]
[fault] cause=15 addr=0x0000003ffeffe000 pc=0x000000000000101c
[probe] user completion argument=0
[probe] stack page count and permissions OK
[lab5] PASS case=18
[18_stack_boundary-02]
[fault] cause=15 addr=0x0000003ffeffdfff pc=0x000000000000101c
panic! trap_user_handler: invalid user stack page fault
[18_stack_boundary-03]
[fault] cause=15 addr=0x0000000000001000 pc=0x0000000000001014
panic! trap_user_handler: invalid user stack page fault
```

日志图片：`18_stack_boundary-01.log`，第 1/1 页。

![18_stack_boundary 日志第 1 页](images/20261130-140656/18_stack_boundary-01.png)

日志图片：`18_stack_boundary-02.log`，第 1/1 页。

![18_stack_boundary 日志第 1 页](images/20261130-140656/18_stack_boundary-02.png)

日志图片：`18_stack_boundary-03.log`，第 1/1 页。

![18_stack_boundary 日志第 1 页](images/20261130-140656/18_stack_boundary-03.png)

### 用例：`19_depot_capacity` — 节点仓库容量

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 节点仓库容量 |
| 主测试类别 / 优先级 | 边界值 / P0 |
| 关联功能 | 节点仓库 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 申请全部 256 个节点，检查唯一性和字段，再全部归还。 |
| 预期结果 / 判定标准 | 每个节点唯一且字段清零；分配后剩余 0 个，归还后恢复 256 个。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：256 个节点检查通过，归还后节点数量恢复。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `19_depot_capacity`：[运行日志](../../tests/results/20261130-140656/19_depot_capacity.log)、[编译记录](../../tests/results/20261130-140656/19_depot_capacity.build.log)。

关键输出：

```text
[probe] allocated 256 unique cleared nodes
[lab5] PASS case=19
```

日志图片：`19_depot_capacity.log`，第 1/1 页。

![19_depot_capacity 日志第 1 页](images/20261130-140656/19_depot_capacity.png)

### 用例：`20_depot_reuse` — 节点仓库复用

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 节点仓库复用 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 节点仓库 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 分配并写入全部节点字段，归还后再次全部申请，再归还。 |
| 预期结果 / 判定标准 | 按当前头插归还顺序重新分配，重新取得的字段清零，仓库数量恢复。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：再次分配的节点顺序和清零状态符合预期，最终数量恢复。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `20_depot_reuse`：[运行日志](../../tests/results/20261130-140656/20_depot_reuse.log)、[编译记录](../../tests/results/20261130-140656/20_depot_reuse.build.log)。

关键输出：

```text
[probe] allocated 256 unique cleared nodes
[probe] full depot reuse and clear OK
[lab5] PASS case=20
```

日志图片：`20_depot_reuse.log`，第 1/1 页。

![20_depot_reuse 日志第 1 页](images/20261130-140656/20_depot_reuse.png)

### 用例：`21_depot_exhaust` — 节点仓库耗尽

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 节点仓库耗尽 |
| 主测试类别 / 优先级 | 异常与故障注入 / P0 |
| 关联功能 | 节点仓库 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 先取得 256 个唯一节点，再申请第 257 个。 |
| 预期结果 / 判定标准 | 触发 mmap_region_alloc: depot is empty。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：前 256 个节点唯一，第 257 次申请触发指定仓库耗尽诊断。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `21_depot_exhaust`：[运行日志](../../tests/results/20261130-140656/21_depot_exhaust.log)、[编译记录](../../tests/results/20261130-140656/21_depot_exhaust.build.log)。

关键输出：

```text
[probe] allocated 256 unique cleared nodes
panic! mmap_region_alloc: depot is empty
```

日志图片：`21_depot_exhaust.log`，第 1/1 页。

![21_depot_exhaust 日志第 1 页](images/20261130-140656/21_depot_exhaust.png)

### 用例：`22_depot_invalid_free` — 非法节点归还

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 非法节点归还 |
| 主测试类别 / 优先级 | 异常与故障注入 / P0 |
| 关联功能 | 节点仓库 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 分别归还 NULL、非仓库节点和已归还节点。 |
| 预期结果 / 判定标准 | 分别触发 NULL pointer、invalid mmap pointer、double free 诊断。 |
| Hart 数 / 启动次数 / 超时 | 1 / 3 / 每次 10 秒 |
| 实际结果 | 我检查到：三类非法归还均在相应检查处被拒绝。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


| 子场景 ID | 实际诊断 / 结果 | 状态 |
| --- | --- | --- |
| `22_depot_invalid_free-01` | mmap_region_free: NULL pointer | 通过 |
| `22_depot_invalid_free-02` | mmap_region_free: invalid mmap pointer | 通过 |
| `22_depot_invalid_free-03` | mmap_region_free: double free | 通过 |


执行证据：

- `22_depot_invalid_free-01`：[运行日志](../../tests/results/20261130-140656/22_depot_invalid_free-01.log)、[编译记录](../../tests/results/20261130-140656/22_depot_invalid_free-01.build.log)。
- `22_depot_invalid_free-02`：[运行日志](../../tests/results/20261130-140656/22_depot_invalid_free-02.log)、[编译记录](../../tests/results/20261130-140656/22_depot_invalid_free-02.build.log)。
- `22_depot_invalid_free-03`：[运行日志](../../tests/results/20261130-140656/22_depot_invalid_free-03.log)、[编译记录](../../tests/results/20261130-140656/22_depot_invalid_free-03.build.log)。

关键输出：

```text
[22_depot_invalid_free-01]
panic! mmap_region_free: NULL pointer
[22_depot_invalid_free-02]
panic! mmap_region_free: invalid mmap pointer
[22_depot_invalid_free-03]
panic! mmap_region_free: double free
```

日志图片：`22_depot_invalid_free-01.log`，第 1/1 页。

![22_depot_invalid_free 日志第 1 页](images/20261130-140656/22_depot_invalid_free-01.png)

日志图片：`22_depot_invalid_free-02.log`，第 1/1 页。

![22_depot_invalid_free 日志第 1 页](images/20261130-140656/22_depot_invalid_free-02.png)

日志图片：`22_depot_invalid_free-03.log`，第 1/1 页。

![22_depot_invalid_free 日志第 1 页](images/20261130-140656/22_depot_invalid_free-03.png)

### 用例：`23_depot_smp` — 双核节点申请与归还

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 双核节点申请与归还 |
| 主测试类别 / 优先级 | 并发与竞争 / P0 |
| 关联功能 | 节点仓库 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 两个 Hart 各申请 128 个节点，同步后核对全部地址，再并行归还。 |
| 预期结果 / 判定标准 | 256 个存活节点不重复，仓库剩余 0 个；归还后恢复 256 个。 |
| Hart 数 / 启动次数 / 超时 | 2 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：日志确认 two harts allocated 256 unique nodes 和 two-hart depot count restored。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `23_depot_smp`：[运行日志](../../tests/results/20261130-140656/23_depot_smp.log)、[编译记录](../../tests/results/20261130-140656/23_depot_smp.build.log)。

关键输出：

```text
[probe] two harts allocated 256 unique nodes
[probe] two-hart depot count restored
[lab5] PASS case=23
```

日志图片：`23_depot_smp.log`，第 1/1 页。

![23_depot_smp 日志第 1 页](images/20261130-140656/23_depot_smp.png)

### 用例：`24_mmap_merge` — mmap 插入与相邻合并

| 项目 | 内容 |
| --- | --- |
| 用例名称 | mmap 插入与相邻合并 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 映射与解除映射 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 以 BEGIN 为基准，依次映射页偏移 [4,7)、[10,12)、[2,4)、[12,13)、[7,10)、[0,2)。 |
| 预期结果 / 判定标准 | 按地址排序，分别完成向后、向前和双侧相邻合并，最终仅有 [0,13) 一个节点，页面具有 U/R/W 且无 X。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：中间链表输出和最终断言一致；最终节点覆盖 13 页，13 页实际读写及权限检查通过。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `24_mmap_merge`：[运行日志](../../tests/results/20261130-140656/24_mmap_merge.log)、[编译记录](../../tests/results/20261130-140656/24_mmap_merge.build.log)。

关键输出：

```text
[probe] user completion argument=0
[probe] exact region list and depot count OK
[lab5] PASS case=24
```

日志图片：`24_mmap_merge.log`，第 1/3 页。

![24_mmap_merge 日志第 1 页](images/20261130-140656/24_mmap_merge-p01.png)

日志图片：`24_mmap_merge.log`，第 2/3 页。

![24_mmap_merge 日志第 2 页](images/20261130-140656/24_mmap_merge-p02.png)

日志图片：`24_mmap_merge.log`，第 3/3 页。

![24_mmap_merge 日志第 3 页](images/20261130-140656/24_mmap_merge-p03.png)

### 用例：`25_mmap_first_fit` — mmap 首次适配选址

| 项目 | 内容 |
| --- | --- |
| 用例名称 | mmap 首次适配选址 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 映射与解除映射 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 预置 [2,4)、[8,9)，再自动申请 1、3、2 页。 |
| 预期结果 / 判定标准 | 返回偏移 0、4、9；跳过长度不足的空隙。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：自动选址返回符合预期，最终精确链表为 [0,1)、[2,7)、[8,11)。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `25_mmap_first_fit`：[运行日志](../../tests/results/20261130-140656/25_mmap_first_fit.log)、[编译记录](../../tests/results/20261130-140656/25_mmap_first_fit.build.log)。

关键输出：

```text
[probe] user completion argument=0
[probe] exact region list and depot count OK
[lab5] PASS case=25
```

日志图片：`25_mmap_first_fit.log`，第 1/3 页。

![25_mmap_first_fit 日志第 1 页](images/20261130-140656/25_mmap_first_fit-p01.png)

日志图片：`25_mmap_first_fit.log`，第 2/3 页。

![25_mmap_first_fit 日志第 2 页](images/20261130-140656/25_mmap_first_fit-p02.png)

日志图片：`25_mmap_first_fit.log`，第 3/3 页。

![25_mmap_first_fit 日志第 3 页](images/20261130-140656/25_mmap_first_fit-p03.png)

### 用例：`26_munmap_shapes` — munmap 删除与拆分

| 项目 | 内容 |
| --- | --- |
| 用例名称 | munmap 删除与拆分 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 映射与解除映射 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 创建 [0,10)、[20,24)，依次删 [3,5)、[0,1)、[8,10)、[20,24)、[1,3)。 |
| 预期结果 / 判定标准 | 完成中间拆分、前部和后部缩短、非头节点及头节点整段删除，最终仅保留 [5,8)。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：每步区域输出与预期变化相符，最终链表精确匹配 [5,8)，检查范围内只有这三页仍有映射。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `26_munmap_shapes`：[运行日志](../../tests/results/20261130-140656/26_munmap_shapes.log)、[编译记录](../../tests/results/20261130-140656/26_munmap_shapes.build.log)。

关键输出：

```text
[probe] user completion argument=0
[probe] exact region list and depot count OK
[probe] unmapped holes and retained PTEs OK
[lab5] PASS case=26
```

日志图片：`26_munmap_shapes.log`，第 1/4 页。

![26_munmap_shapes 日志第 1 页](images/20261130-140656/26_munmap_shapes-p01.png)

日志图片：`26_munmap_shapes.log`，第 2/4 页。

![26_munmap_shapes 日志第 2 页](images/20261130-140656/26_munmap_shapes-p02.png)

日志图片：`26_munmap_shapes.log`，第 3/4 页。

![26_munmap_shapes 日志第 3 页](images/20261130-140656/26_munmap_shapes-p03.png)

日志图片：`26_munmap_shapes.log`，第 4/4 页。

![26_munmap_shapes 日志第 4 页](images/20261130-140656/26_munmap_shapes-p04.png)

### 用例：`27_mmap_reuse` — mmap 空隙复用

| 项目 | 内容 |
| --- | --- |
| 用例名称 | mmap 空隙复用 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 映射与解除映射 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 申请三页并写入数据，释放中间页，再自动申请一页。 |
| 预期结果 / 判定标准 | 重新取得中间页；两侧原数据保留，新页为零且可写。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：返回 BEGIN+P，两侧数据不变，新页清零并可读写，最终合并为三页一个节点。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `27_mmap_reuse`：[运行日志](../../tests/results/20261130-140656/27_mmap_reuse.log)、[编译记录](../../tests/results/20261130-140656/27_mmap_reuse.build.log)。

关键输出：

```text
[probe] user completion argument=0
[probe] exact region list and depot count OK
[lab5] PASS case=27
```

日志图片：`27_mmap_reuse.log`，第 1/2 页。

![27_mmap_reuse 日志第 1 页](images/20261130-140656/27_mmap_reuse-p01.png)

日志图片：`27_mmap_reuse.log`，第 2/2 页。

![27_mmap_reuse 日志第 2 页](images/20261130-140656/27_mmap_reuse-p02.png)

### 用例：`28_mmap_endpoints` — mmap 地址区间端点

| 项目 | 内容 |
| --- | --- |
| 用例名称 | mmap 地址区间端点 |
| 主测试类别 / 优先级 | 边界值 / P0 |
| 关联功能 | 映射与解除映射 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 分别映射 BEGIN 和 END-P 的一页，读写每页首尾字节后解除。 |
| 预期结果 / 判定标准 | 上下界内最后一页合法，读写及解除均成功。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：两页四个端点的值读回正确，解除后区域链表为空，节点数量恢复。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `28_mmap_endpoints`：[运行日志](../../tests/results/20261130-140656/28_mmap_endpoints.log)、[编译记录](../../tests/results/20261130-140656/28_mmap_endpoints.build.log)。

关键输出：

```text
[probe] user completion argument=0
[probe] exact region list and depot count OK
[lab5] PASS case=28
```

日志图片：`28_mmap_endpoints.log`，第 1/2 页。

![28_mmap_endpoints 日志第 1 页](images/20261130-140656/28_mmap_endpoints-p01.png)

日志图片：`28_mmap_endpoints.log`，第 2/2 页。

![28_mmap_endpoints 日志第 2 页](images/20261130-140656/28_mmap_endpoints-p02.png)

### 用例：`29_mmap_invalid_args` — mmap/munmap 参数检查

| 项目 | 内容 |
| --- | --- |
| 用例名称 | mmap/munmap 参数检查 |
| 主测试类别 / 优先级 | 异常与故障注入 / P0 |
| 关联功能 | 映射与解除映射 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 测试 BEGIN-P、BEGIN+1、END、从 END-P 跨上界、零长度及 P+1 长度。 |
| 预期结果 / 判定标准 | 两类接口均返回 -1，原空链表保持不变。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：所有非法参数组合被拒绝，未新增映射区域，仓库节点数量未变。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `29_mmap_invalid_args`：[运行日志](../../tests/results/20261130-140656/29_mmap_invalid_args.log)、[编译记录](../../tests/results/20261130-140656/29_mmap_invalid_args.build.log)。

关键输出：

```text
[probe] user completion argument=0
[probe] exact region list and depot count OK
[lab5] PASS case=29
```

日志图片：`29_mmap_invalid_args.log`，第 1/1 页。

![29_mmap_invalid_args 日志第 1 页](images/20261130-140656/29_mmap_invalid_args.png)

### 用例：`30_mmap_overlap` — mmap 与已有区域重叠

| 项目 | 内容 |
| --- | --- |
| 用例名称 | mmap 与已有区域重叠 |
| 主测试类别 / 优先级 | 异常与故障注入 / P0 |
| 关联功能 | 映射与解除映射 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 在预置区域存在时，分别构造与前驱和后继重叠的映射。 |
| 预期结果 / 判定标准 | 分别触发 overlap with previous region 和 overlap with next region。 |
| Hart 数 / 启动次数 / 超时 | 1 / 2 / 每次 10 秒 |
| 实际结果 | 我检查到：两个场景分别命中对应重叠检查。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


| 子场景 ID | 实际诊断 / 结果 | 状态 |
| --- | --- | --- |
| `30_mmap_overlap-01` | uvm_mmap: overlap with previous region | 通过 |
| `30_mmap_overlap-02` | uvm_mmap: overlap with next region | 通过 |


执行证据：

- `30_mmap_overlap-01`：[运行日志](../../tests/results/20261130-140656/30_mmap_overlap-01.log)、[编译记录](../../tests/results/20261130-140656/30_mmap_overlap-01.build.log)。
- `30_mmap_overlap-02`：[运行日志](../../tests/results/20261130-140656/30_mmap_overlap-02.log)、[编译记录](../../tests/results/20261130-140656/30_mmap_overlap-02.build.log)。

关键输出：

```text
[30_mmap_overlap-01]
panic! uvm_mmap: overlap with previous region
[30_mmap_overlap-02]
panic! uvm_mmap: overlap with next region
```

日志图片：`30_mmap_overlap-01.log`，第 1/1 页。

![30_mmap_overlap 日志第 1 页](images/20261130-140656/30_mmap_overlap-01.png)

日志图片：`30_mmap_overlap-02.log`，第 1/1 页。

![30_mmap_overlap 日志第 1 页](images/20261130-140656/30_mmap_overlap-02.png)

### 用例：`31_munmap_invalid_range` — munmap 未分配范围

| 项目 | 内容 |
| --- | --- |
| 用例名称 | munmap 未分配范围 |
| 主测试类别 / 优先级 | 异常与故障注入 / P0 |
| 关联功能 | 映射与解除映射 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 分别对空链表解除、重复解除同一页，以及跨越两个节点之间的空洞解除。 |
| 预期结果 / 判定标准 | 前两次触发 mmap region not found，跨空洞触发 unmapped or cross-region range。 |
| Hart 数 / 启动次数 / 超时 | 1 / 3 / 每次 10 秒 |
| 实际结果 | 我检查到：三类请求均被相应检查拒绝。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


| 子场景 ID | 实际诊断 / 结果 | 状态 |
| --- | --- | --- |
| `31_munmap_invalid_range-01` | uvm_munmap: mmap region not found | 通过 |
| `31_munmap_invalid_range-02` | uvm_munmap: mmap region not found | 通过 |
| `31_munmap_invalid_range-03` | uvm_munmap: unmapped or cross-region range | 通过 |


执行证据：

- `31_munmap_invalid_range-01`：[运行日志](../../tests/results/20261130-140656/31_munmap_invalid_range-01.log)、[编译记录](../../tests/results/20261130-140656/31_munmap_invalid_range-01.build.log)。
- `31_munmap_invalid_range-02`：[运行日志](../../tests/results/20261130-140656/31_munmap_invalid_range-02.log)、[编译记录](../../tests/results/20261130-140656/31_munmap_invalid_range-02.build.log)。
- `31_munmap_invalid_range-03`：[运行日志](../../tests/results/20261130-140656/31_munmap_invalid_range-03.log)、[编译记录](../../tests/results/20261130-140656/31_munmap_invalid_range-03.build.log)。

关键输出：

```text
[31_munmap_invalid_range-01]
panic! uvm_munmap: mmap region not found
[31_munmap_invalid_range-02]
panic! uvm_munmap: mmap region not found
[31_munmap_invalid_range-03]
panic! uvm_munmap: unmapped or cross-region range
```

日志图片：`31_munmap_invalid_range-01.log`，第 1/1 页。

![31_munmap_invalid_range 日志第 1 页](images/20261130-140656/31_munmap_invalid_range-01.png)

日志图片：`31_munmap_invalid_range-02.log`，第 1/1 页。

![31_munmap_invalid_range 日志第 1 页](images/20261130-140656/31_munmap_invalid_range-02.png)

日志图片：`31_munmap_invalid_range-03.log`，第 1/1 页。

![31_munmap_invalid_range 日志第 1 页](images/20261130-140656/31_munmap_invalid_range-03.png)

### 用例：`32_mmap_no_space` — mmap 无可用虚拟区间

| 项目 | 内容 |
| --- | --- |
| 用例名称 | mmap 无可用虚拟区间 |
| 主测试类别 / 优先级 | 异常与故障注入 / P0 |
| 关联功能 | 映射与解除映射 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 构造描述整个 mmap 地址区间已占用的节点，再自动申请一页。 |
| 预期结果 / 判定标准 | 首次适配找不到空隙，触发 no available mmap region。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：命中指定选址失败诊断；本项只检查地址空间搜索，不代表实际耗尽物理内存。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `32_mmap_no_space`：[运行日志](../../tests/results/20261130-140656/32_mmap_no_space.log)、[编译记录](../../tests/results/20261130-140656/32_mmap_no_space.build.log)。

关键输出：

```text
[probe] synthetic full mmap metadata; testing search only
panic! uvm_mmap: no available mmap region
```

日志图片：`32_mmap_no_space.log`，第 1/1 页。

![32_mmap_no_space 日志第 1 页](images/20261130-140656/32_mmap_no_space.png)

### 用例：`33_copy_minimal` — 最小用户页表复制

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 最小用户页表复制 |
| 主测试类别 / 优先级 | 等价类 / P0 |
| 关联功能 | 页表复制与销毁 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 准备代码页、一页栈、空堆、空 mmap 及两张独立页表，复制并比较后销毁。 |
| 预期结果 / 判定标准 | 整页数据和权限相同，用户物理页独立，目标特殊映射不被替换。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：逐页内容、权限、双向修改隔离和特殊映射检查通过；销毁副本后原代码页仍有效。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `33_copy_minimal`：[运行日志](../../tests/results/20261130-140656/33_copy_minimal.log)、[编译记录](../../tests/results/20261130-140656/33_copy_minimal.build.log)。

关键输出：

```text
[probe] full page bytes, flags, independence, holes and special mappings OK
[probe] source remains valid after destroying copy
[probe] copy/destroy rounds=1
[lab5] PASS case=33
```

日志图片：`33_copy_minimal.log`，第 1/1 页。

![33_copy_minimal 日志第 1 页](images/20261130-140656/33_copy_minimal.png)

### 用例：`34_copy_regions` — 多区域用户页表复制

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 多区域用户页表复制 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 页表复制与销毁 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 准备两页堆且堆顶不对齐、两页栈、两个离散 mmap 页和代码页。 |
| 预期结果 / 判定标准 | 所有已用页被独立复制，空洞不映射，trapframe 与 trampoline 映射保持各自约定。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：七张用户页的全页内容、权限及双向修改隔离通过；mmap 空洞保持未映射。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `34_copy_regions`：[运行日志](../../tests/results/20261130-140656/34_copy_regions.log)、[编译记录](../../tests/results/20261130-140656/34_copy_regions.build.log)。

关键输出：

```text
[probe] full page bytes, flags, independence, holes and special mappings OK
[probe] source remains valid after destroying copy
[probe] copy/destroy rounds=1
[lab5] PASS case=34
```

日志图片：`34_copy_regions.log`，第 1/1 页。

![34_copy_regions 日志第 1 页](images/20261130-140656/34_copy_regions.png)

### 用例：`35_destroy_recovery` — 页表销毁与资源数量恢复

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 页表销毁与资源数量恢复 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 页表复制与销毁 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 复制多区域页表，先销毁副本并检查原页，再销毁原页表，最后归还 mmap 节点。 |
| 预期结果 / 判定标准 | 销毁副本不破坏原页；内核空闲页、用户空闲页和节点数量恢复基线。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：原代码页在销毁副本后仍有效，双方销毁及节点归还后，三类资源数量均恢复。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `35_destroy_recovery`：[运行日志](../../tests/results/20261130-140656/35_destroy_recovery.log)、[编译记录](../../tests/results/20261130-140656/35_destroy_recovery.build.log)。

关键输出：

```text
[probe] full page bytes, flags, independence, holes and special mappings OK
[probe] source remains valid after destroying copy
[probe] kernel/user free page counts and node count restored
[probe] copy/destroy rounds=1
[lab5] PASS case=35
```

日志图片：`35_destroy_recovery.log`，第 1/1 页。

![35_destroy_recovery 日志第 1 页](images/20261130-140656/35_destroy_recovery.png)

### 用例：`36_copy_destroy_repeat` — 重复复制与销毁

| 项目 | 内容 |
| --- | --- |
| 用例名称 | 重复复制与销毁 |
| 主测试类别 / 优先级 | 路径覆盖 / P0 |
| 关联功能 | 页表复制与销毁 |
| 前置条件 | 独立启动；按本项步骤准备初始数据、页表或区域状态 |
| 测试数据 / 操作步骤 | 重复多区域页表复制和销毁 16 轮，每轮核对资源数量。 |
| 预期结果 / 判定标准 | 每轮复制检查通过，内核页、用户页及节点数量恢复当轮基线。 |
| Hart 数 / 启动次数 / 超时 | 1 / 1 / 每次 10 秒 |
| 实际结果 | 我检查到：16 轮均完成内容和独立性检查，每轮资源数量恢复；本项不作长期压力或性能结论。 |
| 执行人员 / 日期 / 版本 | 我 / 2026-11-30 / 正式批次 20261130-140656 |
| 状态 / 关联缺陷 | 通过 / 本批未发现功能缺陷 |


执行证据：

- `36_copy_destroy_repeat`：[运行日志](../../tests/results/20261130-140656/36_copy_destroy_repeat.log)、[编译记录](../../tests/results/20261130-140656/36_copy_destroy_repeat.build.log)。

关键输出：

```text
[probe] full page bytes, flags, independence, holes and special mappings OK
[probe] source remains valid after destroying copy
[probe] kernel/user free page counts and node count restored
[probe] full page bytes, flags, independence, holes and special mappings OK
...
[probe] kernel/user free page counts and node count restored
[probe] copy/destroy rounds=16
[lab5] PASS case=36
```

日志图片：`36_copy_destroy_repeat.log`，第 1/2 页。

![36_copy_destroy_repeat 日志第 1 页](images/20261130-140656/36_copy_destroy_repeat-p01.png)

日志图片：`36_copy_destroy_repeat.log`，第 2/2 页。

![36_copy_destroy_repeat 日志第 2 页](images/20261130-140656/36_copy_destroy_repeat-p02.png)

## 10. 测试结果汇总

### 10.1 执行统计

我按主用例 ID 去重统计；53 个独立启动场景全部通过，归并为 36 条主用例。边界用例中的异常子场景仍计入原主分类。

| 主测试类别 | 计划数 | 通过 | 失败 | 阻塞 | 未执行 | 不适用 |
| --- | --- | --- | --- | --- | --- | --- |
| 边界值 | 6 | 6 | 0 | 0 | 0 | 0 |
| 等价类 | 4 | 4 | 0 | 0 | 0 | 0 |
| 路径覆盖 | 15 | 15 | 0 | 0 | 0 | 0 |
| 并发与竞争 | 1 | 1 | 0 | 0 | 0 | 0 |
| 异常与故障注入 | 10 | 10 | 0 | 0 | 0 | 0 |
| 压力与性能 | 0 | 0 | 0 | 0 | 0 | 无独立用例 |
| 合计（按用例 ID 去重） | 36 | 36 | 0 | 0 | 0 | 0 |


已执行并得出结论 36 条，通过率为 36 / (36 + 0) = 100%。这个百分比只表示本批用例通过率，不表示源码整体覆盖率。Lab3、Lab4 的独立回归本次未安排，不重复计入本表。

[完整汇总](../../tests/results/20261130-140656/summary.txt) · [逐项结果记录](../../tests/results/20261130-140656/status.json)

![Lab5 全量测试结果汇总](images/20261130-140656/00-summary.png)

### 10.2 缺陷记录

| 缺陷 ID | 关联用例 | 问题描述 | 状态 |
| --- | --- | --- | --- |
| 无 | 本批 36 条 | 本批已执行范围内未发现与既定预期不符的内核功能结果 | 无需登记功能缺陷 |


### 10.3 测试结论

- [x] 通过：本次计划内关键验收条件均满足。
- [ ] 有条件通过。
- [ ] 不通过。
- [ ] 未完成。

这次我测了系统调用传参和返回、用户与内核之间的数据复制、堆的伸缩、栈的缺页扩展、mmap 节点管理、映射合并和拆分，以及页表复制与销毁。36 条用例全部通过。双核项中，256 个节点没有重复，归还后数量恢复；页表复制后数据和权限符合预期，双方修改互不影响，销毁检查中的空闲页和节点数量恢复基线。

本次没有长期压力和性能数据，没有实际耗尽物理内存，也没有覆盖全部分配失败和并发交错。双核节点测试只运行一次，重复页表操作只有 16 轮。panic 场景验证的是指定拒绝行为，不说明系统能在 panic 后恢复服务。以上结论只适用于本报告列出的输入、状态和运行条件。
