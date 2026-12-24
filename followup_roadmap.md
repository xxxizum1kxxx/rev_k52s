# PENTAX K-5 IIs 1.07 逆向路线图与完成状态（`followup_roadmap.md`）

> 本文件跟踪 **早期 → 中期 Magic Lantern 成熟度** 各阶段逆向课题的执行状态。Phase 1（除外部样本阻塞的 **P2-6** 外）与 Phase 2（**T1–T6**）**全部已在 `dig` 分支完成并通过静态/仿真器/自动化测试验证**。三核累计已验证符号：**`682` 个**（FR80 **`544`** + 机身控制 CPU **`93`** + FM3 副核 **`45`**）。

---

## 一、Phase 2 课题完成度总表（T1–T6）

| 编号 | 课题 | 状态 | 关键产出与验证 |
| --- | --- | --- | --- |
| **T1** | `BOARD TEST`（10–38）硬件 MMIO 罗塞塔石碑与完整 μITRON 4.0 定名 | **已完成** | [notes/board-test-and-mmio.zh-CN.md](notes/board-test-and-mmio.zh-CN.md)：映射全部 28 项板级自检（RTC、SD、SDRAM Ch0/Ch1、Flash、CPU Port、DPU、Audio IC、SRIC/FM3、AFE、O300/SDLED、FLASH INIT、CPU ADJ INIT）、全部 **50** 个 `INT #0x40` 内核入口与 **28** 个 `acre_tsk` 动态任务创建点；已同步 `notes/mmio-and-interrupts.*` 与 `notes/rtos-and-boot.*` |
| **T2** | `(DebugMapper)` AE/AF/镜头遥测、64 个 C++ 服务类与 Movie/AVI/LiveView 管线 | **已完成** | [notes/telemetry-and-services.zh-CN.md](notes/telemetry-and-services.zh-CN.md)：完整编目命名内存池分配器 `0x1062E686`（306 处调用）、**64** 个带括号 C++ 服务标签、全部 **55** 个 `DebugMapper` 遥测字段与 `ENABLE_SR_EVALUATION`（`C:\SR%04d.bin`）；`notes/imaging-and-liveview.*` 补充 OpenDML **M-JPEG（`MJPG`）** AVI 复用器与 `C:\MOV%04d.RAW` |
| **T3** | 机身控制 CPU 真实分发表、K 卡口镜头协议与 `KB541ADJ.CSV` 格式 | **已完成** | [notes/lens-and-body-ipc.zh-CN.md](notes/lens-and-body-ipc.zh-CN.md)、`K5BodyCpuHarness --disasm` 勘误 `0x000EC658` 并定位真实序言分发表（`0x000EF0B0`、`0x000F0B0C`、`0x000F5FA4` 342 项等）、还原 `KB541ADJ.CSV`/`TST.CSV` 与 `LENSEEP.LNS`/`BACKUP.LNS`/`LENSCPU.bin`/O-GPS1 协议；`notes/bodycpu-names.tsv` 扩至 **`93`** 符号 |
| **T4** | USB 传输层（`CUsbDeviceProtocolFactory` / PTP）与 `AUTORUN.541` `0x82` 解锁路径 | **已完成** | 解开 `AutorunSlot20_init` 间接引用 **`*(settings_c + 0x08)`** 及开机同步函数 `0x105E7D76`（`0x1079B4FC`/`0x1079B50C`），证明仅 **`boot_class == 2`** 同时满足双层门禁（`field 0 == 1`, `field 2 == 3`）；补全 `LMTPClassDriver`、`CUsbDeviceProtocolFactory`、`PtpFileService`（`0xDBC00`）并更新 `notes/autorun.*` 与 `notes/usb-vendor-protocol.*` |
| **T5** | UI 精灵两级管线（软件 Zero-RLE + PRIME II 硬件解码）与 903×21 多语言字符串解码器 | **已完成** | [tools/dump_ui_assets.py](tools/dump_ui_assets.py)、[tests/test_dump_ui_assets.py](tests/test_dump_ui_assets.py)、[notes/ui-assets-and-strings.zh-CN.md](notes/ui-assets-and-strings.zh-CN.md)：`903×21` 字符串表解码验证；Table 0（`798/798`）与 Table 1（`157/157`）共 **`955/955`** 精灵 Stage-1 Zero-RLE 100% 匹配，并定位 Stage-2 **PRIME II 硬件编解码器 @ `0x40090000`** |
| **T6** | FR80 符号化微汇编器与多页交互式 ML OSD 菜单 PoC | **已完成** | [tools/fr80_asm.py](tools/fr80_asm.py)、[tests/test_fr80_asm.py](tests/test_fr80_asm.py)、[tools/fremu/ml_menu_poc.s](tools/fremu/ml_menu_poc.s)、[tools/fremu/K5MenuDemoHarness.java](tools/fremu/K5MenuDemoHarness.java)（`tools/fremu/build.sh --menu-demo`）：`508 B @ 0x107CD000` 纯内存运行，响应 `key_is_pressed`（`4WR`/`4WD`）并用原厂 `sprintf` + `osd_draw_string` 渲染两页 PNG（已人工目视核验，`pixelDiff=32838`） |

