# Sheng-XNU-DualBooter

Xiaomi Pad 6S Pro（`sheng`，SM8550）的 **UEFI 之前** 裸机图形启动选择器：开机后在 ABL 的 `cont_splash` framebuffer 上显示极简菜单——纯黑背景、三张 256×256 图标（`HyperOS` / `UniXNU` / `Recovery`）、图标底部小字名称、选中项外加居中的灰色圆角线框；选中 `HyperOS` 走原厂内核，选中 `UniXNU` 进入官方 `BootShim + SILICIUM_UEFI.fd + UNXNFAT1` 载荷，选中 `Recovery` 通过 SDAM restart reason 重启进原厂 Recovery；UniXNU 启动后仍使用其原生界面。

## 目录结构

| 路径 | 内容 |
| --- | --- |
| `firmware/selector/selector.c` | 裸机 AArch64 selector：元数据入口、SPMI 按键、bootflag、图形菜单、framebuffer 绘制 |
| `firmware/selector/menu_logic.h` | 可主机单测的按键去抖/选择/默认项逻辑 |
| `firmware/selector/menu_config.h` | framebuffer 参数（`3048x2032`、BGRA、stride `12192`）与超时 |
| `firmware/selector/selector_assets.h` | 生成的思源黑体 2bpp RLE 文字与 256×256 图标 RGB565 调色板/PackBits 资源（直接嵌入 `.text`） |
| `icons/hyperos.png`、`icons/unixnu.png`、`icons/recovery.png` | 三张 256×256 图标源文件（黑底，直接编译进 selector 资源；Recovery 编码时量化到 192 色以守住体积上限） |
| `tools/gen_assets.py` | 重新生成文字与图标资源（需要 Pillow、思源黑体及三张 PNG） |
| `tools/pack_dual_boot.py` | 提取官方载荷/DTB，打包、校验、解包 Android boot v4 镜像 |
| `tools/patch_unixnu_sheng.py` | 给最新 `UniXNU-sheng` 打 `unixnu` 分区补丁：`RootLayout.h` 分区名、`board.toml` LBA 与 `data_gib` |
| `tools/build_dualboot_images.py` | 用原厂 `boot.img` 与 selector 把官方 `boot-<ram>gb.img` 批量打包为 `boot-dualboot-<ram>gb.img` |
| `tools/preview.py` | 生成与 selector 相同布局的菜单预览图 |
| `scripts/fetch-unixnu-sheng.sh` | 浅克隆/更新最新 `UniXNU-sheng`（含递归子模块）到指定目录 |
| `scripts/build-dualboot.sh` | 本地自动构建：拉取最新 `UniXNU-sheng`、打补丁、跑官方 `package.sh`、打包双系统引导镜像 |
| `.github/workflows/package.yml` | GitHub Actions 云端构建工作流（由官方 `package.yml` 改造，新增 `macos_partition_gib` 输入与双系统镜像产物） |
| `tests/test_pack.py` | 打包器合成镜像单测 |
| `tests/test_automation.py` | `unixnu` 补丁几何/幂等/错误路径与工作流/脚本集成检查 |
| `out/boot-dualboot-12gb.img` | 已生成的实测镜像（可重新执行 `make pack`） |

## 启动与按键行为

正常开机（无恢复模式/关机充电 bootargs、SPMI 可读、存在 UEFI 载荷）：

- 显示极简纯黑菜单：三列 256×256 图标（`icons/hyperos.png` / `icons/unixnu.png` / `icons/recovery.png`），无顶部标题；图标底部叠画 28px 思源黑体 Medium 小字 `HyperOS` / `UniXNU` / `Recovery`（选中项白色，未选中灰色）。选中项由图标外的灰色圆角线框（`#8A8A8A`、约 328×336、线宽 4px、圆角 56px）指示，无阴影/渐变/外发光/卡片底板；默认选中项由 bootflag 决定：
  - `0x00` / 非本方案值 / 读取失败：默认选中 `UniXNU`（fail-safe）。
  - 含 `DEFAULT_ANDROID`（`0xA4` 等）：默认选中 `HyperOS`。
