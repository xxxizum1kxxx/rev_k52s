[English](camera-logs-and-adj.md) | 简体中文

# 相机日志与校准数据（`ADJ`）转储格式（K-5 IIs 1.07）

> [!IMPORTANT]
> 本文仅记录通用的文件结构、固件分区 ID、尺寸与处理函数地址；严禁提交任何实机导出文件（`backups/`）、序列号、真实快门次数、时间戳或校准数值。

## 1. 备份文件总览

`sdcard/backup-*/` 中的备份脚本均为只读“相机 → SD 卡”导出：

| 文件 | 大小 | 脚本命令 | 处理函数 | 底层存储 |
| --- | --- | --- | --- | --- |
| `KB541CAM.LOG` | `0x2000`（8 KiB） | `CAM_LOG_DAT_READ` | `0x10610BA4` → `0x10616D94` | DSP Flash 分区 `0x01`（经 `0x10482DE4` 读 `0x1000` 个半字） |
| `KB541.ADJ` | `0xC0000`（768 KiB） | `DSP_ADJ_DAT_READ` | `0x10610688` → `0x10618D80` | 12 × 64 KiB DSP Flash 分区（见第 3 节） |
| `KB541CPU.ADJ` | `0x4000`（16 KiB） | `CPU_ADJ_DAT_READ` | `0x105D3014` | 机身控制 CPU Flash `0x78000–0x7BFFF` |
| `KB541CPU.BIN` | `0x80000`（512 KiB） | `CPU_ROM_STORE` | `0x1061049C` | 完整机身控制 CPU Flash（C 段；`0x10000–0x6FFFF` 与官方固件 100.00% 一致） |
| `KB541DSP.BIN` | `0xA00000`（10 MiB） | `DSP_ROM_STORE` | `0x1061057C` | 完整 FR80 主 DSP Flash（D 段） |

所有 DSP Flash 读取均通过 `0x10482DE4(flash_mgr, part_id, dst_buf, halfword_count)` 完成，以 16 位大端半字（`LDUH`/`STH`）拷贝。

## 2. `KB541CAM.LOG`（8 KiB，分区 `0x01`）

`0x10616D94` 分配 `0x2000` 字节，调用 `0x10482DE4(mgr+0x40, 0x01, buf, 0x1000)` 并原样写入 `C:\KB541CAM.LOG`。

结构分布（两页各 4 KiB，已在本机用 `tools/parse_cam_log.py` 核对，未公开任何个体字节）：

| 偏移 | 大小 | 结构状态 |
| --- | --- | --- |
| `0x0000–0x01FF` | 512 B | 活跃头 / 计数字段（第 0 页其余 `0x0200–0x0FFF` 为全 `0xFF`） |
| `0x1000–0x11FF` | 512 B | 活跃事件/故障日志记录区 |
| `0x1200–0x15FF` | 1 KiB | 全零预留日志区 |
| `0x1600–0x17FF` | 512 B | 尾标 / 元数据 |
| `0x1800–0x1FFF` | 2 KiB | 全 `0xFF` 擦除填充 |

整文件不满足简单的 BE16/BE32 零和校验。界面显示（`CAMERA LOG DISP`，`0x10618A78..0x10618B90`）通过 `0x1062DAA0` / `0x1062DB82(obj, 0..2)` 读取三个实时计数项。

## 3. `KB541.ADJ`（768 KiB，12 × 64 KiB 分区）

`0x10618D80..0x10618FA0` 分配 `0xC0000` 字节，依次读取 12 个 `0x8000` 半字（64 KiB）分区：

| 文件内偏移 | 大小 | Flash 分区 ID | 备注 |
| --- | --- | --- | --- |
| `0x00000–0x0FFFF` | 64 KiB | `0x0E` | 部分填充（约 34 KiB `0xFF`） |
| `0x10000–0x1FFFF` | 64 KiB | `0x0F` | 活跃校准表 |
| `0x20000–0x2FFFF` | 64 KiB | `0x10` | 活跃校准表 |
| `0x30000–0x3FFFF` | 64 KiB | `0x11` | 主要为零填充 |
| `0x40000–0x4FFFF` | 64 KiB | `0x12` | 最密集的校准块（疑似坏点/暗角等表） |
| `0x50000–0x5FFFF` | 64 KiB | `0x13` | 活跃校准表 |
| `0x60000–0x6FFFF` | 64 KiB | `0x14` | 预留 / 基本全零 |
| `0x70000–0x7FFFF` | 64 KiB | `0x15` | 预留 / 基本全零 |
| `0x80000–0x8FFFF` | 64 KiB | `0x0C` | 预留 / 基本全零 |
| `0x90000–0x9FFFF` | 64 KiB | `0x0D` | 预留 / 基本全零 |
| `0xA0000–0xAFFFF` | 64 KiB | `0x0A` | 小型活跃头 + 零填充 |
| `0xB0000–0xBFFFF` | 64 KiB | `0x0B` | 小型活跃表 + 零填充 |

分区 `0x02`（由 `0x1061927A` 读取）不在 `KB541.ADJ` 内，推测对应 `KB541.USR` 或用户设置。

## 4. `KB541CPU.ADJ`（16 KiB）

`KB541CPU.ADJ` 与 `KB541CPU.BIN[0x78000..0x7BFFF]` 逐字节完全一致（即 512 KiB 机身控制 CPU Flash 中的校准/参数扇区）。其中 `0x0000–0x27FF` 密集填充，`0x2800–0x37FF` 稀疏，`0x3800–0x3FFF` 为全 `0xFF`。内置 `KB541ADJ.CSV` / `KB541TST.CSV` 文本导入/导出格式（`":%04X", "%02X",...` 与 `"**"` 通配符）见 [lens-and-body-ipc.zh-CN.md](lens-and-body-ipc.zh-CN.md)。

## 5. 离线只读解析工具

```bash
.venv/bin/python tools/parse_cam_log.py inspect-log backups/k5iis-107/KB541CAM.LOG
.venv/bin/python tools/parse_cam_log.py inspect-adj backups/k5iis-107/KB541.ADJ
.venv/bin/python tools/parse_cam_log.py inspect-cpu-adj backups/k5iis-107/KB541CPU.ADJ --cpu-bin backups/k5iis-107/KB541CPU.BIN
```

单元测试（`tests/test_parse_cam_log.py`）仅使用合成测试字节。
