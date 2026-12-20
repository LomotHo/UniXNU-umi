# umi (Xiaomi Mi 10 / SM8250) UniXNU 探索日志

日期：2026-12-20。本文件记录到目前为止的发现、已排除的假设、可用工具链和下一步。
只写验证过的事实；每条结论后面附证据来源。

---

## 1. 结论（当前最重要的）

**（2026-12-21 更新）root 已经挂载成功，只卡在 root vnode 认证 `rootvp not authenticated after mounting`。**

native UFS 驱动在真机跑通：host ready、7 条命令全成功、userdata 范围与预期 226 GiB 一致、
读到 `SHNG`/`ROOT` 魔数、找到 2 个 root 窗口、发布块并**挂载 APFS root**。
panic 文本由 `panic_format_str`（slide=0）映射回 prelinked 内核读出。
卡点需要 owner-root 绑定（`--owner-root trust`），其前置产物仓库里没有 → 见 §12 / §13。

下面是 2026-12-20 的旧结论（rootless payload 阶段），保留作历史。

**XNU 内核本身是好的。它停在「根卷查找」之后，因为在等一个不存在的 root 设备。**

我们所有诊断 payload 都是 rootless（`native_ufs=false`），所以内核必然卡在这里——这不是 bug。

证据链（来自 ramoops console 环，run: 本地 `nofb` 镜像）：

| 观测 | 值 | 含义 |
|---|---|---|
| PMGR 观测 `0x70–0x7f` | `stage=5`、`parent-size=own-size=0x4b8a8`、`mode=2` | PMGR 正常跑完 |
| `0xd0–0xd3` | `umi_runtime_checkpoint()` | 源码注释：*"Called at the root-volume lookup boundary, after ordinary platform matching"* → **已走到根卷查找边界** |
| ArmCpu 观测 `0x80–0x9f` | `registered=1`、`gic_ready=1`、`timer_interrupts=8`、`completed=8` | 8 次 timer IRQ 全部完成并返回；最后一条是第 8 次 IRQ 的 EOI 之后（phase 14） |
| 之后 | 控制台与跟踪标记全部静默；`panic` 只出现在两条 `gPanicBase` 报错里 | **没有 panic**，CPU 活着，在等 root |

对照：能跑通的参考移植 `reAAAq/UniXNU-umi`（iPadOS 17.7.11 Hello/Setup + 触摸）带的是
**native UFS + 已认证 OS/SystemOS + 持久 Data**，也就是有 root。

---

## 2. 设备与固件事实

- 设备：Xiaomi Mi 10（`umi`，SM8250），Android 13，BL 已解锁。
- 内存：FDT 三个 bank 合计 `0x1fbb00000`（7.93 GiB，**8 GiB 版**）。
  `running.dtb` 实测：`0x80000000+0x3bb00000`、`0xc0000000+0xc0000000`、`0x180000000+0x100000000`。
- `androidboot.dtb_idx=0`、**`androidboot.dtbo_idx=8`**（参考移植那台是 11）。
- TWRP **不在 recovery 分区**：`fastboot reboot recovery` 进的是小米官方 recovery（adb `unauthorized`）。
  用 `fastboot boot tools/twrp-3.7.1_12-0-umi.img` 临时启动（不刷写）。
- ramoops：`ramoops: msm_reserve_ramoops_memory addr=b0000000,size=400000`；
  console 环导出约 226 KB。

## 3. 已排除的假设

| 假设 | 结论 | 依据 |
|---|---|---|
| 缺 PMGR | 排除 | 加了 PMGR 集成（`umi-pmgr=2`、prelinked + PMGR）后日志完全一样 |
| DTB 不匹配（仓库 evidence 是 hw 2.9.0） | 排除 | 换成本机 DTB（hw 2.9.1，已与 `running.dtb` 交叉校验）后日志完全一样 |
| 自绘控制台补丁导致卡死 | 排除 | 该补丁只影响**日志可见性**。`none`（完全不应用）与 `nofb`（只去掉面板自绘、保留 ramoops 镜像）行为一致 |
| 需要 boot-progress 检查点 | 此路不通 | pin 住的构建脚本直接拒绝：`Boot progress requires the audited UFS/owner-root, Virtio and source-corecrypto build` |

## 4. 与参考移植的差异（我们的 fork = `neowiseq` → `LomotHo`）