- **音量 + / 音量 - 短按**：在 `HyperOS` / `UniXNU` / `Recovery` 间循环切换，并**立即取消倒计时**（底部进度条消失）；之后不再自动启动，必须按电源键确认，即使切回原项也不会恢复倒计时。
- **电源键短按**：确认并启动当前选中项。
- 不操作、也没有按过音量键时：**5 秒自动启动** 当前选中项（仅 `HyperOS` 或 `UniXNU`；`Recovery` 不会成为默认项）。底部为无外框倒计时进度条（`x=1124, y=1740, width=800, height=10`，深灰色圆角底轨 + 白色剩余时间实部），按键说明 `VOL +/- SWITCH  POWER CONFIRM` 居中显示在进度条下方。
- **确认启动后**：进度条与按键说明消失，原进度条位置显示 `Booting...`，随后跳转到所选系统。
- **Recovery 动作**：写 SPMI SDAM `PPID 0x071` offset `0x48` 的 restart reason 为 `1`（bits 7:1，保留 bit0，读回确认）后调用 PSCI `SYSTEM_RESET`，由 ABL 进入原厂 Recovery；写入/复位失败则回退到原厂 HyperOS。Recovery 是一次性动作，不会改写 HyperOS/UniXNU 的默认项。
- **记住上次启动项**：菜单最终启动 `HyperOS` / `UniXNU` 后，会把该项写回 SPMI SDAM bootflag 默认项（`HyperOS` → `0xA4` 的 `DEFAULT_ANDROID`，`UniXNU` → `0x00`），下次开机默认选中上次进入的系统。只在 flag 可读且属于本方案时写入并读回确认；写入失败不阻止本次启动，foreign/unreadable flag 不会被覆盖。一次性 `ONCE_*` 直达与开机前 Vol-Up 直达保持原语义，不重写默认项。
- 按键需连续 3 次轮询一致才生效；菜单出现时仍被按住的键不会误触发，必须先松开。

兼容原有 selector 行为：

- **开机前按住 Vol-Up**：沿用旧的快速翻转/直达行为——翻转默认选择并直接启动，不显示菜单，也不写 bootflag。
- **开机前按住 Vol-Down**：写 SDAM 0x48 bootloader restart reason `2`（bits 7:1，保留 bit0，读回确认）并通过 `PSCI_SYSTEM_RESET` 进入 Fastboot（菜单出现后短按 Vol-Down 仅用于切换选中项）。
- **一次性标志 `ONCE_ANDROID` / `ONCE_MACOS`**：消费前不显示菜单，直接启动对应系统；先写回仅保留 `DEFAULT_ANDROID` 的值并读回确认，失败则 fail-safe 到 `UniXNU`。这保留 UEFI 内“重启切换到 HyperOS/返回”的协议。
- **recovery / `poweroff_cg` bootargs**：直接原厂内核，不显示菜单、不碰 framebuffer。
- `CurrentEL != EL1`、MMU 已开或无有效 UEFI 载荷：直接原厂内核。
- 进入 UEFI 前执行 `fb_clean()`；菜单绘制前后也会清理 `0xB8000000 + 0x02B00000` 的 D-cache，保留 ABL 显示区契约。

## 镜像布局与容量

`boot-dualboot-12gb.img` 是 Android boot header v4：

```text
ANDROID! v4 header (原厂 header，更新 kernel_size，ramdisk_size=0)
gzip( 原厂 HyperOS ARM64 Image
      + 0 填充到原厂 image_size 对齐
      + selector.bin (PIANO-UEFI-SEL1 元数据)
      + 官方 BootShim + SILICIUM_UEFI.fd + 内嵌 UNXNFAT1 )
+ 官方 boot-12gb.img 的 140142 字节 sheng DTB（含 cont_splash_region）
```

