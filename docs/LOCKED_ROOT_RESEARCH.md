# WIKO BAL-AN20 (MT6833) 救砖与 Locked 状态下 Root 全过程

> 面向研究、恢复与适配。目标设备：WIKO Hi畅享70 Pro 5G (BAL-AN20)，MediaTek MT6833 / Dimensity 700，Android 14，内核 4.14.186+，A-only 分区布局。
>
> 本文记录从「UFS boot LUN 头损坏、卡死 BROM」到「`flash.locked=1` 且取得 Magisk 28.1 root」的完整链路，所有关键结论均由真机读回验证。

---

## 0. 结果摘要

| 项目 | 最终状态 |
|------|----------|
| 开机 | `sys.boot_completed=1` |
| Root | Magisk `28.1:MAGISK:R (28100)`，`su -c id` → `uid=0(root) context=u:r:magisk:s0` |
| Bootloader 状态 | `ro.boot.flash.locked=1`、`verifiedbootstate=green`、`vbmeta.device_state=locked` |
| 数据保护 | 全程未擦 `userdata` / `metadata`，`tee1` 保持原厂 |
| 关键特征 | 在 **locked** 状态下同时通过 PL 与 AVB 校验并取得 root |

---

## 1. 分区布局要点

GPT 位于 UFS LU0，**逻辑块大小 4096 字节**（非 512），GPT 项表从 LBA 的字节偏移由 `512B LBA × 512` 换算，分区起始/结束 LBA 直接乘 4096 得字节偏移。

关键分区偏移：

| 分区 | 起始偏移 | 大小 |
|------|----------|------|
| `seccfg` | `0x9000000` | `0x800000` |
| `misc` | `0x17900000` | `0x200000` |
| `recovery_vbmeta` | `0x24880000` | `0x100000` |
| `erecovery_vbmeta` | `0x24980000` | `0x100000` |
| `vbmeta` | `0x24A80000` | `0x100000` |
| `lk` | `0x24B80000` | `0x300000` |
| `dtbo` | `0x3F580000` | `0x800000` |
| `boot` | `0x3FD80000` | `0x2000000` |
| `vendor_boot` | `0x41D80000` | `0x4000000` |
| `ramdisk` | `0x46580000` | `0x200000` |
| `vbmeta_system` | `0x46780000` | `0x100000` |
| `vbmeta_vendor` | `0x46880000` | `0x100000` |
| `vbmeta_odm` | `0x46980000` | `0x100000` |
| `vbmeta_cust` | `0x46A80000` | `0x100000` |
| `vbmeta_hw_product` | `0x46B80000` | `0x100000` |

USB PID 速查：
- `0e8d:0003` = BROM
- `0e8d:2000` = preloader VCOM
- `0e8d:2001` = DA
- `0bb4:0c01` = fastboot
- `12d1:107f` = Android/ADB

---

## 2. 前提：boot1/boot2 保持原厂即可

本文档的 root 流程**不需要修改或重刷 Preloader**。只要 UFS boot1/boot2 LUN 的前 `0x1000` 字节（`UFS_BOOT` + `BRLYT` 头，声明 PL 起点 `0x1000`）与原厂 PL 完好，设备即可正常进入 BROM/DA 并继续后续步骤。

> 附录（事故记录）：研究初期曾误将 PL 直接写到 boot LUN 的 `0x0`，覆盖了 `UFS_BOOT`/`BRLYT` 头导致卡死 BROM；修复方法是 `rb_boot2[0:0x1000] + preloader_real.bin` 补齐回 `0x81000`。这属于操作失误的恢复，不是 root 流程的一部分，正常操作无需触碰 boot1/boot2。

---

## 3. 第一步：PL 证书校验与 legacy 嵌套假结构

### 3.1 校验层次

MTK 启动链中，PL 对 LK 等镜像做两层校验：

1. **CERT1 根公钥与 efuse 比对**（不可修改）
2. **CERT1 / CERT2 的 RSA-PSS 签名 + CERT2 中的 image header/data hash**

在 `seccfg = 3`（unlocked）时 PL 跳过 CERT1/CERT2 校验；在 `seccfg = 4`（locked）时严格校验。

### 3.2 两种 ASN.1 解析漏洞玩法的实测对比

参考 `pwnage24mtk`（ASN.1 证书解析逻辑缺陷，类似 CVE-2023-20696）：

| 手法 | CERT2 顶层结构 | 本机 `seccfg=4` 实测 |
|------|----------------|----------------------|
| 数据插值（`bypass_mode=0`，默认模式） | `0xA0` 块 + `0x30` 原厂 CERT2 | ❌ PL 拒绝（无震动） |
| 嵌套假结构（`--legacy`，`bypass_mode=1`） | `0x03` BITSTRING(原厂 CERT2 DER) + `0xA0` 块 + `0x30` 原厂 CERT2 | ✅ **PL 放行（有震动亮屏）** |

