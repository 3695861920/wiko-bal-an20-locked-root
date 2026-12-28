#!/usr/bin/env python3
"""
Reproduce the WIKO BAL-AN20 (MT6833) locked-state root patch chain
from the stock firmware dump in this repository.

Requires:
  - pwnage24mtk (parse-part-img.py / sign_mtk_cert.py / build-part-img.py / verify_mtk_image.py)
  - avbtool (AOSP external/avb)
  - openssl
  - your own RSA-2048 key pair (NOT included in this repo)

Usage:
  python3 reproduce_patches.py --stock-dir . --pwnage-dir /path/to/pwnage24mtk \
      --key /path/to/our.key --out /path/to/output

The script prints the exact commands; it does not silently modify the stock dump.
"""

import argparse
import os
import subprocess
import sys

STOCK = [
    "lk.img", "boot.img", "ramdisk.img", "vbmeta.img",
    "vbmeta_system.img", "recovery_vbmeta.img", "erecovery_vbmeta.img",
]

# chain descriptors whose pubkey we replace with our own AVB key
SELF_CHAINS = {
    "boot", "ramdisk", "vbmeta_system", "vbmeta_vendor", "vbmeta_odm",
    "vbmeta_cust", "vbmeta_hw_product",
}

# LK data-area offsets (file offsets in the lk sub-image)
LK_AVB_ROOT_OFF = 0x1B59B0
LK_AVB_ROOT_LEN = 256


def run(cmd, cwd=None):
    print("+", " ".join(cmd))
    subprocess.run(cmd, cwd=cwd, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stock-dir", default=".")
    ap.add_argument("--pwnage-dir", required=True)
    ap.add_argument("--key", required=True, help="your own RSA-2048 PEM private key")
    ap.add_argument("--out", default="out")
    args = ap.parse_args()

    for f in STOCK:
        p = os.path.join(args.stock_dir, f)
        if not os.path.isfile(p):
            sys.exit(f"missing stock image: {p}")
    if not os.path.isfile(args.key):
        sys.exit(f"missing key: {args.key}")

    os.makedirs(args.out, exist_ok=True)

    # 1. Extract the stock LK sub-image
    split = os.path.join(args.out, "lk_split")
    os.makedirs(split, exist_ok=True)
    run(["python3", os.path.join(args.pwnage_dir, "parse-part-img.py"),
         os.path.join(args.stock_dir, "lk.img"), "--split", "-o", split])

    # 2. Patch LK AVB trusted public key (256B modulus) with our own key
    print(f"""
# Insert your 256-byte RSA modulus (big-endian, without ASN.1 header) at
# the LK sub-image offset 0x{LK_AVB_ROOT_OFF:X} ({LK_AVB_ROOT_LEN} bytes):

  python3 - <<'PY'
  import hashlib
  d = bytearray(open('{split}/lk.bin', 'rb').read())
  modulus = ...  # 256 bytes from your own_avb.pub[8:264]
  d[0x{LK_AVB_ROOT_OFF:X}:0x{LK_AVB_ROOT_OFF + LK_AVB_ROOT_LEN:X}] = modulus
  open('{split}/lk_patched.bin', 'wb').write(d)
  PY

# 3. Wrap CERT2 with the legacy nested fake structure (bypass_mode=1)
  python3 {args.pwnage_dir}/sign_mtk_cert.py {split}/lk_patched.bin \\
      -w --legacy -o {split}/lk_legacy.bin
  python3 {args.pwnage_dir}/verify_mtk_image.py {split}/lk_legacy.bin
  python3 {args.pwnage_dir}/build-part-img.py replace {args.stock_dir}/lk.img \\
      --name lk --file {split}/lk_legacy.bin -o {args.out}/lk_clean_root_legacy_full.img
""")

    # 4. Re-sign boot and ramdisk with Magisk 28.1 patches, then AVB self-sign
    print(f"""
# 4. Patch BOTH boot.img AND ramdisk.img with Magisk 28.1 on-device, then:
  avbtool erase_footer --image boot_28.img
  avbtool add_hash_footer --image boot_28.img --partition_size 33554432 \\
      --partition_name boot --key {args.key} --algorithm SHA256_RSA2048

  avbtool erase_footer --image ramdisk_28.img
  avbtool add_hash_footer --image ramdisk_28.img --partition_size 2097152 \\
      --partition_name ramdisk --key {args.key} --algorithm SHA256_RSA2048

# 5. Re-sign vbmeta keeping ALL stock chain descriptors (see docs/LOCKED_ROOT_RESEARCH.md)
#    Only the 7 self-signed chains in {sorted(SELF_CHAINS)} get our public key.
""")


if __name__ == "__main__":
    main()