- selector 通过改写原厂内核第 2 条指令跳入自身；返回原厂系统时恢复原寄存器与原分支目标。
- 原厂内核仅改第 2 条指令和 `image_size`，其余字节保持不变；`unpack` 可恢复出与原 ROM `boot.img` 内核逐字节一致的原厂 boot 镜像。
- 当前生成结果：`92,663,808` 字节（`88.37 MiB`），低于无签名分区上限 `95 MiB`（`boot_a/boot_b` 固定 96 MiB）。selector 为 `64,316` 字节（限额 64 KiB，含 8 KiB 栈）；嵌入资源共 `46,272` 字节（三张 256×256 图标 + 名称标签 + 按键提示与 `Booting...` 文字）。当前镜像 SHA-256：`fdd3c017bb0418ae14c092a024f3db04d765f586d684e06da9e25345e6d946d5`。
- 官方载荷与 DTB 是从完整 `boot-<ram>gb.img` 中原样提取，保留 `UNXNFAT1` 内嵌 ramdisk 路径，不依赖额外 ESP 改动。载荷和内存映射对应 RAM SKU：当前默认使用 12 GB 的 `boot-12gb.img`；8/16 GB 机器请通过 `--official-boot` 换成对应的官方构建产物。

## 构建、测试与打包

依赖：Python 3、`clang`（支持 `--target=aarch64-none-elf`）、`llvm-objcopy` / `llvm-objdump` / `llvm-nm`。本机默认从 `/opt/homebrew/opt/llvm/bin` 查找 LLVM 工具；selector 单 `.text`、零重定位，**不需要 ELF 链接器**。只有重新生成资源（`make assets` / `python3 tools/gen_assets.py`）时才需要 Pillow、`/Users/apple/Library/Fonts/SourceHanSans.ttc` 以及 `icons/` 目录下的 `hyperos.png`、`unixnu.png`、`recovery.png`。

```sh
cd /Users/apple/Developer/UniXNU-sheng/Sheng-XNU-DualBooter

# 主机测试：bootflag/FDT/菜单逻辑 + 打包器合成镜像测试
make test

# 仅编译 selector -> firmware/selector/build/selector.bin
make selector

# 用默认输入（原厂 boot.img + 官方 boot-12gb.img + selector.bin）打包
make pack

# 校验产物
make verify

# 一键全流程
make check

# 生成菜单预览图（out/menu-preview-*.png）
make preview

# 解包恢复原厂 boot 镜像（用于回滚）
python3 tools/pack_dual_boot.py unpack out/boot-dualboot-12gb.img -o out/stock-boot.unpacked.img

# 自定义输入/输出（8GB/16GB 或新版官方构建）
python3 tools/pack_dual_boot.py pack \
  --stock-boot "/Volumes/Untitled/解锁BL/sheng_images_OS3.0.306.0.WNXCNXM_16.0/images/boot.img" \
  --official-boot /path/to/boot-12gb.img \
  --selector firmware/selector/build/selector.bin \
  -o out/boot-dualboot-12gb.img \
  --report out/report.json
```

默认输入路径：

- 原厂 `boot.img`：`/Volumes/Untitled/解锁BL/sheng_images_OS3.0.306.0.WNXCNXM_16.0/images/boot.img`
- 官方载荷：`/Users/apple/Developer/UniXNU/boot-12gb.img`
- selector：`firmware/selector/build/selector.bin`

`pack` 只读取这些输入，不会修改 ROM 目录。`out/report.json` 记录源文件/载荷/DTB/产物的 SHA-256 和布局偏移；其中 `hardware_tested` 明确为 `false`。

## 云端构建（GitHub Actions）

工作流 `.github/workflows/package.yml`（`name: package-dualboot`）基于官方最新 `UniXNU-sheng/.github/workflows/package.yml` 改造，适配 `unixnu` 分区双系统引导。

在 GitHub 仓库的 **Actions → package-dualboot → Run workflow** 中填写：