pin 完全一致：UniXNU `7b52e796`、uefi-umi `48bc4121`、Mu_Basecore `cfb93724`、UniXNU-sheng `a599a1a8`；
`feeds.toml` / `unixnu.lock` / `configs/umi_defconfig` / `scripts/*` / 20 个 `patches/umi-xnu/*` 逐字节相同。

实质差异只有：

- `board.toml` / `package/umi-hardware.json` 的内存 bank（**我们这台是对的**）；
- 我们多一个补丁 `zzzzzzzzzzzzzzzz-umi-console-output.patch`（面板自绘文本控制台 + ramoops 镜像）；
- `build_umi_xnu.py`：UFS 探针 archive 加 `-Wl,-force_load`、bootstrap pass 多关几个开关；
- `make_umi_payload.py`：支持 `UMI_ALLOW_UNQUALIFIED_PRELINK=1`（结构审计，不做上游 QEMU 鉴定）；
- `prepare_umi_uefi.py`：可往 DarwinBoot 命令行注入 `UMI_PAYLOAD_BOOT_ARGS`；
- `build_umi_uefi.py`：`dtbo_idx` 从 evidence cmdline 读取（我们这台是 8）；
- `package/UmiUfsRead.inc`。

## 5. 可用工具链

### 5.1 本地 Mac 链路（已接管，约 4 分钟一轮）

见 `docs/LOCAL-MACOS-BUILD.md`（另一个 session 写的，本地 clone 内）。要点：

- 只需 Command Line Tools，**不需要 Xcode**：`MIGCOM=/Library/Developer/CommandLineTools/usr/libexec/migcom`
  （CLT 自带但不在 `xcrun` 搜索路径）、`iig` 用开源 `Nyktis/iig-port`、`bin/xcodebuild` 与 `bin/xcrun` 替身、
  构建 make 行加 `PLATFORM=iPhoneOS`、SDK 用 theos 的 `iPhoneOS16.5.sdk`。
- 链路：`build_umi_xnu.py` → `build_umi_prelink.py` → `make-umi-adt.py` + baselines →
  `make_umi_payload.py` → `repack_bootimg.py`（把 payload 换进 CI boot.img 的 ramdisk 槽，FD 复用）。
- 固件 FD 仍在 CI 编（需要 EDK2/CLANGPDB）；storage ABI 鉴定 / root policy / owner-root 仍在 macOS runner。

### 5.2 console 变体开关

`build_umi_xnu.py` 支持环境变量 `UMI_CONSOLE_PATCH`（`full` | `nofb` | `ramoops` | `none`），
变体文件在 `patches/variants/`。`nofb` 是**取证用**变体：保留 ramoops 镜像，去掉面板自绘。

### 5.3 取证流程（踩过坑）

```
XNU 卡死 → 长按电源 ~10s 强重启，屏幕一黑立刻按住音量下进 fastboot
        → fastboot boot tools/twrp-3.7.1_12-0-umi.img   (临时，不刷)
        → adb shell 'mount -t pstore pstore /sys/fs/pstore; cat /sys/fs/pstore/console-ramoops-0'
```

**中间绝不能经过 Android**：一次完整 Android 启动会把 ~226 KB 的 console 环写满回绕，
XNU 的日志就没了（第一次取证就是这么丢的）。

## 6. root 路径（当前工作面）

之前卡在 APFS volume identity：

```
OS: 21 APFS magic hits (1 rejected by fs_index; kept fs_index [0]);
    calibrated layout obj=24 delta=232;
    uuids ['04769d26-2ca0-4825-b443-e2e5f88300f2', 'f77bbd3a-639f-42de-b821-5a285ec9531d']
```

两个 UUID 的 `apfs_fs_index` **都是 0** → 是**两个不同 APFS 分区各自的第一个卷**，
而 `prepare_umi_root_policy.py` 要求每个窗口恰好一个 APFS 卷。

已修（commit `3ebd6ce9`）：OS 窗口直接选仓库记录的权威 UUID
`04769D26-2CA0-4825-B443-E2E5F88300F2`（见 `check_umi_owner_root_qemu.py:55`）；
同时把每个命中点 UUID 之后的 ASCII 字节打进日志（能看到卷名），为 SystemOS 窗口的规则做准备。

扫描实现要点（`prepare_umi_root.py`）：
- APFS 卷超级块的 magic `APSB` 在块内偏移 **24 或 32**（`obj_phys_t` 之后），不在块首；
- 用**已知的 OS 卷 UUID 自动校准**（`obj` 尺寸 × 字段偏移），校准结果全局复用；
- 用 `apfs_fs_index`（结构偏移 36）过滤误命中；
- macOS 拒绝启动这个 APFS 容器（iPadOS 密封系统卷），所以 `diskutil` 枚举不出卷，只能裸扫。

