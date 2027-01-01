[English](debug-mode-guide.md) | 简体中文

# Pentax K-5 IIs（固件 1.07）工厂调试模式使用指南

> 核心 SD 卡流程（第 0–9 步）已于 **2026-12-24 在 K-5 IIs（固件 1.07）实机验证**；详见第 6 节记录表（含对 `OK + 回放` 行为、`ALL_ADJ_DAT_READ` 提示文字及 `sysparam-laptime` 的实测修正）。
> 本指南的所有步骤**不修改固件**，只往 SD 卡放文件。改动的只是相机里持久保存的标志，可以用"关闭脚本"或菜单 `DEBUG MODE DISABLE` 恢复。
> 使用本指南的一切风险由你自己承担（见根目录 [README](../../README.zh-CN.md) 的免责声明）。

## 0. 准备

- 机身固件必须是 **1.07**：按住 MENU 开机，液晶屏中央会显示版本号。
  - 其他版本的脚本编号可能不同，`make_debug_card.py` 会从对应固件头读取编号。
  - 如果不是 1.07，先按理光官方流程升级，见根目录 [README](../../README.zh-CN.md#获取官方固件运行模拟器与-mods-构建所需)。
- 电池充满。使用一张已经在本机格式化过的 SD 卡，**卡槽 1**。
- 在电脑上生成卡文件（也可以直接复制 `sdcard/` 下预生成的文件）：

```bash
python3 tools/make_debug_card.py presets
python3 tools/make_debug_card.py write /run/media/$USER/SDCARD --preset devmenu
python3 tools/make_debug_card.py check /run/media/$USER/SDCARD/00077681.541 --emulate   # 可选，使用 FrEmulator 或 GhidraMCP（需已导入固件）
# 或使用分步助手（自动清理旧脚本与 macOS ._* 隐藏文件，并在写入后立即校验）：
python3 tools/hw_test.py stage "/Volumes/K-5 II s" 0
```

卡的根目录里应当出现：
- `00077681.541`：命令脚本，CRLF 换行
- `DEVELOP.MOD`：10 字节 `07 01 2C 1F 10 03 1E 16 05 2D`。K-5 IIs 只检查文件是否存在，这组内容是 GR IV / GR IIIx 实测要求的，写上它不影响 K-5 IIs

## 1. 进入脚本模式（第一次）

第一次先用 `devmenu` 卡，只含 `[OPEN_DEBUG_MENU]`。它不改写任何持久标志，能看到开发菜单就说明"文件名、`DEVELOP.MOD`、卡门开机条件"三者都对了，然后再用 `enable` 卡开启标志。

同一家公司的 GR IV 上，只放 `[OPEN_FACTORY_DEBUG_MENU]` 一条命令加 `DEVELOP.MOD` 就能进入工厂菜单，已经在实机上验证过（[radium-wang/ricoh-gr4-firmware-analysis-and-feature-expansion](https://github.com/radium-wang/ricoh-gr4-firmware-analysis-and-feature-expansion)）。K-5 IIs 的 `OPEN_DEBUG_MENU` 与它名称和用途都对应。

1. 关机，插入 SD 卡，**保持卡仓门打开**。
2. 打开电源。
   - 固件在开机时检查卡门开关（按键码 0x1E，名称 DOOR）：门开着就走"特殊开机"分支，再查找脚本文件。
   - 如果没有反应，关机后再试一次：开机瞬间用手指压住卡门的检测开关。
3. 屏幕上会出现脚本执行界面。
   - 标志类命令（例如 `DEBUG_MODE EN`）会被写入并提交。
   - 如果脚本里有显示类或导出类命令，会显示 `WAIT...`、`COMPLETE...` 或 `ERROR...`，按任意键后继续。
   - `devmenu` 卡应当直接进入 Development Menu1。按 `[MENU]` 退出，不要在菜单里改动任何项目。
4. 关机，换成 `enable` 卡，同样门开着开机一次。
5. 关机，**在电脑上删除或改名 `00077681.541`**。
   - 原因：打开 `DEBUG_MODE` 之后，每次开机都会走特殊分支，不删除就会反复执行脚本。
6. 关上卡门，正常开机，确认机身已进入调试模式（第 3 节）。

## 2. 预置脚本

| 预置 | 内容 | 用途 | 风险 |
| --- | --- | --- | --- |
| `enable` | `[DEBUG_MODE EN]` `[SW_DEBUG_MENU EN]` | 开启调试模式和开发菜单的组合键 | 低，可逆 |
| `disable` | `[DEBUG_MODE DIS]` `[SW_DEBUG_MENU DIS]` `[SCRIPT_EN_MODE DIS]` | 全部关闭 | 无 |
| `devmenu` | `[OPEN_DEBUG_MENU]` | 直接打开开发菜单 | 低 |
| `camlog` | `[CAM_LOG_DISP]` | 显示快门总数、无线频道、焦点偏移 | 只读 |
| `backup-cpu-rom` | `[CPU_ROM_STORE]` | 导出 `KB541CPU.BIN` | 只读 |
| `backup-dsp-rom` | `[DSP_ROM_STORE]` | 导出 `KB541DSP.BIN` | 只读 |
| `backup-adj` | `[ALL_ADJ_DAT_READ]` | 导出全部校准数据 `KB541*.ADJ` | 只读 |
| `backup-camlog` | `[CAM_LOG_DAT_READ]` | 导出 `KB541CAM.LOG` | 只读 |

**每次开机只会执行一个"独占动作"**（导出、清除等），所以多项备份要分几次进行。

**强烈建议**开启调试模式后，先依次执行 4 个 `backup-*`，并把导出的文件保存到电脑。校准数据一旦被误清除，就只能靠这些备份恢复。可在离线、只读模式下校验备份文件尺寸、分区结构与非空占比（不输出个人校准字节或序列号）：

```bash
python3 tools/parse_cam_log.py inspect-log backups/k5iis-107/KB541CAM.LOG
python3 tools/parse_cam_log.py inspect-adj backups/k5iis-107/KB541.ADJ
python3 tools/parse_cam_log.py inspect-cpu-adj backups/k5iis-107/KB541CPU.ADJ
```

这些导出文件**不要公开或分享**：里面包含理光享有版权的固件，以及你这台相机独有的校准数据。

危险命令（`USR_DAT_CLEAR`、`*_WRITE`、`*_CLEAR`、`RELEASE_AGING`、`LENS_CPU_FIRMUP`、`REGION_CODE n` 等）默认被工具拒绝生成。确实要用时需要加 `--allow-dangerous`。完整风险分级见 [notes/debug-script.zh-CN.md](../../notes/debug-script.zh-CN.md)。

## 3. 开启后可以用的功能

### 3.1 开发菜单（`devmenu` 脚本）与版本画面（`SW_DEBUG_MENU EN`）

要进入 **Development Menu 1–5**，请使用 `devmenu` 预置脚本。实测在 K-5 IIs 1.07 上开启 `SW_DEBUG_MENU` 后，开机按住 **OK 和回放键（`DISP`）**（按键码 6 和 10）**不会**进入 Development Menu1，而是显示几秒钟黑底白字的四段式版本画面（`PENTAX K-5 II s` / `DSP VER: 1.07.24.16` / `CPU VER: 1.07.24.16`）后进入调试模式（期间按 `OK`/`MENU` 只会提前结束该画面）。菜单内用四向键选择，`[OK]` 执行，`[MENU]` 取消或返回。

| 菜单 | 项目 | 建议 |
| --- | --- | --- |
| Menu1 | DEBUG MODE / CARDDOOR OPEN / WRITE CARD VNDR / SCRIPT EN MODE / AUTO TEST MODE 开关，USR DAT CLEAR，REGION CODE | 只动前两项；**不要**执行 USR DAT CLEAR 或改区域码 |
| Menu2 | SWITCH TEST、RELEASE AGING（MAN/AUTO）、LENS COM CHECK、AF PINT DISP、CAMERA LOG DISP | 除 RELEASE AGING 外都是只读；**RELEASE AGING 会连续释放快门** |
| Menu3 | CPU/DSP ADJ DAT 在相机和 SD 卡之间互传（CAMERA=>SD 或 SD=>CAMERA），CAMERA LOG CAMERA=>SD | 只用 `CAMERA=>SD` 方向 |
| Menu4 | LENS ROM DAT 互传，LENS ROM EDIT R/W，LENS CPU FWUP | 只用 `CAMERA=>SD`；**不要**编辑或升级镜头 |
| Menu5 | BOARD VER、DSP CHIP VER、DUST REDUCTION TEST、MEDIA TEST、DISPLAY TEST、MEMORY TEST、LIVEVIEW TEST | 基本只读；MEDIA TEST 可能会写卡 |

K-5 IIs 1.07 `SWITCH TEST` 实测确认：**`DISP`（按键码 10）为回放键**，**`DOOR`（按键码 `0x1E`）为 SD 卡仓门打开**。

### 3.2 设置菜单里的 TEST MODE 页（需要 `DEBUG_MODE EN`）

调试模式下，普通 MENU 的设置部分在 Setup 第 0x0C 页之后会多出一页 TEST MODE（页号 0x0D），不需要按组合键：

| 项目 | 说明 | 建议 |
| --- | --- | --- |
| CAPTURE/SYSTEM TEST | 5 个可调项（`Test Item0`–`Test Item4`，`SysParam_mgr+0x30[0..4]`） | 仅查看并按 `MENU` 退出为只读；静态反汇编表明 `0x104A5E7E` **仅改写易失 RAM**（不写 EEPROM，断电恢复，唯一外部消费方为 `0x10242168`），但无明确测试需求时仍建议按 `MENU` 退出 |
| AF TEST | 3 个可调项（`AF Area Test`、`AF Area Number`、`FocusCorr` `[um]` 标尺） | 仅查看并按 `MENU` 退出为只读；**严禁在实机随意按 `OK`** — `0x104F8366` / `0x104F83F2` 会立即向机身控制 CPU 发送 IPC `0x24`（`mode 0..3`）和 `0x25`（有符号 BE16 `FocusCorr [um]`），并调用 `0x1062DB2E` 写计数器槽 2 |
| STRINGS DISP TEST | 逐条显示界面字符串 | 只读，可以看 |
| Icon Test | 显示图标 | 只读，可以看 |
| **DEBUG MODE DISABLE** | 弹出 `DISABLE DEBUG MODE ?`，选 `DISABLE` 关闭调试模式 | 备用退出方式，见第 4 节 |

另外，工厂画面里的版本页会从 `VER x.yy` 变成 `DSP VER x.yy.zz.ww` 和 `CPU VER x.yy.zz.ww` 四段格式，这和 GR IV 调试模式下 Version 页的变化一致。固件里没有找到 GR IV 那种限时四键序列。详见 [notes/debug-mode-consumers.zh-CN.md](../../notes/debug-mode-consumers.zh-CN.md)。

### 3.3 SWITCH TEST 中显示的按键名

`SWS`（半按）、`SWR`（全按）、`PRV`、`AF`、`LIVE`、`GREEN`、`FLPOP`、`DOOR`、`CARD`、`GP`、`36`、`RAW`、`MENU`、`ERASE`、`INFO`、`4WU/D/L/R/OK`、`DISP`、`XVAVSET`、`AEL`、`ISO`、`AEMD`、`AFMD`、`AFAREA`、`MODE`、`FDL/RDL`（前后拨轮计数）、`AC:ON/OFF`。

可以用这个画面确认 DISP 和 DOOR 各对应哪个物理按键。

### 3.4 SYSPARAM.TXT（需要 `DEBUG_MODE EN`）

调试模式下，拍摄管线初始化时会读取卡根目录的 `SYSPARAM.TXT`。

格式规则：
- 每个条目写成 `[KEY]值1,值2@`，`@` 结束一个条目。
- 空格和回车换行都会被忽略。
- `#` 表示文件结束。
- 数值按十进制解析，`atoi` 风格，允许负号。

最安全的第一个实验是 `sdcard/sysparam-laptime/SYSPARAM.TXT`：

```
[ENABLE_RELEASE_LAP_TIME_DISPLAY]1@
#
```

静态分析与实机测试表明：`0x1052AE12` 对连拍第 2..10 张（9 个间隔）求均值写入 `half[0x6E8]` 并派发事件 `0x00D00027`，但 UI 消费方 `0x102AA564` 仅在 `obj+0x350 == 1` 时更新显示，因此常规单拍与连拍界面不会叠加显示耗时（详见 [notes/sysparam.zh-CN.md](../../notes/sysparam.zh-CN.md#5-高价值消费者与-sysparam_get-索引摘录)）。

11 套经 FrEmulator 验证的安全 `SYSPARAM.TXT` 预设与离线 DNG/RAW 诊断方法详见 [sysparam-and-raw-diagnostics.zh-CN.md](sysparam-and-raw-diagnostics.zh-CN.md)；其余全部 93 个键名与对象偏移见 [notes/sysparam.zh-CN.md](../../notes/sysparam.zh-CN.md) 与 [notes/sd-file-entrypoints.zh-CN.md](../../notes/sd-file-entrypoints.zh-CN.md)。

### 3.5 AUTORUN 脚本（需要 `SCRIPT_EN_MODE EN`，进阶）

开启 `SCRIPT_EN_MODE` 且卡根目录存在 `AUTORUN.541` 时，相机会加载这套 25 关键字的 BASIC 风格脚本（上限 20,000 字节，必须 CRLF 换行，`//` 注释），`FILEOUT` 追加写入 `CHKDAT.541`。

完整的 25 项关键字、错误码以及 `tools/make_autorun.py` / `K5AutorunHarness.java` 见 [notes/autorun.zh-CN.md](../../notes/autorun.zh-CN.md)。解释器内**不存在外部相机命令表**，未匹配行返回 `id = 0x1A` 并静默跳过。实机启动时，第 1 行脚本前的握手指令（`0x1060B090` → `0x1060B7BA(0x20, 0x08)`）返回了 `Command is Rejected`（`0x82`）。后续静态反汇编与 FrEmulator（`tools/fremu/build.sh --autorun --probe-handshake`）已定位根因位于 `InternalCmdBroker` 槽 `0x20` 双层状态闸门：外层要求 `0x1049E2F8(mgr, 2) ∈ {2,3}`（否则 `0x84`），内层要求 `0x1049E2F8(mgr, 0) == 1`（否则 `0x82`）。

## 4. 退出与恢复

1. 用 `disable` 预置脚本，按第 1 节的流程运行一次。
2. 删除卡上的 `00077681.541`、`DEVELOP.MOD`、`SYSPARAM.TXT`、`AUTORUN.541`。
3. 正常开机，确认调试相关的显示已经消失。

备用退出方式（不需要读卡）：MENU → 设置部分的 TEST MODE 页 → `DEBUG MODE DISABLE` → 在 `DISABLE DEBUG MODE ?` 中选 `DISABLE`。它会一次清除 `DEBUG_MODE`、`CARDDOOR_OPEN`、`WRITE_CF_VNDR`、`SCRIPT_EN_MODE`、`SW_DEBUG_MENU` 等标志并保存（`FUN_104F786A`）。

注意：Menu5 的 BOARD TEST 里有 `36 : FLASH INIT`，它会清除全部标志后**重新打开**调试模式和卡门标志，不是退出方式，不要执行。

## 5. 风险与原则

- 只用只读或可逆的命令。所有 `WRITE`、`CLEAR`、`LOAD`、`FIRMUP`、`REGION_CODE` 类操作都需要单独评估。
- 不要在电量低时执行导出或测试。
- 如果出现无法开机或反复进入脚本界面：取出 SD 卡，换上一张只放了 `disable` 脚本加 `DEVELOP.MOD` 的卡，再按第 1 节进入。
- 本指南仅涵盖免刷机的 SD 卡工厂调试能力。如需了解模块化固件改进（Bug 修复、胶片模拟与视频增强），请参阅 [docs/mods/](../mods/README.zh-CN.md)。

## 6. 实机测试记录

于 **2026-12-24** 在 **PENTAX K-5 IIs（固件 1.07）** 实机上配合 `tools/hw_test.py` 完成：

| # | 操作 | 预期 | 实际 | 备注 |
| --- | --- | --- | --- | --- |
| 0 | `devmenu` 卡、门开着开机 | 直接出现 Development Menu1 | **通过** — 直接进入 Development Menu1 | 验证了文件名、`DEVELOP.MOD` 与卡门开机分支 |
| 1 | `enable` 卡、门开着开机 | 出现脚本界面，或无提示直接完成 | **通过（静默完成）** — 背光闪烁几次、卡读写灯亮起，随后熄灭疑似未开机 | 标志已静默提交；关机后先删脚本再做步骤 2 |
| 2 | 删掉脚本、关门正常开机 | MENU 设置部分在 Setup 页之后多出 TEST MODE 页 | **通过** — 正常开机自动进入调试模式，多出 `TEST MODE` 页 | 确认 `DEBUG_MODE` 持久标志已生效 |
| 3 | 按住 OK+DISP 开机 | Development Menu1 | **显示四段式版本画面**（黑底白字：`PENTAX K-5 II s` / `DSP VER: 1.07.24.16` / `CPU VER: 1.07.24.16`）数秒后进入调试模式 | 显示期间按 `OK`/`MENU` 只会结束显示；进入 Development Menu1 仍需 `devmenu` 脚本 |
| 4 | Menu2 → SWITCH TEST | 按键名随按键高亮 | **通过** — `DISP` = **回放键**，`DOOR` = **SD 卡舱门打开** | 确认按键码 `10` 与 `0x1E` 对应的实体开关 |
| 5 | `camlog` 卡 | 显示 TOTAL COUNT（快门次数） | **通过** — 直接显示快门计数等信息，左下角提示 `Menu Exit` | 在 `DEBUG_MODE` 开启时**关着卡门**即可触发 |
| 6 | `backup-cpu-rom`、`backup-dsp-rom`、`backup-adj`、`backup-camlog` | 卡上出现相应文件 | **通过** — `KB541CPU.BIN`（524,288 B / `0x80000`）、`KB541DSP.BIN`（10,485,760 B / `0xA00000`）、`KB541.ADJ`（786,432 B / `0xC0000`）、`KB541CPU.ADJ`（16,384 B / `0x4000`）、`KB541CAM.LOG`（8,192 B / `0x2000`） | `CPU_ROM_STORE`/`DSP_ROM_STORE` 显示 `WAIT... → COMPLETE...` 后无退出提示（DSP 写入约 1 秒）；`ALL_ADJ_DAT_READ` 先后显示 `DSP ADJ COMPLETE...` / `CPU ADJ COMPLETE...`。全部仅本机 `0444` 只读归档 |
| 7 | `sysparam-laptime`，在调试模式下拍一张 | 显示释放耗时 | **未见显示** — 普通单拍后 LCD 与肩屏均与平常相同 | `0x1052AE12` 对连拍第 2..10 张求均值（`obj->half[0xC34]`，松手时由 `0x1052CEC6` 归零） |
| 7b | `sysparam-laptime`，连拍按住 10 张以上直至降速 | 显示第 2..10 张平均耗时 | **未见显示** — 连拍期间 LCD 黑屏直至松手出预览，肩屏正常 | 已实机验证；`0x1052AE46` → `0x00D00027` → `0x102AA564` 未在常规拍摄 UI 上产生可见叠加 |
| 8 | TEST MODE 页 → STRINGS DISP TEST / Icon Test | 显示字符串或图标列表 | **通过** — 两项均可正常点进并操作 | 只读 |
| 8b | TEST MODE 页 → CAPTURE/SYSTEM TEST（`0x67`）/ AF TEST（`0x65`），按 `MENU` 退出 | 查看当前值且不修改状态 | **通过（只读查看）** — `0x67` 显示 `Test Item0`–`Test Item4`（全 `0`）；`0x65` 显示 `AF Area Test`（`0`）、`AF Area Number`（`0`）、`FocusCorr`（`0 [um]` 条形标尺） | **未按 `OK`**（避免触发 `0x10231E70` / `0x1022ADFC` 写参数） |
| 9 | TEST MODE 页 → DEBUG MODE DISABLE → DISABLE | TEST MODE 页消失 | **通过** — 正常退出调试模式 | 免卡退出路径已验证 |
| 10 | `disable` 卡 | 关闭 `DEBUG_MODE`、`SW_DEBUG_MENU`、`SCRIPT_EN_MODE` | **通过** — 已执行退出脚本；SD 卡已用 `hw_test.py stage ... clean --clean-chkdat` 清理 | 下次关门正常开机确认 `TEST MODE` 页已消失 |
| 11 | `enable-autorun` + `autorun-hello`（`AUTORUN.541`） | 显示 `K-5 IIs AUTORUN OK` 并写入 `CHKDAT.541` | **已加载并显示 2 行**：`Command is Rejected` / `Script is Finished`（未生成 `CHKDAT.541`） | 执行第 1 行前的握手指令 `0x1060B090` → `0x1060B7BA(0x20, 0x08)` 返回 `0x82`；根因已在 FrEmulator 复现（`InternalCmdBroker` 槽 `0x20` 要求 `0x1049E2F8(mgr,2) ∈ {2,3}` 且 `mgr[0] == 1`） |
