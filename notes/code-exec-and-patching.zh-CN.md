[English](code-exec-and-patching.md) | 简体中文

# 代码执行面、完整性审计与内存 Hook PoC

> 安全声明：本仓库**绝不**修改磁盘上的固件文件，也**不**建议在实机上刷入任何修改后的固件。Trampoline Hook PoC 仅在 FrEmulator 仿真器内存中运行。

## 1. 现有 SD / USB 入口审计（未发现任意原生代码加载器）

在已审计的全部入口（`00077681.541` + `DEVELOP.MOD`、`AUTORUN.541`、`SYSPARAM.TXT`、`KBCHG.BIN`、`NOWAIT`、`PC VENDOR` 代理）中，固件仅解析文本指令或固定命令 ID，**未发现**类似佳能 `autoexec.bin` 的 SD 卡原生二进制加载器。

| 入口 | 加载内容 | 限制 |
| --- | --- | --- |
| `00077681.541` + `DEVELOP.MOD`（`ScriptMode_*`） | 文本命令（如 `[DEBUG_MODE EN]`） | 固定命令表（[debug-script.zh-CN.md](debug-script.zh-CN.md)） |
| `AUTORUN.541`（`AutoTest_*`） | 文本命令 | 固定关键词表，需先通过 `0x20/0x08` 握手（[autorun.zh-CN.md](autorun.zh-CN.md)） |
| `SYSPARAM.TXT`（`SysParam_load`） | 键值覆写 | 93 个键（89 项 getter 跳转表 + 4 项尾部辅助键，见 [sysparam.zh-CN.md](sysparam.zh-CN.md)） |
| `FWDC218B/C/D.BIN`（`fwup_load_image`） | 完整固件容器 | 严格校验文件大小（`0xA00000`、`0x80000`、`0xA80000`/`0xAC0000`） |

## 2. 固件完整性与密码学签名审计

对 `fw/fwdc218b_dec.bin`（10 MB FR80 映像）和 `fw/subcpu_arm.bin`（256 KB FM3 映像）进行不区分大小写的字符串扫描，**未发现**任何密码学签名或哈希库标记：

| 关键词 | FR80 命中 | FM3 副处理器命中 | 说明 |
| --- | --- | --- | --- |
| `RSA` / `ECDSA` / `PKCS` / `X509` | 0 | 0 | 无非对称签名字符串 |
| `SHA256` / `SHA-256` / `SHA1` / `SHA-1` | 0 | 0 | 无 SHA 字符串 |
| `AES` / `CMAC` / `HMAC` | 0 | 0 | 无对称 MAC 字符串 |
| `MD5` | 1（`0x1013C87E`） | 0 | 原始字节误命中（`\xc9\xb3Md5\xc8\x00\x05\x01\xb1`） |

已知的容器保护机制仅限于 XOR 流混淆（`tools/pentax_fw.py`）和字和校验（非密码学签名）。在无实机条件下，不开展实机刷写验证。

## 3. FR80 ROM 空白区（`0xFF` 连续 ≥ 16 KiB）

扫描 `fw/fwdc218b_dec.bin` 的 `0x10200000–0x109FFFFF` 区间，发现**两块大体积连续 `0xFF` 空白区**，适合作为仿真器内的代码注入实验空间：

| 区间 | 大小 | 说明 |
| --- | --- | --- |
| `0x107CCF7E–0x107FFFF7` | `209,018` B（204.1 KiB） | 紧跟数据/只读表之后、`0x10800000` 之前 |
| `0x109E5F40–0x109FFFEF` | `106,672` B（104.2 KiB） | FR80 主映像尾部 |

## 4. 候选 Hook 点（供研究与仿真验证）

- `fwhdr_get_model_code`（`0x1047E176`）— 10 字节纯叶子函数（见下方 FrEmulator PoC）。
- `Boot_try_autorun`（`0x105E4A42`）/ `Boot_try_script_mode`（`0x105E49FA`）— 开机分支闸门。
- `factory_osd_draw`（`0x1060C722`）— 诊断叠加层的简洁 OSD Hook 点。
- `key_is_pressed`（`0x104B73A2`）— 按键轮询统一入口。
- `SysParam_load`（`0x104A5ED2`）— 运行时参数注入点。

## 5. 内存 FR80 Trampoline Hook PoC（FrEmulator）

`tools/fremu/K5HookDemoHarness.java` 演示了一个 Magic Lantern 风格的**纯内存** Trampoline Hook，挂钩 `fwhdr_get_model_code`（`0x1047E176`），不改动磁盘上的 `fw/fwdc218b_dec.bin`：