## 7. 实验记录

| run | 内容 | 结果 |
|---|---|---|
| 本地 `nofb` 多次 | 早期跟踪 + PMGR + GIC 诊断，prelinked | 走到根卷查找边界后静默（等 root） |
| CI `50625865783` / `50629614687` / `50632209654` | console 变体 `nofb` / `none` | 行为一致，均为等 root |
| CI `50624415533` | boot-progress 诊断 | 构建被 pin 脚本拒绝（见 §3） |
| CI `50624421008` | native UFS，volume identity v8 | OS 窗口扫到 2 个 UUID → 失败 |
| CI `50635153686` | native UFS，volume identity v9（权威 UUID） | 进行中 |
| CI `50637675133` | console guard 修复后的 native UFS | 存储 ABI 合格；phone 内核链接失败（NativeUfs 符号） |
| CI `50641719788` | NativeUfs 链接修复后 | 存储 ABI / 卷身份 / RSA 全过；prelink 超出 124 MiB 卷预算 |
| 本地 Mac native UFS 链 | root policy 输入 + 最小 APFS root + native-ufs boot args | boot.img 131,407,872 B（sha `908e7213…`） |
| 真机 boot（未写 userdata） | `fastboot boot` | `root_step=3`、`windows=0`（预期） |
| 真机 boot（写入 SHNGROOT 后） | 同上 | `magic=SHNG/ROOT`、`windows=2`、**root 挂载**、panic 于认证 |

## 8. 已知限制 / 坑

- `gPanicBase` 未初始化（ADT 里没有 `pram` 节点 + `/chosen/embedded-panic-log-size`），
  所以 panic 不会落盘；目前靠 ramoops 镜像能看到 panic 的 kprintf 文本。
- 在 Windows 上用 `Path.write_text()` 生成补丁会把 `\n` 变成 `\r\n`，`git apply` 会报
  "patch does not apply"；必须写 LF（`write_bytes`）。
- 截断 hunk 时要**保留尾部上下文**，只删中间的新增行。
- 生成 `migcom` 走不通：Apple 公开的 `bootstrap_cmds` 快照里 `handler.c` 与它自己的
  `write.h` / `routine.h` / `global.h` 不一致（所有 tag 都一样）。

## 9. 下一步

1. **owner-root 绑定**（`--owner-root trust`）：越过 `rootvp not authenticated`。
   需要 `qemu-native-ufs-trace.macho` + `out/umi-qemu/{25,26,29}`，仓库里只有消费者、没有生产者，
   release 也没有 → 作为独立子项目。
2. **M3c 触摸**：需要 `UMI_FTS_QUALIFICATION` 报告 + `touch-hid-reference.macho`，同一类前置。
3. **CI**：prelinked 内核 121.2 MiB 超过 124 MiB 卷上限（上限来自 boot 分区 128 MiB）；
   本地同配置 119.1 MiB 刚好过，2.08 MiB 差异未解释（donor sha256 与 pin 一致）。
4. root 挂上并通过认证后，再推进 Data seed / 持久 Data、legacy display 与触摸。

---

## 10. 设备分区布局（Data seed 的落点）

来源：TWRP 取证 `evidence/20261220T091545Z/gpt-sd*.bin`。**UFS 逻辑扇区 = 4096 B**
（所以 GPT 头在偏移 4096，不是 512）。

| 盘 | 分区 | LBA | 大小 |
|---|---|---|---|
| sda | `super`（Android 动态分区） | 647168..2875391 | 8.50 GiB |
| sda | **`userdata`** | 2883584..62201850 | **226.28 GiB** |
| sda | `cache` / `cust` / `metadata` / `persist` / `recovery` | — | 0.38 / 1.00 / 0.02 / 0.06 / 0.12 GiB |
| sde | `boot` | 65536..98303 | 0.12 GiB（128 MiB） |
| sde | `dtbo` / `abl` / `tz` / `xbl` / `modem` / `vbmeta*` … | — | 启动链 |

机器是 **256 GB** 版；`userdata` 起始字节偏移 = 2883584 × 4096 = 11,811,127,296（≈11.0 GiB）。

**⚠ 破坏性提醒**：Data seed 需要落到 `userdata`（或重新分区），这会**抹掉当前 Android 的
用户数据**。参考移植用的是"test partition layout"，并明确说他们的分区写入脚本是单机假设、
换机必须重测。任何分区写操作前必须先得到机主明确同意。

