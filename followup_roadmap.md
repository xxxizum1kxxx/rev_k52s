# PENTAX K-5 IIs 1.07 逆向路线图与完成状态（`followup_roadmap.md`）

> 本文件跟踪新一轮 **早期 → 中期 Magic Lantern 成熟度** 课题的执行状态。除 **P2-6** 因本地未存放官方 `k5_v116m.zip` 而诚实挂起外，**P0-1、P0-2、P1-3、P1-4、P2-5 均已在 `dig` 分支完成并通过离线静态/仿真器验证**（三核累计 **526 个已验证符号**：FR80 `433` + 机身控制 CPU `48` + FM3 副核 `45`）。

---

## 一、本轮课题完成度总表

| 编号 | 课题 | 状态 | 关键产出与验证 |
| --- | --- | --- | --- |
| **P0-1** | C 段机身控制 CPU（`KB541CPU.BIN`，富士通 FR `MB91Fxxx`）反编译与 61 项主副核 IPC | **已完成** | [tools/pentax_fw.py](tools/pentax_fw.py)（新增 `extract-body`）、`ghidra/K5IIs_BodyCPU.gpr`（`3,190` 函数 / `179,193` 指令 / 仅 1 处错误）、[notes/bodycpu-fr.zh-CN.md](notes/bodycpu-fr.zh-CN.md)、[notes/bodycpu-names.tsv](notes/bodycpu-names.tsv)、[tools/fremu/K5BodyCpuHarness.java](tools/fremu/K5BodyCpuHarness.java)（`--body-cpu` 实测 `40,827` 条复位指令，清零 BSS 并跳至 `0x0003E30A`） |
| **P0-2** | OSD / VRAM 帧缓冲、`24×48` 字库渲染引擎与 FrEmulator HUD PNG PoC | **已完成** | [notes/osd-and-vram.zh-CN.md](notes/osd-and-vram.zh-CN.md)、[tools/fremu/K5OsdRenderHarness.java](tools/fremu/K5OsdRenderHarness.java)（`--osd-demo` 调用固件自身 `osd_draw_string` `0x1048354A` 执行 `777,514` 条指令并输出目视清晰的 HUD PNG） |
| **P1-3** | FR80 `TBR @ 0x10001C00`（51 个 ISR）、μITRON 对象池、`IO_HI` 映射与早期复位探测 | **已完成** | [notes/mmio-and-interrupts.zh-CN.md](notes/mmio-and-interrupts.zh-CN.md)、[tools/fremu/K5BootProbeHarness.java](tools/fremu/K5BootProbeHarness.java)（`--boot-probe` 自复位 `0x100F04AE` 跑通 `173` 条指令至 `0x100F04D4`，`SP=0x6A017000`、`TBR=0x10001C00`、`CS0=0x10000165`）；排除此前误报的 2 个带外 `INT #0x40` 目标 |
| **P1-4** | `0x10100000` 打包数据定性、成像 / Live View / 视频锚点与 `SYSPARAM` 消费方 | **已完成** | 证实 `0x10100000` 为 **799 项压缩 8-bpp UI 精灵/图标包**（`794` 项精确满足 `w*h == decoded_size`，零越界）；新增 [tools/inspect_blob_101.py](tools/inspect_blob_101.py) + [tests/test_inspect_blob_101.py](tests/test_inspect_blob_101.py)、[notes/imaging-and-liveview.zh-CN.md](notes/imaging-and-liveview.zh-CN.md) |
| **P2-5** | USB `PC VENDOR` 协议（`0x105CDCDE`）与 `AUTORUN` 状态管理器来源 | **已完成** | [notes/usb-vendor-protocol.zh-CN.md](notes/usb-vendor-protocol.zh-CN.md)：梳理全部 13 项 Group `0x02` + 26 项真实 Group `0x03` + 14 项空桩 + `0x10/0x05` + `0x11/0x40`，确认 `AutorunSlot20_init` 传入 `0x1049E2F8` 的 `mgr` 为 `0x1049319E()` |
| **P2-6** | K-5 1.16（`k5_v116m.zip`）433 符号跨代移植与双机对比 | **阻塞（缺本地样本）** | 本地 `fw/` 与 `~/Downloads/` 未存放官方 `k5_v116m.zip`；用户自行下载后可直接用 [tools/firmware_setup.py](tools/firmware_setup.py) 与 [tools/port_names.py](tools/port_names.py) 执行 |

---

## 二、已落地符号表与核心工具

- FR80 符号与 C 桩头文件：[tools/names.tsv](tools/names.tsv) → [notes/k5iis_107_stubs.h](notes/k5iis_107_stubs.h)（**433** 个已验证符号，经 `tools/gen_stubs.py --verify fw/fwdc218b_dec.bin` 校验）。
- 机身控制 CPU 符号表：[notes/bodycpu-names.tsv](notes/bodycpu-names.tsv)（**48** 个符号）。
- FM3 副核符号表：[notes/subcpu-names.tsv](notes/subcpu-names.tsv)（**45** 个符号）。
- FrEmulator 全套验证模式：`tools/fremu/build.sh` 支持 `--sysparam`、`--autorun --probe-handshake`、`--hook-demo`、`--osd-demo`、`--body-cpu`、`--boot-probe`。

---

## 三、后续可选深挖方向（面向后期研究）

1. **K-5 1.16 跨代移植（P2-6）**：本地导入 `k5_v116m.zip` 后，执行 `port_names.py` 移植 433 符号并比对 K-5 机身控制 CPU 与命令槽位偏移。
2. **UI 精灵解压导出工具**：基于 `0x10103E78` 描述符与 `0x104054A2` / `0x104054D2` 链路，逆向压缩算法并导出代表性 PNG 图标。
3. **机身 CPU 61 项 IPC 细化**：在 `ghidra/K5IIs_BodyCPU.gpr` 中逐个定名 `0x000EC658` 的 60 个处理函数及 `0x000F1724` 等大表，明确快门/光圈/镜头触点指令细节。
4. **μITRON 4.0 精确服务名**：为其余 `uitron_kern_*` 入口补全 `cre_tsk`/`sta_tsk`/`snd_msg`/`rcv_msg` 语义并提取静态任务表。
5. **实机验证（具备硬件时）**：复核未实测的 `SYSPARAM.TXT`（如 `LV_DEBUG_SW`、`ENABLE_PHASE_CTL_GUI`）、`AUTORUN.541` 与 `TEST MODE` 路径。

---

## 四、交付与安全规范

1. **双语同步**：`docs/` 与 `notes/` 下每份文档保持 `*.md` 与 `*.zh-CN.md` 成对更新，顶部互链。
2. **自动化校验**：每次变动后执行 `.venv/bin/ruff check tools/ tests/`、`python3 tools/gen_stubs.py --verify fw/fwdc218b_dec.bin` 与 `.venv/bin/pytest -v`。
3. **版权、隐私与安全红线**：不提交 `fw/*`、`ghidra/*`、`backups/*`、`*.zip`、`notes/dec_*.c` 或任何实机序列号、快门次数、校准字节；所有 Hook 与渲染 PoC 均仅限仿真器内存中运行，绝不修改磁盘固件。