| 输入 | 说明 |
| --- | --- |
| `macos_partition_gib`（必填） | 设备上留给 macOS 的 `unixnu` GPT 分区容量（GiB，整数，≥ 64，默认 `128`）。必须与设备上用 `UniXNU/scripts/dual_sys/partition.py --size-gib N` 创建的分区大小一致 |
| `data_size_gib`（可选） | Data seed 容量（GiB）；留空时自动取 `macos_partition_gib - 20`（为 ~16.4 GiB 根镜像、1 GiB 日志保留区和余量留位） |
| `os` / `page_size` / `ram` | 与官方一致：`macos`、`27`、`26`、`17`；页大小；`all` / `8gb` / `12gb` / `16gb` |
| `init_data` / `unique_chip_id` / `data_seed_url` / `data_seed_sha256` / `unixnu_ref` | 保留官方参数语义 |

工作流每次运行会：

1. checkout 最新 `UniXNU/UniXNU-sheng` `main`（含递归子模块）以及匹配的 `UniXNU`、`NativeMetal`、固定版 `uefi-sheng`。
2. 执行 `tools/patch_unixnu_sheng.py`：
   - `drivers/ShengUfs/RootLayout.h`：GPT 分区名查找由 `"userdata"` 改为 `"unixnu"`（其余 selector/UEFI 行为不变）。
   - `board.toml`：`[userdata]` 的 `first_lba` / `last_lba` 改为按官方 `gpt.py` 算法算出的 `unixnu` 分区范围；顶层与 macOS override 的 `data_gib` 改为所选 Data 大小。
3. 运行官方 `scripts/package.sh` 构建 seed / 内核 / payload / boot。官方固件 preflight 会下载 `board.toml [firmware.image]` 指向的官方固件包，并把原厂 `boot.img` 提取到 `device/.cache/firmware/sheng/porting-inputs/boot.img`；**云端构建不需要你上传原厂 ROM**，只需 runner 能访问该下载地址。
4. 编译 selector 并运行 `tools/build_dualboot_images.py`，为每个官方 `boot-<ram>gb.img` 生成对应的 `boot-dualboot-<ram>gb.img`。
5. 只上传构建产物，**不会自动刷机**。

产物（Artifacts）：

| 产物 | 内容 |
| --- | --- |
| `installation-seed-<os>-<page>` | 官方 seed 备份：`runtime/data.dbr`、`runtime/inputs.json`（保留原官方产物名；缓存键已包含 `unixnu` 分区大小） |
| `images-<os>-<page>[-<ram>]` | 官方构建产物：`boot/boot*.img`、`payload/payload.img`、`kernel/kernel.macho`、`package.manifest.json`（保留原官方产物名） |
| `dualboot-images-<os>-<page>[-<ram>]` | **新增双系统引导镜像**：`boot-dualboot-<ram>gb.img`、对应 `.json` 报告、`SHA256SUMS`、`unixnu-patch.json`、`dualboot-build.json` |

## 本地自动构建脚本

```sh
cd /Users/apple/Developer/UniXNU-sheng/Sheng-XNU-DualBooter

# 自动拉取最新 UniXNU-sheng main、打 unixnu 补丁、官方构建、打包双系统引导镜像
./scripts/build-dualboot.sh --partition-gib 128 --ram all

# 常用选项
./scripts/build-dualboot.sh \
  --partition-gib 128 \
  --data-gib 108 \
  --os macos \
  --page-size 16k \
  --ram 12gb \
  --work-dir work \
  --output-dir dist
```

脚本流程：

