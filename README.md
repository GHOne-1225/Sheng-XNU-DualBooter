# Sheng-XNU-DualBooter
[中文](README_zh.md)

HyperOS + UniXNU dual-boot boot selector for Xiaomi Pad 6S Pro (`sheng`, SM8550).

![Sheng-XNU-DualBooter boot menu preview (HyperOS selected)](preview.jpg)

## Build the boot image

1. **Fork this project** to your GitHub account.
2. Open **Actions → package-dualboot → Run workflow** in your repository.
3. Fill in the parameters and click **Run workflow**:
   - `macos_partition_gib`: size of the `unixnu` partition reserved for macOS, in GiB; minimum `64`, default `128`.
   - `ram`: choose the memory variant, `all` (8gb / 12gb / 16gb) or a single variant.
   - Leave the other options at their defaults.
4. Wait for the workflow to finish, then download the artifact from this run's **Artifacts**:
   - `dualboot-images-...`: dual-boot boot images, containing the corresponding `boot-dualboot-<ram>gb.img`.
5. Put the device into Fastboot mode, then test and flash (choose the variant matching the device RAM; the examples use 12gb, replace the file for 8gb / 16gb):

	```sh
	# First test boot temporarily without writing any partition:
	fastboot boot boot-dualboot-12gb.img

	# After confirming it boots normally, you can flash it; first check the current slot:
	fastboot getvar current-slot

	# If it returns `current-slot: a`, run:
	fastboot flash boot_a boot-dualboot-12gb.img

	# If it returns `current-slot: b`, run:
	fastboot flash boot_b boot-dualboot-12gb.img

	# Reboot the device
	fastboot reboot
	```

## Create the userdata image

Requires Python 3.11+ and the `ipsw` tool (install it with `brew install blacktop/tap/ipsw`).

1. Prepare the matching IPSW (for example `UniversalMac_27.3_26C5035r_Restore.ipsw`).

2. In the `Sheng-XNU-DualBooter` directory, prepare the official repositories:

	```sh
	git clone --depth 1 https://github.com/UniXNU/UniXNU.git
	git clone --depth 1 https://github.com/UniXNU/UniXNU-sheng.git
	```

3. Generate the root image (default `128 GiB`):

	```sh
	python3 tools/make_unixnu_root.py \
	  --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw
	```

	Or use the `--partition-gib` option to specify the size (must match the `macos_partition_gib` used when building the boot image):

	```sh
	python3 tools/make_unixnu_root.py \
	  --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw \
	  --partition-gib 192
	```

4. The generated `unixnu-root.img` is in the `Sheng-XNU-DualBooter` directory. Flash it to the device's `unixnu` partition:

	```sh
	fastboot flash unixnu unixnu-root.img
	```

===

- **This repository has no affiliation with Xiaomi or Apple, and it does not contain any binary files from Xiaomi or Apple.**
