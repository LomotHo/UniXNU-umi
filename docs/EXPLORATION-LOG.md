# umi (Xiaomi Mi 10 / SM8250) UniXNU 探索日志

日期：2026-12-20。本文件记录到目前为止的发现、已排除的假设、可用工具链和下一步。
只写验证过的事实；每条结论后面附证据来源。

---

## 1. 结论（当前最重要的）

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

## 8. 已知限制 / 坑

- `gPanicBase` 未初始化（ADT 里没有 `pram` 节点 + `/chosen/embedded-panic-log-size`），
  所以 panic 不会落盘；目前靠 ramoops 镜像能看到 panic 的 kprintf 文本。
- 在 Windows 上用 `Path.write_text()` 生成补丁会把 `\n` 变成 `\r\n`，`git apply` 会报
  "patch does not apply"；必须写 LF（`write_bytes`）。
- 截断 hunk 时要**保留尾部上下文**，只删中间的新增行。
- 生成 `migcom` 走不通：Apple 公开的 `bootstrap_cmds` 快照里 `handler.c` 与它自己的
  `write.h` / `routine.h` / `global.h` 不一致（所有 tag 都一样）。

## 9. 下一步

1. native UFS 构建通过 → 引导带 root 的镜像，看 root 是否挂载。
2. SystemOS 窗口若同样扫到多个卷，按卷名（或分区）定选择规则。
3. root 挂上后再推进 Data seed / 持久 Data，以及显示（legacy display）与触摸（ST FTS）。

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
  修法：改成弱引用 `__attribute__((weak))`（未定义时解析为 0，函数本来就 `if (!addr) return;`）。
