# WIKO BAL-AN20 (MT6833) 救砖与 Locked Bootloader 下 Root 研究

> **成果**：从 UFS boot LUN 头损坏（卡死 BROM）救回设备，并在 `ro.boot.flash.locked=1` / `verifiedbootstate=green` 的 **完全 locked 状态**下取得 Magisk 28.1 root，全程未擦 `userdata` / `metadata`，`tee1` 保持原厂。
>
> 同时附带该机型的原厂固件分区 dump，供研究、恢复与适配使用。所有文件从设备完整 `flash.bin` 按 GPT 边界精确提取，不含个人数据。

---

## 最终验证状态

| 项目 | 值 |
|------|-----|
| 开机 | `sys.boot_completed=1` |
| Root | Magisk `28.1:MAGISK:R (28100)`，`su -c id` → `uid=0(root) gid=0(root) context=u:r:magisk:s0` |
| BL 状态 | `ro.boot.flash.locked=1`、`ro.boot.verifiedbootstate=green`、`ro.boot.vbmeta.device_state=locked` |
| 数据保护 | 未擦 `userdata` / `metadata`，`tee1` 原厂 |

---

## 核心技术链路

1. **救砖**：UFS boot1/boot2 前 `0x1000` 是 `UFS_BOOT` + `BRLYT` 头（PL 起点 `0x1000`），不可直接把 PL 写到 `0x0`。
2. **PL 放行**：CERT2 的 `--legacy` 嵌套假结构（`0x03` BITSTRING 包原厂 CERT2，`bypass_mode=1`），在 `seccfg=4` locked 下也能让 PL 放行改过的 LK，且 LK 代码区 100% 原厂。
3. **自签 AVB 根**：LK `0x1b59b0` 的 256B RSA 模数替换为自签公钥，与 CERT1/CERT2 证书区独立。
4. **AVB chain 对齐**：保留原厂 `vbmeta.img` 全部 **13 条** chain descriptor，仅 7 个自签分区换自签公钥，其余保持原厂。
5. **决定性发现**：Magisk 日志 `ramdisk=true`，本机 first-stage init 来自**独立 `ramdisk` 分区**（`boot` 的 `RAMDISK_SZ=0`）。必须用 Magisk 28.1 同时修补 `boot` 与 `ramdisk` 并自签 AVB；Magisk 31.1 在本机 4.14 非 GKI 内核上 `magiskd` 无法启动。

**完整技术文档**：[docs/LOCKED_ROOT_RESEARCH.md](docs/LOCKED_ROOT_RESEARCH.md)
**复现脚本模板**：[tools/reproduce_patches.py](tools/reproduce_patches.py)

---

## 设备信息

| 项目 | 值 |
|------|-----|
| 设备型号 | BAL-AN20 |
| 设备名称 | WIKO Hi畅享70 Pro 5G |
| 处理器 | MediaTek MT6833 (Dimensity 700) |
| 系统版本 | Android 14 (14.0.0.140 C12E7R2P2) |
| 内核版本 | Linux 4.14.186+ |
| 分区方案 | **A-only**（无 `_a` / `_b` 后缀） |
| Boot header | **v2**，page_size 2048 |
| 内核加载地址 | `0x40080000` |
| 内核基址（虚拟） | `0xffffff8008080000` |

---

## 仓库内容

### 研究与复现

| 路径 | 用途 |
|------|------|
| `docs/LOCKED_ROOT_RESEARCH.md` | 救砖 + locked root 全过程技术复盘（含偏移、补丁结构、刷写顺序、排错表） |
| `tools/reproduce_patches.py` | 补丁链复现脚本模板（需自备 RSA 密钥，不含私钥） |

### 原厂固件分区 dump

| 文件 | 用途 |
|------|------|
| `boot.img` | 内核 + header，可用于分析、打补丁 |
| `Image` | 解压后的 ARM64 内核，用于符号恢复、漏洞适配 |
| `ramdisk.img` | 独立 ramdisk 分区，与 `boot` 分离（关键分区） |
| `vbmeta*.img` | AVB 元数据，包含分区哈希与签名 |
| `dtbo.img` | 设备树覆盖，用于硬件适配 |
| `recovery.img` | 恢复模式镜像 |
| `lk.img` | 联发科引导程序 |
| `partitions/` | 分区镜像 |

---

## 提取方式（原厂 dump）

1. 通过 BROM 模式从设备读取完整 `flash.bin`（119 GB）。
2. 解析 `flash.bin` 内的 GPT 分区表（**4096 字节逻辑扇区**，GPT 头位于 LBA1）。
3. 按每个分区的起始 LBA 与大小，用 `dd` 精确切出。
4. 对切出的镜像做结构校验（header magic、gzip 流完整性、cpio 完整性）。

---

## 关键发现

- **A-only 布局**：全表 63 个分区，没有任何 `_a` / `_b` 后缀。
- **无 `init_boot` 分区**：ramdisk 位于独立的 `ramdisk` 分区。
- **`boot` 为 v2 header**：`page_size = 2048`，`kernel_addr = 0x40080000`，`ramdisk_size = 0`。
- **`vbmeta` 签名**：`SHA256_RSA2048` + `Flags: 0`，原厂 13 条 chain descriptor。
- **内核无 BTF / DWARF**：结构体偏移需手动反汇编推导。
- **内核符号表完整**：`kallsyms` 含 105485 个符号，可恢复出带符号的 `vmlinux`。

---

## 不包含的内容

为保证隐私，本仓库**不包含**以下文件：

- `flash.bin`（完整 119 GB 全盘镜像，含 IMEI、MAC、序列号）
- `hwparam.json`（含 ME_ID、SOC_ID、CID）
- 自签私钥、设备唯一密钥、任何用户数据

---

## 免责声明

- 本仓库所有文件仅用于**研究、恢复、适配**目的。
- 使用者需自行承担刷机、修改分区带来的风险。
- 请遵守当地法律法规，不得用于非法用途。

---

## 致谢

感谢所有为 WIKO / MediaTek 机型玩机与安全技术研究做出贡献的人。

---

## 附：如何生成 Image 与 vmlinux_sym.elf

从 `boot.img` 中提取内核并解压：

```bash
dd if=boot.img bs=1 skip=$((0x800)) count=$((0xF3213A)) 2>/dev/null | gzip -dc > Image
```