1. 在仿真器内存中将 `0x1047E176` 起始 8 字节覆写为 `LDI:32 #0x107CD000, R12; JMP @R12`，跳转至未使用的 204 KiB `0xFF` 空白区（`0x107CCF7E–0x107FFFF7`，桩代码位于 `0x107CD000`，格式串位于 `0x107CD100`）。
2. Trampoline 保存 `RP` 与 `R8..R9`，读取 `0x10000010` 处的机型码，调用固件自身的 `sprintf`（`0x106EEA1A`），格式化 `"ML-POC:%d"` 与 `541`（`0x21D`）。
3. 恢复寄存器与 `RP`，原样回放 `fwhdr_get_model_code` 的原始 10 字节，最终干净返回调用方 `0x10ABFFF0`，返回值 `R4 = 541`。

运行验证：
```bash
tools/fremu/build.sh --hook-demo
```

实测输出（FrEmulator）：
```text
Original @ 0x1047E176: 9F8C 1000 0010 9F20 04C4
Hook steps=838 pc=0x10ABFFF0 ret=541 (0x21D) buf="ML-POC:541"
PASS: in-memory FR80 trampoline hook called firmware sprintf and returned cleanly.
```

## 6. FR80 符号化微汇编器与多页交互式 ML OSD 菜单 PoC

`tools/fr80_asm.py` 可直接读取 `notes/k5iis_107_stubs.h` 中的 `NSTUB` 符号，将符号化 FR80 汇编编译为 JSON 补丁包并仅加载至 FrEmulator 内存（绝不修改磁盘固件）。

`tools/fremu/ml_menu_poc.s`（编译后 508 B 位于 `0x107CD000`）调用**固件原生** `key_is_pressed`（`0x104B73A2`）、`fwhdr_get_model_code`（`0x1047E176`）、`sprintf`（`0x106EEA1A`）与 `osd_draw_string`（`0x1048354A`）实现双页交互式 Magic Lantern 风格菜单（`4WR` `0x13` 切换页面 `0 ↔ 1`，`4WD` `0x12` 移动琥珀色光标高亮）：

```bash
tools/fremu/build.sh --menu-demo --out-dir /tmp/ml_menu
```

实测输出（FrEmulator）：
```text
Menu patch=508B@0x107CD000 Frame0(page=0 cur=0 steps=829365) Frame1(page=1 cur=1 steps=893625) pixelDiff=32838
PASS: symbolic FR80 ML OSD menu responded to key_is_pressed and rendered both pages.
```
两帧渲染结果 `ml_menu_page0.png`（`ML-K5IIs 1/2 [INFO]`、`>MODEL:541 FR80`）与 `ml_menu_page1.png`（`ML-K5IIs 2/2 [PARAM]`、`>PHASE_CTL_GUI: ON`）均已人工目视核验。

## 7. 实机刷入与应急恢复准备度清单（Track F4 审计）

> 安全提示：本节为纯只读静态审计结果。**在具备独立硬件救砖方案之前，切勿向实机刷入修改版固件。**

1. **开机早期应急恢复引导（`boot_recovery_updater` @ `0x100F0CA4`）**：
   - 在复位向量后、`boot_crt0`（`0x100F242A`）**之前**直接执行（调用点 `0x100F04CE`）。
   - 双重 GPIO 门禁：`(*(0x000005A3) & 0x40) != 0`（`0x100F0D3C`）且通过 `0x100F0E94(0x1E)` / `(*(0x000005A8) & 0x01)`（`0x100F0D50`）检测卡槽/按键条件。
   - 按步长 `0x100` 扇区从 SD 卡原始扇区 `0..0x4FFF` 读取映像（`0x100F0F3C` → `0x100F10B6`），经 `0x100F0D6C` 校验 `0x100F23F0` 机型标记表（`541` + `0xA55A5AA5`）后，将 RAM 刷写器（`0x100F0514` / `0x100F0534`）拷贝至 `0xC0000000` 并跳转 `0xC0000002` 执行。
2. **同版本重刷门禁（`fwup_version_check` @ `0x101F7280`，调用点 `0x104B4FCE`）**：
   - 主段（section `0`）拼接当前与目标 BCD 版本号并掩掉末字节（`& 0xFFFF00FF`）做无符号比较 `CMP R1, R12; BC fail` —— **因此 `file_ver >= cur_ver`（含 `1.07 → 1.07` 同版本重刷）会被放行**。
   - 机身段（`1`）与副核段（`4`）恒返回 `1`。
   - 任何字节修改后必须通过 `tools/pentax_fw.py fix` 补平 `0x9FFFEC` 大端零字和。
3. **UI 线程无撕裂 OSD 刷新挂钩点与硬件行宽寄存器**：
   - `lcd_dma_set_osd_addr`（`0x1069D482`，寄存器 `0x400400C8`）全固件仅有一处直接调用点 **`0x104AF650`**，位于 `osd_dma_commit`（`0x104AF622..0x104AF660`）末尾，入参 `(R4=hw_disp, R5=fb_ptr)`。
   - 仅替换 **`0x104AF652`** 处的 4 字节立即数操作数（`0x1069D482` → `filmsim_osd_commit_hook`），无需破坏任何指令边界或进入中断上下文。
   - 硬件 OSD 行宽通过 `lcd_dma_get_osd_pitch`（`0x1069D5B8`，`*(u16*)0x400400CC & 0x3FF0`）动态读取。
   - 实机已核验 8-bpp CLUT 色号（源自 `0x10401BCC..0x10401BDA` 与 `0x100F315E..0x100F3180`）：**`0x00`**（全透明）、**`0x7F`**（半透暗色 OSD 底）、**`0x2E`**（深色标题栏）、**`0xFF`**（纯白字）、**`0x14`**（高亮黄字）。
