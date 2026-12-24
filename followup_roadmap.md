# PENTAX K-5 IIs 1.07 下一阶段逆向路线图（`followup_roadmap.md`）

> **基线归档（旧版清单已清空并全部结项）**：上一轮路线图中的全部本地可行课题均已在 `dig` 分支（`8a6d8cd`、`74cbff9`、`61fcf13`）完成并归档：三 CPU 容器定性、FM3 ARM Cortex-M3 副核逆向与 Unicorn 模拟（[notes/subcpu-arm.zh-CN.md](notes/subcpu-arm.zh-CN.md)）、`AUTORUN.541` `0x82` 握手双层闸门动态验证（[notes/autorun.zh-CN.md](notes/autorun.zh-CN.md)）、`SYSPARAM` 89 项 getter 表与消费方（[notes/sysparam.zh-CN.md](notes/sysparam.zh-CN.md)）、`TEST MODE` `0x65`/`0x67` 提交逻辑（[notes/debug-mode-consumers.zh-CN.md](notes/debug-mode-consumers.zh-CN.md)）、SD 外围入口与 `WRITE_CF_VNDR`（[notes/sd-file-entrypoints.zh-CN.md](notes/sd-file-entrypoints.zh-CN.md)）、只读日志/ADJ 解析器（[notes/camera-logs-and-adj.zh-CN.md](notes/camera-logs-and-adj.zh-CN.md)）、RTOS/GUI/子系统/代码执行面双语文档、309 符号 [tools/names.tsv](tools/names.tsv) + [notes/k5iis_107_stubs.h](notes/k5iis_107_stubs.h) 以及纯内存 FrEmulator Trampoline Hook PoC（[tools/fremu/K5HookDemoHarness.java](tools/fremu/K5HookDemoHarness.java)）。
>
> 本版聚焦**早期 → 中期 Magic Lantern 成熟度**：打通三核全部指令集、实现仿真器级 OSD 渲染、完整命名 μITRON/中断体系并摸清成像与视频覆写挂钩点。

---

## 一、总体依赖关系

```mermaid
flowchart TD
    Base["已完成基线 (dig @ 61fcf13)\n309 FR80 符号 + FM3 Unicorn + Hook PoC"]
    T1["P0-1: C 段机身控制 CPU (FR MB91Fxxx)\nGhidra 工程 + FrEmulator + 61 项主副核 IPC"]
    T2["P0-2: OSD / VRAM 帧缓冲与字库渲染链\nDISPLAY TEST 追踪 + FrEmulator 截图 PoC"]
    T3["P1-3: FR80 TBR (0x10001C00) 51 项 ISR\n+ 50 项 uITRON 服务全定名 + 外设桩"]
    T4["P1-4: 成像 / Live View / 视频与曝光覆写\nPEF/DNG/MOV + 0x10100000 打包区剖析"]
    T5["P2-5: USB PC VENDOR 53 条命令与远程状态门"]
    T6["P2-6: K-5 1.16 309 符号跨代移植与对比"]

    Base --> T1
    Base --> T2
    Base --> T3
    T1 --> T4
    T2 --> T4
    T3 --> T4
    T1 --> T5
    Base --> T6
```

---

## 二、新一轮逆向课题与文档产出清单

### P0 · 核心突破方向（当前 `fw/` + Ghidra 12.2 + FrEmulator 即可直接开工）

