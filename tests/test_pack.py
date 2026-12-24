#!/usr/bin/env python3
"""Host unit tests for tools/pack_dual_boot.py using synthetic inputs."""
from __future__ import annotations

from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import pack_dual_boot as pdb  # noqa: E402


def make_stock_boot() -> bytes:
    kernel = bytearray(0x8000)
    kernel[:2] = b"MZ"
    kernel[56:60] = b"ARMd"
    struct.pack_into("<I", kernel, 4, 0x14000040)  # B +0x100
    struct.pack_into("<QQQ", kernel, 8, 0, 0x10000, 0)  # text_offset, image_size, flags
    kernel[0x104:0x108] = b"\xc0\x03\x5f\xd6"  # RET at target

    header = bytearray(pdb.PAGE)
    header[:8] = b"ANDROID!"
    struct.pack_into("<4I", header, 8, len(kernel), 0, 0x1C000123, pdb.V4_HEADER_SIZE)
    struct.pack_into("<I", header, 40, 4)
    return bytes(header) + bytes(kernel)


def make_selector() -> bytes:
    buf = bytearray(0x4000)
    meta = 0x90
    buf[meta : meta + len(pdb.META_MAGIC)] = pdb.META_MAGIC
    buf[meta + 80 : meta + 96] = pdb.SEL_TAG
    args_off = meta + 96
    buf[args_off : args_off + len(pdb.SELECTOR_ARGS)] = pdb.SELECTOR_ARGS
    return bytes(buf)


def make_payload() -> bytes:
    payload = bytearray(0x4000)
    struct.pack_into("<II", payload, 0, 0x10000a81, 0x14000004)
    struct.pack_into("<Q", payload, 8, 0xA7100000)
    struct.pack_into("<Q", payload, 16, len(payload))
    payload[56:60] = b"ARM\x64"
    payload[0x200:0x204] = b"_FVH"
    payload[0x2000:0x2008] = b"UNXNFAT1"
    return bytes(payload)


def make_dtb() -> bytes:
    body = b"cont_splash_region"
    total = 40 + len(body)
    hdr = bytearray(40)
    hdr[:4] = pdb.DTB_MAGIC
    struct.pack_into(">I", hdr, 4, total)
    return bytes(hdr) + body


class PackDualBootTests(unittest.TestCase):
    def test_pack_verify_and_unpack_lossless(self) -> None:
        stock = make_stock_boot()
        selector = make_selector()
        payload = make_payload()
        dtb = make_dtb()

        image, info = pdb.pack_image(stock, selector, payload, dtb)
        self.assertLessEqual(len(image), pdb.UNSIGNED_LIMIT)
        self.assertEqual(info["selector_offset"], 0x10000)
        self.assertEqual(info["uefi_offset"] % 0x10000, 0)
        self.assertEqual(info["uefi_bytes"], len(payload))

        verified = pdb.verify_image(image)
        self.assertEqual(verified["boot_image_sha256"], info["boot_image_sha256"])
        self.assertEqual(verified["dtb_bytes"], len(dtb))
        self.assertEqual(verified["orig_code1"], 0x14000040)
        self.assertTrue(verified["has_splash_region_label"])

        recovered = pdb.unpack_stock_boot(image)
        self.assertEqual(recovered[:8], b"ANDROID!")
        orig_ksize = struct.unpack_from("<I", stock, 8)[0]
        self.assertEqual(struct.unpack_from("<I", recovered, 8)[0], orig_ksize)
        self.assertEqual(recovered[pdb.PAGE : pdb.PAGE + orig_ksize],
                         stock[pdb.PAGE : pdb.PAGE + orig_ksize])

    def test_selector_metadata_must_be_zero(self) -> None:
        bad = bytearray(make_selector())
        bad[0x90 + 16] = 1
        with self.assertRaises(pdb.PackError):
            pdb.pack_image(make_stock_boot(), bytes(bad), make_payload(), make_dtb())

    def test_selector_size_limit(self) -> None:
        bad = bytearray(make_selector()) + bytearray(0x10000)
        with self.assertRaises(pdb.PackError):
            pdb.pack_image(make_stock_boot(), bytes(bad), make_payload(), make_dtb())

    def test_reject_missing_splash_dtb(self) -> None:
        bad_dtb = bytearray(make_dtb())
        bad_dtb[40:] = b"X" * (len(bad_dtb) - 40)
        with self.assertRaises(pdb.PackError):
            pdb.pack_image(make_stock_boot(), make_selector(), make_payload(), bytes(bad_dtb))

    def test_truncated_image_rejected(self) -> None:
        image, _ = pdb.pack_image(make_stock_boot(), make_selector(), make_payload(), make_dtb())
        with self.assertRaises(pdb.PackError):
            pdb.verify_image(image[:-1])


if __name__ == "__main__":
    unittest.main()
