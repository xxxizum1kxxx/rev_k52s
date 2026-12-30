[English](camera-subsystems.md) | 简体中文

# 相机子系统与命令代理

> 数据来源：对 `fw/fwdc218b_dec.bin` 的静态分析（反汇编、跳转表导出、交叉引用统计）及设置库、IPC 和 `AUTORUN.541` 握手的 FrEmulator 动态验证。本文未在实机上验证。

## 1. 中央设置库与 EEPROM 提交

| 地址 | 角色 | 说明 |
| --- | --- | --- |
| `0x1048E586` | `settings_set` | 更新本地和共享两份副本，分组设置经 `0x10488C38`，固定区经 `0x10488494` |
| `0x1048E68A` | `settings_get` | 读取本地副本，分组设置经 `0x10488D2A`，固定区经 `0x104884EA` |
| `0x1048D0B8` | `settings_tx_begin` | 比较两份副本的 `0x1994` 字节，相同返回 0，有差异返回 1 |
| `0x1048D0DC` | `settings_tx_end` | 将共享副本复制到本地 |
| `0x1048BD74` | `settings_commit` | 将脏设置持久化到 EEPROM/Flash |
| `0x10483F04..0x10483FF8` | `flags_*` | `DEBUG_MODE`、`CFDOOR_OPEN`、`SCRIPT_EN_MODE`、`SW_DEBUG_MENU` 访问器 |
| `0x10615F40..0x1061618C` | `SysFlags_*` | 高层持久化标志设置器及 `SysFlags_commit`（`0x1061618C`） |

本地副本起点为 `store+0x14`，共享副本起点为 `*(store+0x0C)`。当配置编号是 `FF`，使用 `store+0x19A8` 的当前编号。键 `00..FF` 通过 `0x1048F936` 读取 `0x1077AF5C + 14 × id + 2 × profile` 的半字，得到分组号。对应字节偏移为 `0x420 + 0x368 × bank + id`。键 `100..1AF` 在固定区，偏移为 `0x108 + id − 0x100`。

[K5BodyIpcChecks](../tools/fremu/K5BodyIpcChecks.java) 在七种配置下检查 1,792 次分组读写，另测 176 个固定键。256 行中，215 行原样映射配置号，26 行全部映射到 0，8 行仅把 1 重映射为 0，其余 7 行（键 `62..68`）映射为 `0,1,0,0,0,0,0`。这解释了[构图微调](lens-correction.zh-CN.md)的保存位置。实验限定在 RAM，未验证 EEPROM 落盘。

## 2. Flash 分区管理

| 地址 | 角色 | 说明 |
| --- | --- | --- |
| `0x10482DE4` | `flash_read_part(mgr, part_id, dst, halfwords)` | 从指定编号的 Flash 分区拷贝 BE16 半字 |

与本地备份对应的主要分区（见 [camera-logs-and-adj.zh-CN.md](camera-logs-and-adj.zh-CN.md)）：
- `0x01`（`0x1000` 半字，8 KiB）：`KB541CAM.LOG`
- `0x02`：独立校准/服务分区（`0x1061927A`）
- `0x0E, 0x0F, 0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x0C, 0x0D, 0x0A, 0x0B`：`KB541.ADJ` 的 12 × 64 KiB 顺序（`0x10618D80..0x10618FA0`）

## 3. 文件系统与 SD 卡入口

- `FileSystem_instance`（`0x1058EFB4`）同时被开机初始化中枢（`0x10482660`）与 `InternalCmdBroker` 槽位 `0x04`/`0x05`（`0x105DA25A`）引用。
- `FileInfo_ctor`（`0x106C11B4`）、`FileInfo_dtor`（`0x106C121E`）与 `fs_stat`（`0x106C1D86`）负责文件信息查询。
- 其余 SD 卡外围入口（`KBCHG.BIN`、`NOWAIT`、`C:\%08d.bin`/`.jpg`、`WRITE_CF_VNDR`）见 [sd-file-entrypoints.zh-CN.md](sd-file-entrypoints.zh-CN.md)。

## 4. 内部命令代理（`0x105CCC68`）

`InternalCmdBroker_instance`（`0x105CD10E`）通过 `0x105CCC68` 分发 `(group, cmd)`。注册函数（`0x105D9FEE..0x105DA410`）调用 `InternalCmdBroker_register(broker, slot, handler)`（`0x105CCE7E`），注意 `R5 = slot` 位于 `CALL:D` 延迟槽中：