#### P0-1. C 段机身控制 CPU（`KB541CPU.BIN`，富士通 FR `MB91Fxxx`）全量反编译与 61 项主副核 IPC 协议
- **已验证锚点**：
  - 映像：`fw/fwdc218b_full_dec.bin[0xA00000:0xA80000]`（512 KB，魔数 `OIOSMUO`），线性映射于 **`0x00080000–0x000FFFFF`**。
  - 复位向量 **`0x0008B55C`**（初始化内部 RAM 栈 `SP = 0x0003FFFC`），硬件默认 **`TBR = 0x000FFC00`**（文件偏移 `0x7FC00`，66 项有效向量、14 个独立非默认 ISR：`0x000C7A44..0x000C7Dxx`，默认桩 `0x000C7DE8`）。
  - 代码特征：`0x10000–0x6FFFF` 含 2,270 个 `ST RP,@-R15`（`0x1781`）函数序言；`0x78000–0x7BFFF`（`0x000F8000–0x000FBFFF`）为刷机时保留的 16 KiB `KB541CPU.ADJ`（见 [notes/firmware-checksum.zh-CN.md](notes/firmware-checksum.zh-CN.md)）。
  - 主核 FR80 侧：`body_ipc_send`（`0x1049D3EA`）及其 61 个包装函数（`0x1049C11A..0x1049CBAE`，已收录于 [notes/k5iis_107_stubs.h](notes/k5iis_107_stubs.h)）。
- **核心目标**：
  1. 扩展 [tools/pentax_fw.py](tools/pentax_fw.py)（或新增提取脚本）导出 `fw/bodycpu_fr.bin`（`0xA00000..0xA7FFFF`），使用 `ghidra-fr60`（`fr81:BE:16:default` / `fr60`）建立 `ghidra/K5IIs_BodyCPU.gpr` 并沉淀符号表 `notes/bodycpu-names.tsv`。
  2. 打通 FR80 ↔ Body-CPU 串行/SPI 帧格式，将 61 个 `body_ipc_cmd_*` 全部映射为物理语义（快门帘幕/速度、光圈电磁铁、反光板/马达、AF 微调 `0x24`/`0x25`、电池电量、KAF/SDM/DC 镜头触点通信与 `LENS ROM` 读写）。
  3. 编写最小 `tools/fremu/K5BodyCpuHarness.java` 在 `FrEmulator` 中加载 `0x00080000`，动态验证纯计算例程与 `0x000F8000` 校准参数读取。
- **预期产出**：
  - 新增：`notes/bodycpu-fr.md`、`notes/bodycpu-fr.zh-CN.md`、`notes/bodycpu-names.tsv`、`tools/fremu/K5BodyCpuHarness.java`
  - 更新：[tools/names.tsv](tools/names.tsv)、[notes/k5iis_107_stubs.h](notes/k5iis_107_stubs.h)（为 61 个 `body_ipc_cmd_*` 赋予语义名称）

#### P0-2. OSD / VRAM 帧缓冲、字库/图标渲染管线与 FrEmulator 自定义 HUD 截图 PoC
- **已验证锚点**：
  - `DISPLAY TEST` 字符串 `0x1079F984`（`LDI:32` 引用 `0x1060CF32`）
  - `factory_osd_draw`（`0x1060C722` → `0x104AC19C` / `0x1061B840`）、`ui_set_text`（`0x101F756E`）、Screen Manager（`0x102A6CE6`，虚表槽 draw=37 / key=45）
  - `STRINGS DISP TEST` / `Icon Test` 诊断界面（已实机验证可安全浏览）
  - `0x102AA564`（`ENABLE_RELEASE_LAP_TIME_DISPLAY` 消费方，受 `obj+0x350 == 1` 门控）
- **核心目标**：
  1. 逆向 OSD 显存平面基址（`0xC0xxxxxx` 双缓冲/图层指针）、分辨率与 stride、像素格式（YUV / RGB / 调色板索引），以及点阵字库（glyph bitmap）和图标解码绘制函数。
  2. 查明 `0x102AA564` 所属的具体 UI 页面类及 `obj+0x350` 在何种视图下置 `1`。
  3. 扩展 [tools/fremu/K5HookDemoHarness.java](tools/fremu/K5HookDemoHarness.java) 为 `K5OsdRenderHarness.java`：在 `FrEmulator` 内存中挂钩/调用固件自身画字画框原语，把模拟 VRAM 导出为离线 PNG 图像进行像素级验证（零实机风险实现类似 Magic Lantern 早期自定义 HUD 叠加层原型）。