- 先调用 `scripts/fetch-unixnu-sheng.sh` 拉取最新 `UniXNU/UniXNU-sheng` `main`（含递归子模块）到 `<work-dir>/UniXNU-sheng`。
- 若 `<work-dir>` 下没有 `UniXNU` / `NativeMetal` / `uefi-sheng`，自动拉取；也可用 `--unixnu DIR`、`--nativemetal DIR`、`--uefi DIR` 复用已有 checkout；`--refresh-deps` 强制重新拉取默认依赖目录。
- 调用 `tools/patch_unixnu_sheng.py` 写入 `unixnu` 几何与 Data 大小，再运行官方 `scripts/package.sh`。
- 默认使用官方固件流程提取的原厂 `boot.img`；`--stock-boot FILE` 可指定本地原厂 `boot.img` 替代该文件。刷新 `UniXNU-sheng` 时会保留已有 `.cache`（固件提取结果/proprietary 文件），已有缓存时无需重新下载约 7.6 GB 官方固件包；首次构建仍由官方固件 preflight 下载、校验并提取（归档提取后删除）。
- 编译 selector（`make selector`）并生成双系统镜像。输出目录：
  - `dist/seed/`：`data.dbr`、`inputs.json`
  - `dist/images/`：官方 `boot*.img`、`payload.img`、`kernel.macho`、`package.manifest.json`
  - `dist/dualboot/`：`boot-dualboot-*.img`、对应报告、`unixnu-patch.json`、`dualboot-build.json`、`SHA256SUMS`

依赖与官方构建一致（macOS + Xcode、Homebrew `llvm`/`lld`/`dtc`/`cmake`/`ninja` 等）；云端直接使用 `.github/workflows/package.yml` 即可。

## 双系统 `unixnu` 分区与刷写注意

- 本目录的脚本/工作流**只构建镜像，不会自动分区或刷机**。
- 基线分区方案：先在设备上用官方 `UniXNU/scripts/dual_sys/partition.py --size-gib N` 将 F2FS `userdata` 尾部缩容并创建 GPT 分区 `unixnu`（不改写 HyperOS `userdata` 内容）。`N` 必须与工作流 `macos_partition_gib` / 脚本 `--partition-gib` 一致。
- **不要把 macOS 根镜像、Data seed 刷到 `userdata`**：`userdata` 留给 HyperOS；官方脚本打印的 `fastboot flash userdata ...` 默认命令不能直接照抄，必须显式刷到 `unixnu`（例如 `fastboot flash unixnu <unixnu-root.img>`）。
- 若使用 `seed-data-grow.py --auto`，它默认读取设备 `partition-size:userdata`；本方案应改用显式 `--gib` 或 `--userdata-bytes`（对应 `unixnu` 分区容量），避免按 HyperOS `userdata` 大小生成。
- 双系统引导镜像写入当前活动槽 `boot_a`（或 `boot_b`，按 `current-slot`）后，默认仍从原厂 HyperOS 内核启动；选择 `UniXNU` 时跳入官方 UEFI 载荷，原厂 `boot.img` 可通过 `tools/pack_dual_boot.py unpack` 恢复用于回滚。
- 更换 `macos_partition_gib` 会改变 `unixnu` LBA、Data seed 大小和内核绑定；请使用同一次构建/同一组产物（相同产物前缀）并确保设备分区大小与构建输入一致，不要混用旧 boot 与新 seed。云端新生成的内核/引导镜像仍需真机验证，不能替代本目录 `out/boot-dualboot-12gb.img` 已完成的真机启动确认。

## 真机测试步骤（需要你执行）

先确认设备已解锁并处于 Fastboot，且已有可回滚的原厂 `boot.img`（上面的 ROM 路径或你自己的整分区备份）。

```sh
# 查看当前 slot（只读）
fastboot getvar current-slot

# 1) 优先临时测试：不写 boot_a/boot_b 分区
fastboot boot out/boot-dualboot-12gb.img
```

预期：重启后出现纯黑极简菜单，三张 256×256 图标（`HyperOS` / `UniXNU` / `Recovery`），图标底部有小字名称；默认选中 `UniXNU`（中间图标外有灰色圆角线框）；短按音量键在三项间切换（线框移动，同时取消倒计时）；按电源键启动选中项；不按音量键时约 5 秒自动启动当前项；底部深灰底轨上的白色进度条逐渐缩短，按键说明位于进度条下方；菜单出现前按住 Vol-Down 应进入 Fastboot。