## 11. 已知构建回归（我们引入的）

- `nofb` / `ramoops` 变体把 `umi_ramoops_putc()` 接上了调用，而它引用的
  `extern unsigned long umi_trace_console_address;` 没有 `UMI_EARLY_TRACE` 保护。
  原版补丁只定义不调用（死代码），所以早期构建没事；接上调用后，
  **early-trace 关闭的构建**（native UFS 的 QEMU storage-ABI 鉴定那一趟 `--profile qemu`）
  链接失败：`Undefined symbols ... "_umi_trace_console_address"`。
  修法：用 `UMI_EARLY_TRACE` 把整个镜像编译掉（`#if UMI_EARLY_TRACE` + include
  `../arm64/umi_early_trace_config.h`）。**弱引用方案无效**——内核静态链接不接受未定义 weak 符号，
  而且同一 TU 里另一处强声明会盖掉弱属性（见 §12）。

---

## 12. 里程碑：真机上 root 已挂载（2026-12-21）

### 链路状态（全部在 Mi 10 真机验证）
UEFI → DarwinBoot → prelinked XNU（early-trace + nofb，日志走 ramoops）
→ native UFS 驱动 → 读 SHNGROOT 头 → 2 个 root 窗口 → 发布块 → **APFS root 挂载成功**
→ panic 于 root vnode 认证。

### 取证方法
- 构建用 `UMI_CONSOLE_PATCH=nofb` + `--early-trace`：`nofb` 去掉面板自绘，early-trace 打开
  ramoops 镜像，panic 的 kprintf 文本落在 `/sys/fs/pstore/console-ramoops-0`。
- 卡住后临时 `fastboot boot tools/twrp-3.7.1_12-0-umi.img`（不刷写）读 pstore。
- `umi_native_ufs_checkpoint()` 用 `umi_early_trace(0xe0+i, r[i], …)`，所以 `UMI XNU e0..ff`
  就是驱动的 32 项状态快照，可直接解码。
- `zzzzzzzzzz-umi-exec-trace.patch` 的 `umi_exec_trace_record(5, …)` 是 **panic**：
  `values[0]=1, [1]=phase, [2]=panic_format_str, [3]=panic_caller, [8]=帧数, [9..]=返回地址`。
  把 `panic_format_str` 的虚拟地址按 slide=0 映射回 prelinked 内核即可读出 panic 文本。

### 解码结果（写入 userdata 之后）
| checkpoint | root_step | host.ready | cmd_n | userdata 范围 | magic0 / magic1 | windows |
|---|---|---|---|---|---|---|
| #0 | 1 进入 | 0 | 0 | — | — | 0 |
| #1 | 2 host 起来 | 1 | 4 | — | — | 0 |
| #2 | 3 layout 找到 | 1 | 7 | `0x2c0000..0x3b51ffa` | `0x474e4853` / `0x544f4f52` = `SHNG` / `ROOT` | **2** |

userdata 范围 59,318,266 块 × 4 KiB ≈ 226 GiB，与 `userdata-root.json` 的 `userdata_bytes` 一致。

### panic
```
rootvp not authenticated after mounting @%s:%d
```
`bsd_init.c` 里 `FSIOC_KERNEL_ROOTAUTH` 失败。这是**上游预期内的检查点**：
`offline-owner-root-binding-audit.patch` 会在「挂载只读 + verified-block provider 授权该设备」时
改判 `owner_authorized`，但需要 `XNU_OWNER_ROOT_AUDIT` + `XNU_OWNER_ROOT_TRUST`；
`--owner-root` 默认 `off`，补丁此前没进构建。

### 阻塞点（独立子项目）
`--owner-root trust` 会跑 `build_umi_storage_providers.py` 产 `libNativeAES.a` / `libNativeVirtioBlock.a`，
它要求 `out/umi-xnu/umi/kernel/qemu-native-ufs-trace.macho`（+ `.json` plan，`original_sha256`
必须是 donor kernelcache 的 sha）和 `--snapshot out/umi-qemu/29-aes-live-metadata/gdb-stop.json`。
**这些 QEMU 鉴定产物在仓库里只有消费者、没有生产者**（`check_umi_native_ufs_qemu.py` 只校验
`out/umi-qemu/25-native-ufs-policy`、`26-native-ufs-screen`），release 里也没有。