- **预期产出**：
  - 新增：`notes/osd-and-vram.md`、`notes/osd-and-vram.zh-CN.md`、`tools/fremu/K5OsdRenderHarness.java`
  - 更新：[notes/gui-and-input.md](notes/gui-and-input.md)、[notes/gui-and-input.zh-CN.md](notes/gui-and-input.zh-CN.md)

---

### P1 · 系统底层与成像核心（冲刺 500+ 精确命名符号）

#### P1-3. FR80 硬件中断向量表（`TBR @ 0x10001C00`）、50 项 μITRON 内核服务全定名与 FrEmulator 外设桩
- **已验证锚点**：
  - 硬件复位 **`0x100F04AE`**（设置早期 SRAM 栈 `R15 = 0x6A017000`、`TBR = 0x10001C00`，调用 `0x100F0000` / `0x100F00C4`）。
  - `TBR` 向量表 `0x10001C00`（256 项全有效、51 个唯一 ISR；`INT #0x40` 槽 `[0xBF]` = `0x100F9442`）。
  - 50 个核心内核入口 `uitron_kern_*`（`0x100F924E..0x100FDD0C`）与 2 个带外 `INT #0x40` 目标（`0x101F756E`、`0x10480A6C`）；`IO_HI`（`0xFFF00000–0xFFFFFFFF`，6,858 处引用）。
- **核心目标**：
  1. 梳理 `0x100F04AE` 早期启动链（时钟/SDRAM/Cache 初始化、C++ 静态构造函数表、初始任务创建）。
  2. 对照 μITRON 4.0 规范逐一定名全部 50 个 `uitron_kern_*`（`cre_tsk`/`sta_tsk`、`wai_sem`/`sig_sem`、`wai_flg`、`snd_msg`/`rcv_msg`、内存池与周期定时器）以及 2 个带外 `INT #0x40` 目标；导出静态任务表（任务 ID、优先级、入口函数、栈大小）。
  3. 归纳 `0xFFFFFxxx` 高频外设寄存器（定时器、中断控制器、DMA、UART/SPI、SDIO）映射表，并在 `FrEmulator` 中编写最小 `IoListener` 外设桩，尝试跑通早期启动初始化链。
- **预期产出**：
  - 更新：[notes/rtos-and-boot.md](notes/rtos-and-boot.md)、[notes/rtos-and-boot.zh-CN.md](notes/rtos-and-boot.zh-CN.md)、[tools/names.tsv](tools/names.tsv)、[notes/k5iis_107_stubs.h](notes/k5iis_107_stubs.h)
  - 新增：`notes/mmio-and-interrupts.md`、`notes/mmio-and-interrupts.zh-CN.md`

#### P1-4. 成像 / Live View / 视频管线、曝光覆写挂钩点与 `0x10100000–0x101DFFFF` 打包数据区剖析
- **已验证锚点**：
  - `LIVEVIEW TEST` 字符串 `0x107A0C48`（`LDI:32` 引用 `0x1061319A`）、`lv_temp_threshold_apply`（`0x1053B12C`）
  - `dac_dump_bin` / `dac_store_jpg`（`0x1053BEEE` / `0x1053BFA2`）、`sr_evaluation_dump`（`0x104FF788` `"(CaptureProcess)"`）
  - 主代码 `0x10404ED8..0x104054C8` 引用的描述符表 `0x101B4F4C..0x101B4F7C`（`0x10100000–0x101DFFFF` 集中了 Ghidra 2,363/2,381 处解码错误）
  - 高价值 `SYSPARAM` 键：`LV_DEBUG_SW`、`ENABLE_PHASE_CTL_GUI`、`CAPTURE_ALL_PIXEL`、`DISABLENR`
