# 预构建 Root 镜像（公开演示密钥）

本目录提供**已打好补丁、离线签名校验通过**的全套镜像，开箱即用。

## 关于密钥（重要）

`keys/demo_rsa2048.pem` + `keys/demo_avb.pub` 是一对**专为开源仓库全新生成的演示密钥**，
与研究者真机上实际使用的密钥**完全不同**，仅用于让后来人快速复现与验证整条技术链。

- 安全提醒：任何人都可以用公开私钥签名，因此这套预构建镜像**只用于研究与测试设备**，
  不要当作可信安全启动使用；若要日常使用，请按 `docs/LOCKED_ROOT_RESEARCH.md`
  用你自己生成的密钥重签全部镜像。

## 镜像清单

| 文件 | 说明 |
|------|------|
| `lk_clean_root_legacy_full.img` | LK 代码 100% 原厂；`0x1B59B0` 换演示公钥；CERT2 `--legacy` 嵌套假结构（locked 下 PL 放行） |
| `vbmeta_selective_self.img` | 保留原厂全部 13 条 chain descriptor，仅 7 个自签分区换演示公钥 |
| `vbmeta_*_full_self.img` | 7 个子 vbmeta，保留原厂 descriptor 后用演示密钥重签 |
| `boot_28.img` | Magisk 28.1 修补 `boot.img` + 演示密钥 AVB 自签 |
| `ramdisk_28.img` | Magisk 28.1 修补独立 `ramdisk` 分区 + 演示密钥 AVB 自签 |

## 一键刷写（DA / mtkclient script）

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

刷写前请备份原分区；不要擦 `userdata` / `metadata`，不要动 `tee1` / `boot1` / `boot2` / PL。

## 验收

```
adb shell getprop sys.boot_completed        # 1
adb shell getprop ro.boot.flash.locked      # 1
adb shell getprop ro.boot.verifiedbootstate # green
adb shell su -c id                          # uid=0(root) context=u:r:magisk:s0
```

## 离线校验

```bash
python3 pwnage24mtk/verify_mtk_image.py prebuilt/lk_clean_root_legacy_full.img
openssl rsa -in keys/demo_rsa2048.pem -pubout -out /tmp/demo_pub.pem
for f in prebuilt/vbmeta*.img; do avbtool verify_image --image "$f" --key /tmp/demo_pub.pem; done
```