### 本轮修掉的构建回归
1. `UmiNativeUfsTrace.inc` 用 `#if UMI_UFS_PHONE` 守 early-trace 符号 → baseline phone 构建链接失败。
   改成 `#if UMI_UFS_PHONE && UMI_UFS_TRACE`，`UMI_UFS_TRACE` 由生成器读 `umi_early_trace_config.h`。
   **第 11 节记的 weak 引用方案无效**——内核静态链接不接受未定义 weak 符号。
2. `boot_progress_poll` 声明成 weak 仍报未定义 → 生成器在记录的内核编译命令没有
   `XNU_BOOT_PROGRESS=1` 时把声明和调用一起删掉（符合上游 `check-boot-progress-code.py` 的契约）。
3. `audit_unqualified` 把 FAT 卷预算写死 64 MiB / 256 MiB，而合格路径按 native UFS 取 124 / 320 MiB
   → 非合格路径同样按 native UFS 取值，并补上同样的预算校验。
4. `build_umi_xnu.py` 的 bootstrap 预跑 override 列表漏了 `XNU_NATIVE_AES` /
   `XNU_NATIVE_VIRTIO_BLOCK` → owner-root 路径在预跑阶段撞上 NativeAES 的 crypto closure 门槛。

### 设备当前状态
`userdata`（`/dev/block/sda34`，242,967,621,632 B）前 9,382,658,048 B 已写入 SHNGROOT 镜像
（9 块 × 1 GiB，每块设备侧 sha256 校验；回读 5 个采样点一致）。
**Android 用户数据已被覆盖**，要回 Android 需重刷/格式化 userdata。

### 仍未解释
CI 的 prelinked 内核 127,074,304 B，本地同配置 124,895,232 B，差 2.08 MiB。已排除：

- donor 组件：4 个 sha256 与 CI 强制的 pin 逐一相同；
- console 变体：full 补丁只有 5.8 KB（`#include "iso_font.c"` 用内核自带字体），
  本地用默认变体的 baseline prelink 同样是 119.1 MiB；
- early-trace：方向相反，本地开着反而更小；
- 增量陈旧：`tree.assemble` 只重链 drivers/kits/patches、不清 `build`/`.cache`，
  但本地 888 个对象全部在同一次构建里重建。

尚未排除：prelink 的 `--root` 组件列表（取决于 source build 的 status 标志）——
CI 的 phone prelink 命令在日志里没有完整打印（只有 qemu 那条）。CI 因此卡在
`kernel leaves less than 4 MiB in the selected FAT volume`（124 MiB 上限来自 boot 分区 128 MiB）。

---

## 13. 剩余阻塞项的准确状态（2026-12-21）

### evidence 不是这台机器的
| | 现用 `local-inputs/evidence` | 本机 |
|---|---|---|
| serial | `29e759e0` | `d1fddae4` |
| `androidboot.hwversion` | `2.9.0` | `2.9.1` |

能从 TWRP 重取的：`boot`（`/dev/block/sde50`，134,217,728 B）、`dtbo`（`sde47`）、`cmdline`
（`/proc/cmdline` 里 bootloader 传的参数齐全）。
**取不到的**：本机 `running.dtb` —— 它要在跑着 stock 内核的机器上从 `/sys/firmware/fdt` 抓，
而 TWRP 里的是 TWRP 自己的 DT；写 userdata 之后 stock Android 已起不来。
要拿本机的 `running.dtb` 只能先恢复 Android（重刷/格式化 userdata），那会毁掉已写入的
SHNGROOT 镜像（重写约 10 分钟）。当前 evidence 构建可用（UEFI → XNU → root 挂载全通），
所以**暂不动**。

### M3c 触摸是同一类阻塞
`build_umi_touch.py` 要求：
- `UMI_FTS_QUALIFICATION`：host-test 报告 JSON（`passed` / `qemu_test_performed: false` /
  `irq_log_deferral_checked` / `inputs` 的 sha256）
- `out/umi-xnu/umi/kernel/touch-hid-reference.macho` + plan（`original_sha256` = donor kernelcache
  的 sha，且 `com.apple.iokit.IOHIDFamily` 的可执行 sha 被钉死）

fork 里 touch 包本身齐全（`package/touch/`、`bringup/tests/umi_fts_*.cpp`），缺的同样是
「参考内核 + 鉴定报告」这类前置产物，仓库无生产者。

### 结论
主链路已到「真机 root 挂载成功」。owner-root 绑定与触摸两条都被同一类前置卡住——
需要上游产出的鉴定产物。按机主决定，owner-root 的 QEMU 鉴定链作为独立子项目另起。