- **核心目标**：
  1. 逆向 `0x10404ED8..0x104054C8` 对 `0x101B4F4C` 表的解析逻辑，识别 `0x10100000–0x101DFFFF` 究竟是压缩 GUI 资源/字库包、LUT 色彩表还是 Milbeaut DSP/ISP 微码，并编写只读检查/解包脚本。
  2. 梳理 AE 测光、ISO 增益、快门/光圈决策与 `.PEF`/`.DNG`/`.AVI`/`.MOV` 封装链路，定位 Magic Lantern 风格的曝光/ISO/快门覆写候选 Hook 点，以及可供峰值对焦/斑马纹读取的 Live View YUV 缓冲指针。
  3. 定位 `LV_DEBUG_SW` 与 `ENABLE_PHASE_CTL_GUI` 的消费方及 UI 触发条件。
- **预期产出**：
  - 新增：`notes/imaging-and-liveview.md`、`notes/imaging-and-liveview.zh-CN.md`、`tools/inspect_blob_101.py`

---

### P2 · 协议扩展与跨代对比（按需推进）

#### P2-5. USB `PC VENDOR` 协议（`0x105CDCDE` 全部 53 条厂商命令）与 `AUTORUN` 状态门写入方
- **已验证锚点**：
  - `UsbVendorBroker_dispatch`（`0x105CDCDE`）：Group `0x02`（`0x10797F58`，13 条非默认命令）、Group `0x03`（`0x10797FB8`，40 条非默认命令）、`0x10/0x05`、`0x11/0x40`。
  - `0x1049E2F8(mgr, 0)` / `(mgr, 2)` 状态字段（控制 `AUTORUN.541` `0x20/0x08` 握手是否通过）。
- **核心目标**：逐条整理 55 条有效 USB 厂商命令的参数/回包/权限闸门，追查 `0x1049E2F8(mgr, 0/2)` 的写入方以弄清主机侧或机身侧如何切入 `{mgr[2] ∈ {2,3}, mgr[0] == 1}`，并审计是否存在只读内存/日志读取命令。
- **预期产出**：`notes/usb-vendor-protocol.md`、`notes/usb-vendor-protocol.zh-CN.md`

#### P2-6. K-5 1.16（`k5_v116m.zip`）309+ 符号跨代移植与双机差异闭环
- **前置条件**：本地放入官方 `k5_v116m.zip` 并经 [tools/firmware_setup.py](tools/firmware_setup.py) 校验导入。
- **核心目标**：运行 [tools/port_names.py](tools/port_names.py) 将 309+ 符号表移植至 K-5 1.16，用 FrEmulator 跑 K-5 1.16 `ScriptMode_parse_command`（`0x1060B526`）逐槽核对 54 条命令偏移，并对比 K-5 的 C 段机身控制 CPU（无独立 ARM 防抖副核时 SR 控制归属）。
- **预期产出**：更新 `notes/k5-v116-names.tsv`、[notes/k5-vs-k5iis.md](notes/k5-vs-k5iis.md)、[notes/k5-vs-k5iis.zh-CN.md](notes/k5-vs-k5iis.zh-CN.md)

---

## 三、交付与安全规范

1. **双语同步**：`docs/` 与 `notes/` 下每份文档保持 `*.md` 与 `*.zh-CN.md` 成对更新，顶部互链。
2. **自动化校验**：每次变动后执行 `.venv/bin/ruff check tools/ tests/`、`python3 tools/gen_stubs.py --verify fw/fwdc218b_dec.bin` 与 `.venv/bin/pytest -v`（含全部 Markdown 相对链接校验）。
3. **版权、隐私与硬件安全红线**：
   - 严禁提交 `fw/*`、`ghidra/*`、`backups/*`、`*.zip`、`notes/dec_*.c` 或任何实机序列号、快门次数、校准字节；单测一律使用合成数据。
   - 所有 Hook 与渲染 PoC 均仅限仿真器内存中运行，**绝不**修改磁盘固件，也**绝不**建议刷入修改版固件。
   - 每条结论必须明确标注来源（`实机已验证` / `FrEmulator 动态验证` / `Unicorn 动态验证` / `静态反汇编`）。