```sh
# 2) 临时启动确认可用后，再持久写入当前活动槽的 boot 分区
#    如果 current-slot 是 b，把 boot_a 换成 boot_b
fastboot flash boot_a out/boot-dualboot-12gb.img

# 3) 回滚（任选其一）
fastboot flash boot_a "/Volumes/Untitled/解锁BL/sheng_images_OS3.0.306.0.WNXCNXM_16.0/images/boot.img"
# 或使用本工具解包恢复的原厂镜像：
fastboot flash boot_a out/stock-boot.unpacked.img
```

注意：

- 不要自动/批量 flash 其他分区；本方案只改变 `boot_a`（或当前活动槽 `boot`）。
- 本项目的 `out/boot-dualboot-12gb.img` 已实测可被 `fastboot boot` 临时启动（返回 `Booting OKAY / Finished`，不写分区）；同设备上官方 `/Users/apple/Developer/UniXNU/boot-12gb.img` 曾返回 `Unrecognized command boot`，临时验证请直接用本项目产物。不要把 `out/boot-dualboot-12gb.img` 刷到 `boot_b`（除非当前 slot 就是 b）。
- 如果菜单能显示但颜色/方向/位置不对，优先记录实际现象（截图/照片），这是 framebuffer 参数需要真机校准；如果按键不响应，记录菜单是否仍能 5 秒自动启动，以判断是 PON 位定义还是其他问题。

## 已验证与待真机验证

**已在主机验证：**

- selector：零重定位、仅单 `.text` 段、无 FP/SIMD、`_start` 在偏移 0、体积 `64,316 B`（含 8 KiB 零栈与 46,272 B 图标/文字资源）、包含 `PIANO-UEFI-SEL1` 元数据。
- 主机单测：`bootflag.h` 全 256 值/全部请求、FDT 严格解析、三菜单项去抖/循环选择、上次启动项记忆写回策略、SDAM restart reason 字节编码、打包器合成镜像往返与错误路径、`unixnu` 补丁几何/幂等/错误路径及工作流/脚本检查（19,400 项主机断言 + 5 项打包单测 + 7 项自动化单测全部通过）。
- 真实输入打包：原厂 `boot.img` 47,577,600 B 内核 + 官方 `boot-12gb.img` 提取的 73,683,280 B 载荷 + 140,142 B DTB；产物 `92,663,808 B`；verify 通过；unpack 后原厂内核与打包输入逐字节一致（ROM 挂载时已与原 ROM 比对一致）。
- 官方 DTB 含 `cont_splash_region`；载荷含 `_FVH` 与 `UNXNFAT1`。

**尚未真机验证（首次上机重点观察）：**

- ABL `cont_splash` framebuffer 在 sheng 上的实际方向/像素格式与 stride 是否确为 `3048x2032`、BGRA8888、`12192 B/行`（当前按面板 native 参数实现，`menu_config.h` 可调）。
- PON `0x013 INT_RT_STS` bit7 是否确实对应电源键（bit6 Vol-Down、GPIO6 bit0 Vol-Up 已沿用原 selector 验证过的定义）。
- ABL 是否接受“原厂内核 + selector + 官方载荷整体 gzip + 官方 DTB”的 v4 镜像格式（原厂与官方各自已验证 gzip+DTB 路径；本方案是组合路径）。
- 官方 `BootShim` 放在新偏移后读取内嵌 `UNXNFAT1` 载荷及后续 UEFI 启动是否正常（BootShim 使用 `_Payload` 相对地址，理论上与偏移无关，需实机确认）。
- 用户实机已确认 `fastboot boot out/boot-dualboot-12gb.img` 返回 `Booting OKAY / Finished`（临时启动路径可用，未写分区）；官方 `boot-12gb.img` 在该设备上曾返回 `Unrecognized command boot`。

## 许可

本目录代码基于 BSD-2-Clause-Patent 的 sheng selector 契约；详见 `LICENSE` 与 `NOTICE.md`。
