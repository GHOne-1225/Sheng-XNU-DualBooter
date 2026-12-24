#!/usr/bin/env python3
"""Pack, verify and unpack the sheng pre-UEFI dual-boot Android boot v4 image.

Layout of the produced boot_a image:

    ANDROID! v4 header (stock header, kernel_size updated, ramdisk_size=0)
    gzip( stock HyperOS kernel + selector + official BootShim/FD/UNXNFAT1 )
    + official sheng DTB (cont_splash_region 0xB8000000 + 0x02B00000)

The selector branches from the stock Linux Image's second instruction and
either restores the original branch (HyperOS) or jumps to the embedded
official UEFI payload. The official payload is copied verbatim from a released
`boot-<ram>gb.img`; the appended DTB is also copied verbatim.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STOCK = Path(
    "/Volumes/Untitled/解锁BL/sheng_images_OS3.0.306.0.WNXCNXM_16.0/images/boot.img"
)
DEFAULT_OFFICIAL = Path("/Users/apple/Developer/UniXNU/boot-12gb.img")
DEFAULT_SELECTOR = ROOT / "firmware" / "selector" / "build" / "selector.bin"
DEFAULT_OUTPUT = ROOT / "out" / "boot-dualboot-12gb.img"
DEFAULT_REPORT = ROOT / "out" / "report.json"

PAGE = 4096
V4_HEADER_SIZE = 1584
META_MAGIC = b"PIANO-UEFI-SEL1\0"
SEL_TAG = b"PIANO-SW-SEL-V1\0"
SELECTOR_ARGS = b"bootmonitor.bootmode=recovery\0bootmonitor.bootmode=poweroff_cg\0"
SELECTOR_STACK = 8192
SELECTOR_LIMIT = 65536
BRANCH_RANGE = 1 << 27
ABL_KERNEL_BASE = 0xA8010000
KERNEL_RESERVED_END = 0xA8000000 + (256 << 20)
STOCK_PARTITION = 100663296  # 96 MiB boot_a/boot_b on sheng
UNSIGNED_LIMIT = STOCK_PARTITION - (1 << 20)  # keep 1 MiB margin
DTB_MAGIC = b"\xd0\x0d\xfe\xed"


class PackError(RuntimeError):
    pass


def align(n: int, a: int = PAGE) -> int:
    return (n + a - 1) // a * a


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def avb_orig_size(data: bytes) -> int:
    if len(data) < 64:
        return len(data)
    footer = data[-64:]
    if footer[:4] != b"AVBf":
        return len(data)
    _, _, orig, vb_off, vb_size = struct.unpack_from(">IIQQQ", footer, 4)
    if not (0 < orig <= vb_off and vb_off + vb_size <= len(data) - 64):
        raise PackError("Malformed AVB footer on stock boot image")
    return orig


def read_v4_boot(data: bytes, what: str = "image") -> dict:
    if len(data) < PAGE or data[:8] != b"ANDROID!":
        raise PackError(f"{what}: not a valid ANDROID! boot image")
    kernel_size, ramdisk_size, os_version, header_size = struct.unpack_from("<4I", data, 8)
    version = struct.unpack_from("<I", data, 40)[0]
    if version != 4 or header_size != V4_HEADER_SIZE:
        raise PackError(
            f"{what}: expected Android boot header v4 ({V4_HEADER_SIZE} B), "
            f"got v{version} ({header_size} B)"
        )
    sig_size = struct.unpack_from("<I", data, V4_HEADER_SIZE - 4)[0]
    kernel_off = PAGE
    ramdisk_off = kernel_off + align(kernel_size)
    sig_off = ramdisk_off + align(ramdisk_size)
    end = sig_off + align(sig_size)
    if end > len(data):
        raise PackError(f"{what}: boot image truncated: need {end} B, have {len(data)} B")
    return {
        "header": bytearray(data[:header_size]),
        "kernel": data[kernel_off : kernel_off + kernel_size],
        "ramdisk": data[ramdisk_off : ramdisk_off + ramdisk_size],
        "kernel_size": kernel_size,
        "ramdisk_size": ramdisk_size,
        "sig_size": sig_size,
        "os_version": os_version,
        "end": end,
    }


def gunzip_with_trailer(section: bytes, what: str) -> tuple[bytes, bytes]:
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = dec.decompress(section)
        out += dec.flush()
    except zlib.error as exc:
        raise PackError(f"{what}: gzip decompression failed: {exc}") from exc
    if not dec.eof:
        raise PackError(f"{what}: gzip stream did not terminate")
    if dec.unconsumed_tail:
        raise PackError(f"{what}: gzip stream has unconsumed trailing bytes")
    return out, dec.unused_data


def validate_dtb(dtb: bytes, what: str = "DTB") -> None:
    if len(dtb) < 40 or dtb[:4] != DTB_MAGIC:
        raise PackError(f"{what}: missing FDT magic")
    total = struct.unpack_from(">I", dtb, 4)[0]
    if total != len(dtb):
        raise PackError(f"{what}: FDT total size {total} != appended length {len(dtb)}")


def validate_official_payload(payload: bytes, what: str = "official UEFI payload") -> None:
    if len(payload) < 64:
        raise PackError(f"{what}: too small ({len(payload)} B)")
    if payload[56:60] != b"ARM\x64":
        raise PackError(f"{what}: missing BootShim ARM64 header magic")
    _, code1 = struct.unpack_from("<II", payload, 0)
    if (code1 >> 26) != 0b000101:
        raise PackError(f"{what}: BootShim header instruction 1 is not an AArch64 B branch")
    image_size = struct.unpack_from("<Q", payload, 16)[0]
    if image_size != len(payload):
        raise PackError(
            f"{what}: BootShim image_size {image_size} != payload length {len(payload)}"
        )
    if b"_FVH" not in payload:
        raise PackError(f"{what}: SILICIUM_UEFI firmware volume not found")
    if b"UNXNFAT1" not in payload:
        raise PackError(f"{what}: embedded UNXNFAT1 payload not found")


def extract_official(official_boot: bytes) -> tuple[bytes, bytes, dict]:
    orig_size = avb_orig_size(official_boot)
    boot = read_v4_boot(official_boot[:orig_size], "official boot image")
    if boot["ramdisk_size"] != 0:
        raise PackError("official boot image: expected empty Android ramdisk slot")
    wrapped, dtb = gunzip_with_trailer(boot["kernel"], "official boot kernel")
    validate_official_payload(wrapped)
    validate_dtb(dtb, "official appended DTB")
    if b"cont_splash_region" not in dtb:
        raise PackError("official DTB lacks cont_splash_region; cannot provide selector framebuffer")
    return wrapped, dtb, {
        "official_container_bytes": len(official_boot),
        "official_kernel_section_bytes": len(boot["kernel"]),
        "official_payload_bytes": len(wrapped),
        "official_payload_sha256": sha256_bytes(wrapped),
        "official_dtb_bytes": len(dtb),
        "official_dtb_sha256": sha256_bytes(dtb),
    }


def validate_selector(selector: bytes) -> int:
    if not (SELECTOR_STACK < len(selector) <= SELECTOR_LIMIT) or (len(selector) % 4) != 0:
        raise PackError(f"invalid selector binary size: {len(selector)}")
    m = selector.find(META_MAGIC)
    if m < 0 or selector.find(META_MAGIC, m + 1) >= 0:
        raise PackError("selector must contain exactly one PIANO-UEFI-SEL1 metadata block")
    if m % 16:
        raise PackError("selector metadata block is not 16-byte aligned")
    if selector[m + 80 : m + 96] != SEL_TAG:
        raise PackError("selector version tag mismatch (expected PIANO-SW-SEL-V1)")
    if any(selector[m + 16 : m + 80]):
        raise PackError("selector metadata fields must be zero before packing")
    args_off = m + 96
    args_end = args_off + len(SELECTOR_ARGS)
    if selector[args_off:args_end] != SELECTOR_ARGS:
        raise PackError("selector bootmode args mismatch")
    stack_off = align(args_end, 16)
    if stack_off + SELECTOR_STACK > len(selector):
        raise PackError("selector stack exceeds binary bounds")
    if any(selector[stack_off : stack_off + SELECTOR_STACK]):
        raise PackError("selector stack area is not zero-filled")
    return m


def wrap_kernel(stock_kernel: bytes, selector: bytes, payload: bytes) -> tuple[bytes, dict]:
    if len(stock_kernel) < 64 or stock_kernel[:2] != b"MZ" or stock_kernel[56:60] != b"ARM\x64":
        raise PackError("stock kernel is not a raw ARM64 Linux Image (missing MZ / ARMd)")
    _, code1 = struct.unpack_from("<II", stock_kernel, 0)
    image_size, flags = struct.unpack_from("<QQ", stock_kernel, 16)
    if (code1 >> 26) != 0b000101:
        raise PackError(f"stock kernel second instruction {code1:#x} is not an AArch64 B branch")
    imm = code1 & 0x3FFFFFF
    if imm & 0x2000000:
        imm -= 0x4000000
    target_off = 4 + imm * 4
    if not (64 <= target_off <= len(stock_kernel) - 4):
        raise PackError(f"stock kernel branch target {target_off:#x} out of bounds")
    if image_size < len(stock_kernel) or (flags & 1):
        raise PackError("unsupported stock kernel image_size or big-endian flags")
    if META_MAGIC in stock_kernel:
        raise PackError("stock kernel already contains PIANO-UEFI-SEL1 metadata")

    m = validate_selector(selector)
    sel_off = align(image_size)
    uefi_off = align(sel_off + len(selector), 0x10000)
    end = uefi_off + len(payload)
    total = align(end)
    if sel_off - 4 >= BRANCH_RANGE:
        raise PackError(f"selector offset {sel_off:#x} exceeds +/-128 MiB B branch range")
    if ABL_KERNEL_BASE + total > KERNEL_RESERVED_END:
        raise PackError(
            f"combined kernel {total:#x} B exceeds ABL 256 MiB window "
            f"(end {ABL_KERNEL_BASE + total:#x})"
        )

    out = bytearray(total)
    out[: len(stock_kernel)] = stock_kernel
    out[sel_off : sel_off + len(selector)] = selector
    out[uefi_off:end] = payload
    meta_off = sel_off + m
    struct.pack_into(
        "<QIIQQQQQQ",
        out,
        meta_off + 16,
        sel_off,
        code1,
        image_size & 0xFFFFFFFF,
        image_size,
        uefi_off,
        len(payload),
        len(stock_kernel),
        0,
        0,
    )
    branch = 0x14000000 | ((sel_off - 4) // 4)
    struct.pack_into("<I", out, 4, branch)
    struct.pack_into("<Q", out, 16, total)

    # Lossless stock kernel recovery check.
    check = bytearray(out[: len(stock_kernel)])
    struct.pack_into("<I", check, 4, code1)
    struct.pack_into("<Q", check, 16, image_size)
    if bytes(check) != stock_kernel:
        raise PackError("internal error: stock kernel round-trip recovery failed")

    return bytes(out), {
        "selector_meta_offset": m,
        "selector_offset": sel_off,
        "selector_bytes": len(selector),
        "uefi_offset": uefi_off,
        "uefi_bytes": len(payload),
        "orig_kernel_bytes": len(stock_kernel),
        "orig_image_size": image_size,
        "orig_code1": code1,
        "wrapped_kernel_bytes": total,
        "raw_image_size": total,
    }


def pack_image(stock_boot: bytes, selector: bytes, payload: bytes, dtb: bytes) -> tuple[bytes, dict]:
    validate_official_payload(payload)
    validate_dtb(dtb)
    if b"cont_splash_region" not in dtb:
        raise PackError("appended DTB lacks cont_splash_region")

    orig_size = avb_orig_size(stock_boot)
    stock = read_v4_boot(stock_boot[:orig_size], "stock boot image")
    if stock["ramdisk_size"] != 0:
        raise PackError("stock boot image has a non-empty ramdisk; this packer expects sheng v4 ramdisk=0")

    wrapped, info = wrap_kernel(stock["kernel"], selector, payload)
    gz_kernel = gzip.compress(wrapped, compresslevel=9, mtime=0)
    kernel_section = gz_kernel + dtb

    # Verify the exact section ABL will see.
    unpacked, trailer = gunzip_with_trailer(kernel_section, "packed kernel")
    if unpacked != wrapped or trailer != dtb:
        raise PackError("internal error: gzip + appended DTB round-trip failed")

    header = bytearray(stock["header"])
    struct.pack_into("<I", header, 8, len(kernel_section))
    struct.pack_into("<I", header, 12, 0)
    struct.pack_into("<I", header, V4_HEADER_SIZE - 4, 0)
    image = bytes(header) + b"\0" * (PAGE - len(header)) + kernel_section
    if len(image) % PAGE:
        image += b"\0" * (PAGE - (len(image) % PAGE))
    if len(image) > UNSIGNED_LIMIT:
        raise PackError(
            f"combined boot image {len(image)} B ({len(image) / 1048576:.2f} MiB) "
            f"exceeds unsigned ceiling {UNSIGNED_LIMIT} B (95 MiB)"
        )

    info.update(
        {
            "gzip_kernel_bytes": len(gz_kernel),
            "dtb_bytes": len(dtb),
            "kernel_section_bytes": len(kernel_section),
            "boot_image_bytes": len(image),
            "boot_image_sha256": sha256_bytes(image),
            "dtb_sha256": sha256_bytes(dtb),
            "selector_sha256": sha256_bytes(selector),
            "payload_sha256": sha256_bytes(payload),
        }
    )
    return image, info


def verify_image(image: bytes) -> dict:
    if len(image) > STOCK_PARTITION:
        raise PackError(f"boot image {len(image)} B exceeds 96 MiB partition")
    boot = read_v4_boot(image, "combined image")
    if boot["ramdisk_size"] != 0:
        raise PackError("combined image has non-empty ramdisk slot")
    if boot["sig_size"] != 0:
        raise PackError("combined image has unexpected boot signature")
    if boot["end"] != len(image):
        raise PackError(f"combined image length {len(image)} != parsed end {boot['end']}")

    wrapped, dtb = gunzip_with_trailer(boot["kernel"], "combined kernel")
    validate_dtb(dtb, "combined appended DTB")
    if len(wrapped) < 64 or wrapped[:2] != b"MZ" or wrapped[56:60] != b"ARM\x64":
        raise PackError("combined kernel missing MZ/ARMd header")
    branch_insn = struct.unpack_from("<I", wrapped, 4)[0]
    image_size = struct.unpack_from("<Q", wrapped, 16)[0]
    if (branch_insn >> 26) != 0b000101:
        raise PackError(f"combined kernel instruction 1 is not B: {branch_insn:#x}")
    if image_size != len(wrapped):
        raise PackError(f"combined kernel image_size {image_size:#x} != wrapper size {len(wrapped):#x}")
    sel_off = 4 + ((branch_insn & 0x3FFFFFF) - (0x4000000 if branch_insn & 0x2000000 else 0)) * 4
    if not (64 <= sel_off < len(wrapped)):
        raise PackError(f"selector branch target {sel_off:#x} out of range")

    m = wrapped.find(META_MAGIC, sel_off, min(len(wrapped), sel_off + SELECTOR_LIMIT))
    if m < 0:
        raise PackError("selector metadata PIANO-UEFI-SEL1 not found")
    if m % 16:
        raise PackError("selector metadata is not 16-byte aligned")
    if wrapped[m + 80 : m + 96] != SEL_TAG:
        raise PackError("selector tag PIANO-SW-SEL-V1 mismatch")
    (
        sel_field,
        orig_code1,
        image_size_lo,
        orig_image_size,
        uefi_off,
        uefi_size,
        orig_kernel_size,
        esp_off,
        esp_size,
    ) = struct.unpack_from("<QIIQQQQQQ", wrapped, m + 16)
    if sel_field != sel_off:
        raise PackError(f"selector_offset {sel_field:#x} != branch target {sel_off:#x}")
    if (orig_code1 >> 26) != 0b000101:
        raise PackError("stored original kernel instruction 1 is not B")
    if (orig_image_size & 0xFFFFFFFF) != image_size_lo:
        raise PackError("inconsistent original image_size_lo")
    if orig_image_size < orig_kernel_size or orig_kernel_size > len(wrapped):
        raise PackError("invalid original kernel size metadata")
    if esp_off != 0 or esp_size != 0:
        raise PackError("unexpected ESP payload metadata")
    if not (sel_off < uefi_off and uefi_off + uefi_size <= len(wrapped)):
        raise PackError("UI payload span outside combined kernel")

    args_off = m + 96
    if wrapped[args_off : args_off + len(SELECTOR_ARGS)] != SELECTOR_ARGS:
        raise PackError("selector bootmode args missing in packed selector")
    stack_off = align(args_off + len(SELECTOR_ARGS), 16)
    if stack_off + SELECTOR_STACK > len(wrapped):
        raise PackError("selector stack outside combined kernel")
    if any(wrapped[stack_off : stack_off + SELECTOR_STACK]):
        raise PackError("selector stack area is not zero-filled")

    payload = wrapped[uefi_off : uefi_off + uefi_size]
    validate_official_payload(payload)
    if len(image) > UNSIGNED_LIMIT:
        raise PackError(f"combined image {len(image)} B exceeds 95 MiB unsigned ceiling")

    return {
        "boot_image_bytes": len(image),
        "boot_image_sha256": sha256_bytes(image),
        "kernel_section_bytes": len(boot["kernel"]),
        "gzip_kernel_bytes": len(boot["kernel"]) - len(dtb),
        "dtb_bytes": len(dtb),
        "dtb_sha256": sha256_bytes(dtb),
        "has_splash_region_label": b"cont_splash_region" in dtb,
        "wrapped_kernel_bytes": len(wrapped),
        "selector_offset": sel_off,
        "selector_meta_offset": m,
        "uefi_offset": uefi_off,
        "uefi_bytes": uefi_size,
        "uefi_sha256": sha256_bytes(payload),
        "orig_kernel_bytes": orig_kernel_size,
        "orig_image_size": orig_image_size,
        "orig_code1": orig_code1,
    }


def unpack_stock_boot(image: bytes) -> bytes:
    info = verify_image(image)
    boot = read_v4_boot(image, "combined image")
    wrapped, _ = gunzip_with_trailer(boot["kernel"], "combined kernel")
    kernel = bytearray(wrapped[: info["orig_kernel_bytes"]])
    struct.pack_into("<I", kernel, 4, info["orig_code1"])
    struct.pack_into("<Q", kernel, 16, info["orig_image_size"])
    header = bytearray(boot["header"])
    struct.pack_into("<I", header, 8, len(kernel))
    struct.pack_into("<I", header, 12, 0)
    struct.pack_into("<I", header, V4_HEADER_SIZE - 4, 0)
    out = bytes(header) + b"\0" * (PAGE - len(header)) + bytes(kernel)
    if len(out) % PAGE:
        out += b"\0" * (PAGE - (len(out) % PAGE))
    return out


def file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_pack(args: argparse.Namespace) -> int:
    stock_path, official_path, selector_path = args.stock_boot, args.official_boot, args.selector
    if args.stock_boot == DEFAULT_STOCK and not stock_path.is_file():
        fallback = ROOT / "out" / "stock-boot.unpacked.img"
        if fallback.is_file():
            stock_path = fallback
            print(f"note: ROM stock image not mounted, using verified fallback {fallback}")
    for label, path in (("stock boot", stock_path), ("official boot", official_path), ("selector", selector_path)):
        if not path.is_file():
            raise PackError(f"{label} not found: {path}")
    stock_boot = stock_path.read_bytes()
    official_boot = official_path.read_bytes()
    selector = selector_path.read_bytes()
    payload, dtb, official_info = extract_official(official_boot)
    image, info = pack_image(stock_boot, selector, payload, dtb)
    verified = verify_image(image)
    if verified["boot_image_sha256"] != info["boot_image_sha256"]:
        raise PackError("internal error: verification hash mismatch")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(image)
    report = {
        "schema": "unxnu-sheng-preuefi-dualboot-v1",
        "output": str(args.output),
        "verified": True,
        "hardware_tested": False,
        "sources": {
            "stock_boot": {
                "path": str(stock_path),
                "bytes": len(stock_boot),
                "sha256": sha256_bytes(stock_boot),
            },
            "official_boot": {
                "path": str(official_path),
                "bytes": len(official_boot),
                "sha256": sha256_bytes(official_boot),
            },
            "selector": {
                "path": str(selector_path),
                "bytes": len(selector),
                "sha256": sha256_bytes(selector),
            },
        },
        "official_extracted": official_info,
        "layout": info,
        "verified_image": verified,
        "notes": [
            "Official UEFI payload and appended DTB are copied byte-for-byte from official_boot.",
            "Host verification covers container, gzip, metadata, selector stack and lossless stock kernel recovery.",
            "Real-device framebuffer orientation/stride, key EV bits and ABL acceptance remain to be tested on hardware.",
        ],
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(
        f"PACKED {args.output}: {len(image)} bytes ({len(image) / 1048576:.2f} MiB), "
        f"selector@{info['selector_offset']:#x}, uefi@{info['uefi_offset']:#x}+{info['uefi_bytes']}, "
        f"dtb={len(dtb)} B, sha256={info['boot_image_sha256']}"
    )
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    info = verify_image(args.image.read_bytes())
    print(f"VERIFIED {args.image}:")
    print(json.dumps(info, indent=2))
    return 0


def cmd_unpack(args: argparse.Namespace) -> int:
    stock = unpack_stock_boot(args.image.read_bytes())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(stock)
    print(f"UNPACKED stock boot ({len(stock)} bytes) -> {args.output}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_pack = sub.add_parser("pack", help="build combined boot_a image")
    p_pack.add_argument("--stock-boot", type=Path, default=DEFAULT_STOCK)
    p_pack.add_argument("--official-boot", type=Path, default=DEFAULT_OFFICIAL)
    p_pack.add_argument("--selector", type=Path, default=DEFAULT_SELECTOR)
    p_pack.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT)
    p_pack.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    p_pack.set_defaults(func=cmd_pack)

    p_ver = sub.add_parser("verify", help="verify a combined boot_a image")
    p_ver.add_argument("image", type=Path)
    p_ver.set_defaults(func=cmd_verify)

    p_unp = sub.add_parser("unpack", help="recover stock boot image for rollback")
    p_unp.add_argument("image", type=Path)
    p_unp.add_argument("-o", "--output", type=Path, required=True)
    p_unp.set_defaults(func=cmd_unpack)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except PackError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