关键结论：**该机 BROM 适用 legacy（bypass_mode=1）嵌套假结构手法**。PL step-in 第一个 `0x03` BITSTRING 内的未修改原厂 CERT2，验签通过；改过的镜像 hash 由后续 `0xA0` 块提供。

构造命令（基于 `pwnage24mtk`）：

```bash
python3 parse-part-img.py lk.img --split -o /tmp/lk_split
# 编辑 /tmp/lk_split/lk.bin（仅改数据区，不动 CERT1/CERT2）
python3 sign_mtk_cert.py /tmp/lk_split/lk.bin -w --legacy -o /tmp/lk_split/lk_signed.bin
python3 build-part-img.py replace lk.img --name lk --file /tmp/lk_split/lk_signed.bin -o lk_legacy.img
python3 verify_mtk_image.py lk_legacy.img   # CERT1/CERT2/header/data hash 全 OK
```

这一步的价值：**即使 secfg 回锁成 4，改过的 LK 仍能被 PL 加载**，打破了「必须 unlocked 才能加载自签 LK」的死结。

---

## 4. 第二步：AVB 自签信任根与 chain descriptor 对齐

### 4.1 LK 中的 AVB 信任根

LK 镜像内 `0x1b59b0` 处有 **256 字节 RSA 模数**，是 libavb 校验 `vbmeta` 根签名的 trusted public key。它与 LK 的 CERT1/CERT2 证书区（`0x1b6520` 起）相互独立：

- 只替换 `0x1b59b0` 这 256 字节（纯数据区），**LK 代码区 100% 保持原厂**
- 再用 `--legacy` 漏洞证书重签 CERT2 的 hash 覆盖块

这样 PL 通过 legacy 漏洞放行，LK 的 AVB 则信任我们的自签公钥。

### 4.2 决定性坑：必须保留原厂全部 chain descriptor

最初用 `avbtool make_vbmeta_image` 从零生成精简 `vbmeta_self.img`，只写了 7 条 chain（boot/ramdisk/vbmeta_*），结果 LK 校验失败反复重启。

原因：原厂 `vbmeta.img` 有 **13 条 Chain Partition descriptor**，LK 的 `list1` 会校验：

```
vbmeta,boot,ramdisk,eng_system,eng_vendor,vbmeta_system,vbmeta_vendor,
vbmeta_odm,vbmeta_hw_product,vbmeta_cust,version,preload,preas,preavs
```

精简版缺少 `eng_vendor`/`eng_system`/`version`/`preload`/`preas`/`preavs`，LK 找不到对应 descriptor → AVB 失败。

**正确做法**：直接以原厂 `vbmeta.img` 为母版，按 AVB 1.1 二进制格式解析 aux block 中的 13 条 chain descriptor（tag=4，`16+num_bytes_following` 步长），**只把 7 个我们实际重签分区的 chain 公钥换成自签公钥，其余 6 条保持原厂公钥**，最后用 `our.key` 重签 header+aux 并更新 auth block 中的 hash/signature 偏移（hash@auth+0x0, sig@auth+0x20, root pubkey@aux+0x1fc0）。

 avbtool 的 `RSAPublicKey.sign('SHA256_RSA2048', header+aux)` 用于生成正确 PSS 签名；`avbtool verify_image ... --key our_pub.pem` 验证通过。

子 vbmeta（`recovery_vbmeta`, `erecovery_vbmeta`, `vbmeta_system`, `vbmeta_vendor`, `vbmeta_odm`, `vbmeta_cust`, `vbmeta_hw_product`）同理：保留原厂全部 descriptor，仅替换公钥并重签。

---

## 5. 第三步：Magisk 与独立 `ramdisk` 分区

### 5.1 症状
刷入 Magisk 修补的 `boot` 后，`PID1=/system/bin/init second_stage`，`/data/adb` 为空，`su` 不存在，Magisk App 显示「无法获取」。

### 5.2 决定性证据
Magisk 的 `magisk_log_*.log` 开头写明：

```
isAB=false
isSAR=true
ramdisk=true
kernel=Linux aarch64 4.14.186+
```

同时 `boot.img` 的 **v2 header 中 `RAMDISK_SZ = 0`**，而独立 `ramdisk` 分区（`0x46580000`）本身是一个 **boot-format 镜像**（`ANDROID!` 头，`RAMDISK_SZ=814871`，`AVBf` footer），内含 first-stage 的 `/init`。

**结论：这台 MTK 机型的 first-stage init 来自独立 `ramdisk` 分区，而不是 `boot` 分区。** 修补 `boot` 永远不会生效。