---

## 二、Phase 1 归档完成度（P0-1..P2-6）

| 编号 | 课题 | 状态 | 关键产出 |
| --- | --- | --- | --- |
| **P0-1** | 机身控制 CPU FR（`KB541CPU.BIN`）Ghidra 分析与 FrEmulator 复位 | **已完成** | `tools/pentax_fw.py`（`extract-body`）、`ghidra/K5IIs_BodyCPU.gpr`、`notes/bodycpu-fr.*`、`K5BodyCpuHarness.java` |
| **P0-2** | OSD / VRAM 帧缓冲与 `24×48` 字库 HUD PNG PoC | **已完成** | `notes/osd-and-vram.*`、`K5OsdRenderHarness.java`（`--osd-demo`） |
| **P1-3** | FR80 `TBR @ 0x10001C00`、μITRON 对象池与复位探测 | **已完成** | `notes/mmio-and-interrupts.*`、`K5BootProbeHarness.java`（`--boot-probe`） |
| **P1-4** | `0x10100000` 定性与成像 / LiveView 锚点 | **已完成** | `tools/inspect_blob_101.py`、`tests/test_inspect_blob_101.py`、`notes/imaging-and-liveview.*` |
| **P2-5** | USB `PC VENDOR` 协议（`0x105CDCDE`）与 `AUTORUN` 状态管理器 | **已完成** | `notes/usb-vendor-protocol.*` |
| **P2-6** | K-5 1.16（`k5_v116m.zip`）跨代符号移植 | **阻塞（缺本地样本）** | 本地 `fw/` 与 `~/Downloads/` 未存放官方 `k5_v116m.zip` |

---

## 三、已落地符号表与核心工具

- FR80 符号与 C 桩头文件：[tools/names.tsv](tools/names.tsv) → [notes/k5iis_107_stubs.h](notes/k5iis_107_stubs.h)（**`544`** 个已验证符号）。
- 机身控制 CPU 符号表：[notes/bodycpu-names.tsv](notes/bodycpu-names.tsv)（**`93`** 个符号）。
- FM3 副核符号表：[notes/subcpu-names.tsv](notes/subcpu-names.tsv)（**`45`** 个符号）。
- 全套 FrEmulator 验证模式：`tools/fremu/build.sh` 支持 `--sysparam`、`--autorun --probe-handshake`、`--hook-demo`、`--osd-demo`、`--body-cpu`、`--boot-probe`、`--menu-demo`。

---

## 四、后续开放方向

1. **K-5 1.16 跨代移植（P2-6）**：本地导入 `k5_v116m.zip` 后，执行 `tools/port_names.py` 移植 544 个 FR80 符号。
2. **PRIME II 硬件编解码器（`0x40090000`）协议逆向**：分析 `0xDF 0xE0` 位流格式以便离线纯软件解码 `955` 张 UI 精灵 PNG。
3. **机身 CPU `0x000F5FA4`（342 项）主分发表语义细化**：逐项定名快门/光圈/镜头触点指令。
4. **实机验证（具备硬件时）**：测试 `boot_class == 2` 触发路径、`LV_DEBUG_SW`、`ENABLE_PHASE_CTL_GUI` 与其余 `SYSPARAM.TXT` 键。

---

## 五、交付与安全规范

1. **双语同步**：`docs/` 与 `notes/` 下每份文档保持 `*.md` 与 `*.zh-CN.md` 成对更新，顶部互链。
2. **自动化校验**：每次变动后执行 `.venv/bin/ruff check tools/ tests/`、`python3 tools/gen_stubs.py --verify fw/fwdc218b_dec.bin` 与 `.venv/bin/pytest -v`。
3. **版权、隐私与安全红线**：不提交 `fw/*`、`ghidra/*`、`backups/*`、`*.zip`、`notes/dec_*.c` 或任何实机序列号、快门次数、校准字节；所有 Hook 与渲染 PoC 均仅限仿真器内存中运行，绝不修改磁盘固件。