4. **常规刷机扇区映射表（`fwup_ram_flasher_main` @ `0x100F32B8`，循环 `fwup_ram_flash_sectors` @ `0x100F3488`）**：
   - 显式**跳过** `0x10002000..0x10003FFF`（机身出厂标识）及 `0x10030000..0x100EFFFF`（`R8=0x0A..0x15`，机身 `ADJ` 校准参数、快门计数与日志区）。
   - 仅在 Bank 0 末尾（`0x100F3730..0x100F37EA`）按包内数据擦写 `0x10000000`、`0x10004000..0x1000FFFF`、`0x100F0000..0x100FFFFF`：补丁必须保持保护区零改动——FR80 BootROM/复位区（`0x000000..0x00FFFF`）、ADJ/恢复区（`0x030000..0x0FFFFF`）、机身控制 CPU Section C（`0xA00000..0xA7FFFF`）、FM3 向量表（`0xA80000..0xA801FF`）与 FM3 自编程桩（`0xAB0000..0xAB050B`）——且必须满电刷机（`mods/bugfix` 仅修改 FM3 Section S `0xA80000..0xABFFFF` 中已验证的追星/O-GPS1 位点）。
5. **免刷机写内存 / `KB541.USR` 审计结论**：
   - `ScriptMode_load_script`（`0x1060F700`）中的 `0x400` 与 `0x80` 缓冲实为 `op_new_array`（`0x101F55F0`）堆分配，非栈溢出入口。
   - `DSP_USR_DAT_WRITE`（`0x10618D80`，字符串 `0x107A0184`）及 `PC VENDOR` 未提供任意内存 `poke` 接口，且固件内无 `"KB541.USR"` 明文字面量。
6. **虚拟胶卷仓的 8 个界面钩子和 1 个 NVRAM 保存保护钩子**
   - `mods/filmsim/filmsim.s`（`4,064 B @ 0x107CD800`，SRAM 状态 `@ 0x6A017000`）挂接 `Screen 0x0113` 真实主虚表（`0x1070FDF8`）专属槽位 `+0x70`（`0x1070FE6C`，原 `0x1023382A` `ci_screen_on_show`，全固件唯一引用；返回时若 `active_id != 0` 立即调用 `filmsim_refresh_live_osd` 补绘角标以消除 `UiHostClient::show` `#0x02` 抢占竞态）与 `+0x78`（`0x1070FE74`，原 `0x10233DEA` `ci_screen_on_hide`，全固件唯一引用），以及全部 4 个 `key_*` 函数（轮询仅限 UI 线程 `key_is_rising` `0x104B744E`；`key_is_pressed` `0x104B73A2` 严格只读）、`custom_image_get_ccm_desc`（`0x104F04F8`，完整保存 `R0..R3`）及 `0x104AF652` 处的 4 字节 OSD DMA 提交指针。另有 1 个钩子位于 `0x1048B4F6`，用于保护 UserSettings 写入 NVRAM 时的原厂参数。
   - 具备冷启动脏 SRAM 魔数门禁（`"FLM1"`、`"POLL"`、`"FBV1"`、`"CISC"`）、实时 `vptr`（`0x1070FDF8`）+ `UiHostClient::m_isShown`（`+0x49`）对象可见性双重核验、`Screen 0x0113` 内单按 `ERASE(0x26)` 一键开关（保留原厂 `GREEN` 滑块归零）、在 **OVF、LiveView 与视频模式（`-MV`）** 下支持任意多次进出、`swallow_grace` 双相位防下降沿泄漏锁存、关闭菜单原生全屏重绘（`0x104FB81E` + `0x10230018`）、按实机行宽像素级动态居中的紧凑角标（`x_center = live_w/2 + 4, y = 352`；实机 `640×480` LCD 上 `[C-CHROME]` 等 10 字符角标位于 `x = 204..444, y = 352..399`），以及 INFO 主页 100% 零像素/零清屏/零按键拦截。
   - `python3 mods/build_fw.py build --enable filmsim --out /tmp/k5iis_filmsim.bin` 会一并启用必选的 `bugfix` 模块，校验差分白名单（含 `0x107CE800` 处的 20 语种 `ID=619` 字符串）和分区校验和，默认运行 FrEmulator 的 9 处钩子检查。`write-sd` 还会回读写入的文件。详见 [胶片模块说明](../docs/mods/filmsim.zh-CN.md) 和 [自定义影像分析](custom-image-and-filmsim.zh-CN.md)。