### 5.3 正确修补方式
1. 将原厂 `ramdisk` 分区镜像（2MB，boot-format）推进手机 `/sdcard/Download/ramdisk_stock.img`
2. 用 **Magisk 28.1** 的「Install → Select and Patch a File」修补它
   - 注意：Magisk 31.1 在本机 4.14 非 GKI 内核上 `magiskd` 无法启动；28.1 实测可用
3. 修补产物 `.backup/.magisk` 含 `SHA1=...`，`.backup/init.xz` 为原厂 init 备份，`init` 为 Magisk init（188KB），`overlay.d/sbin/` 含 `magisk.xz` / `init-ld.xz` / `stub.xz`
4. 用 `our.key` 重签 AVB footer：
   ```bash
   avbtool erase_footer --image ramdisk_28.img
   avbtool add_hash_footer --image ramdisk_28.img \
     --partition_size 2097152 --partition_name ramdisk \
     --key our.key --algorithm SHA256_RSA2048
   ```
5. 同时用 Magisk 28.1 修补 `boot.img` 并自签 AVB，一并刷入 `0x3FD80000`

刷入后 `magiskd` 正常启动，`su -c id` 返回 `uid=0(root) context=u:r:magisk:s0`。

---

## 6. 最终刷写顺序（DA 模式）

以下为最终验证成功的组合（不含任何设备唯一密钥）：

```
da seccfg unlock
wo 0x24B80000 0x300000   lk_clean_root_legacy_full.img        --parttype user
wo 0x24A80000 0x100000   vbmeta_selective_self.img            --parttype user
wo 0x24880000 0x100000   recovery_vbmeta_full_self.img        --parttype user
wo 0x24980000 0x100000   erecovery_vbmeta_full_self.img       --parttype user
wo 0x46780000 0x100000   vbmeta_system_full_self.img          --parttype user
wo 0x46880000 0x100000   vbmeta_vendor_full_self.img          --parttype user
wo 0x46980000 0x100000   vbmeta_odm_full_self.img             --parttype user
wo 0x46A80000 0x100000   vbmeta_cust_full_self.img            --parttype user
wo 0x46B80000 0x100000   vbmeta_hw_product_full_self.img      --parttype user
wo 0x3FD80000 0x2000000  boot_28.img                          --parttype user
wo 0x46580000 0x200000   ramdisk_28.img                       --parttype user
reset
```

此外 boot1/boot2 保持 `boot1_fixed.img`（见 §2），`tee1` 保持原厂，`userdata`/`metadata`/`rpmb` 未触碰。

---

## 7. 排错记录（避免重复踩坑）

| 现象 | 根因 |
|------|------|
| 改 LK 后无震动回 BROM | `seccfg=4` 下 PL 严格验 CERT1；改用 `--legacy` 嵌套假结构放行 |
| 数据插值 CERT2 仍被拒 | 该机适用 `bypass_mode=1`（legacy），不是 `bypass_mode=0` |
| 进恢复页面 / 反复重启 | 自签 vbmeta 缺 6 条原厂 chain descriptor |
| Magisk 显示「无法获取」 | 补了 `boot` 而非独立 `ramdisk` 分区；`ramdisk=true` |
| Magisk 31.1 无 magiskd | 4.14 非 GKI 内核兼容性差，换 28.1 |
| Magisk App 修补后不开机（2000↔0003） | 修补改变了 boot/ramdisk 内容，AVB footer 签名必须重新用 our.key 计算（erase_footer + add_hash_footer），否则 LK 校验失败 |
| 刷原厂 boot 后不开机 | LK 的 AVB 根已是自签，任何未自签分区都会被拒；所有改动分区必须重签 |

---

## 8. 复现所需工具

- `mtkclient`（含 BROM/DA 握手，`usblib.py` Issue #407 补丁）
- `pwnage24mtk`（`parse-part-img.py`, `sign_mtk_cert.py --legacy`, `build-part-img.py`, `verify_mtk_image.py`）
- `avbtool`（Android SDK / AOSP `external/avb`）
- `magiskboot`（Magisk 28.1 附带的 `libmagiskboot.so` / 独立二进制）
- Magisk 28.1 APK
- `openssl`、`python3`

---

## 9. 本方案 vs 官方解锁

### 关键区分：这不是「解锁 BL」

| 项目 | 官方解锁 | 本方案 |
|------|----------|--------|
| `fastboot flashing unlock` | 需要 | 不需要 |
| `ro.boot.flash.locked` | 0 | **1** |
| `verifiedbootstate` | orange | **green** |
| PL 放行手段 | seccfg=3 跳过校验 | CERT2 legacy 漏洞（seccfg=4 仍放行） |
| 自签 AVB 根 | 非必需 | 必须（LK `0x1b59b0`） |

---

## 免责声明

本文仅用于设备研究、救砖恢复与兼容性适配。刷写引导链与 AVB 元数据存在变砖风险，操作前请完整备份原分区。请遵守当地法律法规，仅对自己拥有的设备进行操作。