| 处理对象构造函数 | 分配大小 | 注册槽位 | 说明 |
| --- | --- | --- | --- |
| `0x105D5704` | `0x14` | `0x23` | `0x105DA03C` |
| `0x105DB412` | `0x118` | `0x1D` | `0x105DA07C` |
| `0x105D77CA` | `0x3C` | `0x10`（`obj+0`）、`0x11`（`obj+8`） | `0x105DA0C6`、`0x105DA0E2` |
| `0x105D5E5E` | `0x14` | `0x16`、`0x17` | `0x105DA120`、`0x105DA130` |
| `0x105D6BD8` | `0x20` | `0x14`（`obj+4`）、`0x15`（`obj+4`） | `0x105DA178`、`0x105DA192` |
| `0x105D46A4` | `0x24` | `0x1A`（`obj+4`）、`0x1B`（`obj+4`） | `0x105DA1DC`、`0x105DA1F8` |
| `0x105DB134` | `0x14` | `0x13` | `0x105DA236` |
| `0x105DCC1E` | `0x10` | `0x04`、`0x05` | 持有 `FileSystem_instance()+0x14`（`0x105DA25A`） |
| `0x105DAEEE` | `0x20` | `0x09`（`obj+4`） | `0x105DA2E0` |
| `0x105DADB6` | `0x10` | `0x02`、`0x03` | 持有 `UsbVendorBroker+0x08/+0x0C`（`0x105DA304`） |
| `0x105DD886` | `0x1C` | `0x18`、`0x19` | `0x105DA388`、`0x105DA398` |
| `0x105E0F14` | `0x24` | `0x20`、`0x21` | `AUTORUN.541` 握手目标（`0x105DA3D6`、`0x105DA3E6`；虚表 `0x1079AB90`） |

代理状态码 → `AUTORUN.541` 错误码映射表（`0x1079F498`）：`0x02→0x80`、`0x04→0x81`、`0x08→0x82`、`0x10→0x83`、`0x20→0x84`。

## 5. USB / `PC VENDOR` 命令代理（`0x105CDCDE`）

与 `InternalCmdBroker` 独立，`UsbVendorBroker_instance`（`0x105CD426`）通过 `0x105CDCDE` 分发外部 USB 厂商命令：

| Group | Cmd 范围 | 跳转表 | 唯一处理入口数 | 说明 |
| --- | --- | --- | --- | --- |
| `0x02` | `0x00–0x17`（24） | `0x10797F58` | 14（11 项默认 → `0x105CE148`） | 有效：`0x00–0x05, 0x09, 0x0A, 0x0C, 0x14–0x17` |
| `0x03` | `0x00–0x38`（57） | `0x10797FB8` | 41（17 项默认 → `0x105CE148`） | 有效：`0x00–0x05, 0x07–0x09, 0x0F, 0x13–0x14, 0x1B–0x25, 0x28–0x38` |
| `0x10` | `0x05` | 直接分发 | 1 | 单条命令 |
| `0x11` | `0x40` | 直接分发 | 1 | 单条命令 |
| 其他 | — | — | — | 返回 `0x81` |

## 6. 机身控制 CPU IPC 与状态闸门

- [`body_ipc_send` 的 101 个入口](bodycpu-fr.zh-CN.md)经 61 处绝对地址引用和 40 处相对调用进入 `0x1049D3EA`，覆盖 100 个子命令。
- [AF 测试](debug-mode-consumers.zh-CN.md)的 `0x1049C792` 选择 `R7=24`，发送 `85 13 mode`（模式 0..3）。`0x1049C7C0` 选择 `R7=25`，发送 `85 14 hi lo`（有符号大端修正值）。
- **`0x1049E2F8(mgr, field_id)`** 通过虚表 `+0x68` 读取机身/相机状态字段（被 `AUTORUN.541` 外层闸门 `field=2 ∈ {2,3}` 与内层闸门 `field=0 == 1` 调用，已在 FrEmulator 中动态验证）。

## 7. 拍摄、Live View、摄像与 SR 挂钩点

- **快门释放耗时（Release lap time）**：`0x1052AE12..0x1052AFA2` 对第 2..10 帧求平均（除以 9），发送事件 `0x00D00027` 写入 `half[0x6E8]`；UI 消费方 `0x102AA564`（调用 `0x10533E56` / `0x10533E6E`）仅在 `obj+0x350 == 1` 时更新 `R9+0x0C = 3, R9+0x08 = half[0x6E8]`。
- **Live View 温度阈值**：`0x1053B12C` 检查 `SYSPARAM` `LIVEVIEW_TEMPERATURE_FREE`（`idx 0x54`），将 `obj+0x478/47A/47C` 覆写为 `200, 210, 220`（`0xC8, 0xD2, 0xDC`）。
- **防抖（SR）诊断**：
  - `ENABLE_SR_TRIGGER_26KHZ`（`idx 0x56`）→ `0x106AF084`
  - `ENABLE_SR_EVALUATION`（`idx 0x57`）→ `0x104FF788`（`"(CaptureProcess)"`，转储 `0x4000` 字节）
  - 实际 SR/DR/天体追踪执行器控制运行在 FM3 Cortex-M3 副处理器上（[subcpu-arm.zh-CN.md](subcpu-arm.zh-CN.md)）。
