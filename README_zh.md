# Sheng-XNU-DualBooter
[English](README.md)

Xiaomi Pad 6S Pro（`sheng`，SM8550）澎湃OS + UniXNU 双启动引导器。

![Sheng-XNU-DualBooter 启动菜单预览（选中 HyperOS）](preview.jpg)

## 构建 boot 镜像

1. **Fork 本项目** 到你的 GitHub 账号。
2. 打开仓库的 **Actions → package-dualboot → Run workflow**。
3. 填写参数后点击 **Run workflow**：
   - `macos_partition_gib`：留给 macOS 的 `unixnu` 分区大小，单位为 GiB，最小 `64`，默认 `128`。
   - `ram`：选择要构建的内存版本 `all`（8gb / 12gb / 16gb）或单个版本。
   - 其余选项保持默认即可。
4. 等待工作流构建完成，在本次运行的 **Artifacts** 中下载：
   - `dualboot-images-...`：双系统引导镜像，包含对应的 `boot-dualboot-<ram>gb.img`。
5. 设备进入 Fastboot 模式后测试并写入（按设备内存选择对应版本，下面以 12gb 为例；8gb / 16gb 请换成对应文件）：

	```sh
    #先临时启动测试，不写入任何分区：
    fastboot boot boot-dualboot-12gb.img
    
    # 确认启动正常后可选永久写入 boot 分区，先查看当前槽位：
    fastboot getvar current-slot

    # 如果返回 `current-slot: a`，执行：
    fastboot flash boot_a boot-dualboot-12gb.img

    # 如果返回 `current-slot: b`，执行：
    fastboot flash boot_b boot-dualboot-12gb.img

    # 重启设备
    fastboot reboot
    ```

## 创建 userdata 镜像

需要 Python 3.11+ 及 `ipsw` 工具（使用 `brew install blacktop/tap/ipsw` 命令进行安装）  

1. 准备对应版本的 IPSW（例如 `UniversalMac_27.3_26C5035r_Restore.ipsw`）  

2. 在 `Sheng-XNU-DualBooter` 目录下准备官方仓库：

	```sh
	git clone --depth 1 https://github.com/UniXNU/UniXNU.git
	git clone --depth 1 https://github.com/UniXNU/UniXNU-sheng.git
	```

3. 生成根镜像（默认 `128 GiB`）：

	```sh
	python3 tools/make_unixnu_root.py \
	  --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw
	```

	或使用 `--partition-gib` 参数指定生成大小（需与生成 boot 镜像时填写的 `macos_partition_gib` 一致）：
	
	```sh
	python3 tools/make_unixnu_root.py \
	  --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw \
	  --partition-gib 192
	```

4. 生成的 `unixnu-root.img` 在 `Sheng-XNU-DualBooter` 目录中，刷入设备的 `unixnu` 分区：

	```sh
	fastboot flash unixnu unixnu-root.img
	```

===

- **本仓库与 Xiaomi 和 Apple 没有任何关系, 亦不包含任何来自 Xiaomi 和 Apple 的二进制文件.**
