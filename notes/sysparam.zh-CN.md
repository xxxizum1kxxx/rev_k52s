[English](sysparam.md) | 简体中文

# `SYSPARAM.TXT` 规格说明（K-5 IIs，固件 1.07）

以下全部 93 个键和解析规则均通过在 Nikon FrEmulator 中运行固件自身的 `SysParam_load`（`0x104A5ED2`）及其尾部辅助函数（`0x104A7ABA`）实测得到（`tools/fremu/K5SysParamHarness.java`）。原始输出见 [fremulator_sysparam_all.txt](fremulator_sysparam_all.txt)。

## 1. 加载与解析规则

- **触发时机**：仅在 `DEBUG_MODE` 开启（`flags_is_debug_mode_2` `0x10483EF0`）时，由 `SysParam_load_if_debug`（`0x104A5A78`）加载 `C:\SYSPARAM.TXT`（`0x10780724`）。
- **对象大小**：`0x198` 字节（在 `0x104A7BBA` 分配）。
- **读取上限**：`fs_stat` 返回的文件长度（`info + 0x10`）被截断到 `0x400`（1024）字节。
- **词法状态机**（`0x104A6076..0x104A61B0`）：
  - 在 `[KEY]` 之外遇到 `#`（`0x23`）或 `0x1A` 立即停止解析。
  - `[` 开启键名缓冲区（`R14 - 0xBA8`，128 字节）；`]` 结束键名并切到 `argv[0]`（`R14 - 0xB28`，步长 `0x80`）。
  - **空白符差异**：CR（`0x0D`）、LF（`0x0A`）和空格（`0x20`）在 `[KEY]` **之外**被忽略，但在 `[KEY]` **之内**会原样保留（因此 `[ KEY ]` 无法匹配）。
  - `,` 切换到下一个参数槽位；`@` 提交该条目，依次经 `strcmp`（`0x106EED9E`）与 `atoi`（`0x106EDBEA`）解析。
- **读取器**：`SysParam_get(obj, idx)`（`0x104A5ACE`）先检查 `obj->byte[0]`（`0x104A5AAA`），再通过 `0x10780E6C` 处的 89 项跳转表（`0x00..0x58`）取值。全部 158 处调用点已映射（重点消费者见第 5 节）。

## 2. 模拟新发现

- **精确键总数**：93 个（`00..92`），补全了此前 [sd-file-entrypoints.zh-CN.md](sd-file-entrypoints.zh-CN.md) 未列出的 8 个键：`ENABLE_SET_FLAVOR_OFFSET`、`TESE0`、`TESE1`、`TESE2`（原文拼写）、`LV_SVR_SHR_SETTING`、`LV_INTEG_TIME`、`LV_FIXED_GAIN`、`ENABLE_SR_EVALUATION`。
- **无条件置位的主导出标志**：`STOREGEN` 与 `STORE_CIS_INFO` 不读取任何参数（`argc=0`），只要出现就无条件写 `+0x002=1` 与 `+0x006`/`+0x007`。`STORECPU`、`STOREAE`、`STOREAF`、`STOREIQWD`、`STOREDP`、`STOREDEFECTPIXELDATA` 即使传入 `0` 也会把 `+0x002` 置为 `1`。
- **共享偏移**：`FORCE_LEXP_DPC` 和 `FORCE_EX_DPC` 写入同一字节 `+0x011`；`DIRECT_GAIN`（9 参）和 `CIS_DIRECT_GAIN`（2 参）共用使能字节 `+0x058`。
- **大块参数区**：`PM_PARAM` 读取 19 个整数（`+0x0A8:1B` 及 `+0x0AC..+0x0F3` 共 72 字节）；`DIRECT_GAIN` 读取 9 个整数（`+0x058`、`+0x05C` 及 `+0x070` 起 32 字节）。

## 3. 配套工具

使用 `tools/make_sysparam.py` 查询、生成与校验 `SYSPARAM.TXT`（`--emulate` 调用 `K5SysParamHarness` 实跑）：

```bash
python3 tools/make_sysparam.py keys --risk display-safe
python3 tools/make_sysparam.py write "/Volumes/K-5 II s" --preset laptime
python3 tools/make_sysparam.py check sdcard/sysparam-laptime/SYSPARAM.TXT --emulate
```

高风险校准键（`calib-dangerous`：`PM_PARAM`、`DO_DA_CALIB`、`DAC_*`、`DA_*`）默认拒绝生成，需显式传入 `--allow-dangerous`。

## 4. 完整键表（93 项）

| # | 键名 | 参数个数 | 风险等级 | 对象偏移 | 备注 |
| --- | --- | --- | --- | --- | --- |
| 00 | `STOREPREBAYER` | 1 | dump | `+0x008:1B(bool)` | |
| 01 | `STOREBAYER` | 1 | dump | `+0x009:1B(bool)` | |
| 02 | `STOREPREDARK` | 1 | dump | `+0x00A:1B(bool)` | |
| 03 | `STOREGEN` | 0 | dump | `+0x002:1B(1) +0x006:1B(1)` | 无条件置位 |
| 04 | `STORE_CIS_INFO` | 0 | dump | `+0x002:1B(1) +0x007:1B(1)` | 无条件置位 |
| 05 | `STORECPU` | 1 | dump | `+0x002:1B(1) +0x003:1B(bool)` | 始终置 `+0x002=1` |
| 06 | `STOREAE` | 1 | dump | `+0x002:1B(1) +0x004:1B(bool)` | 始终置 `+0x002=1` |
| 07 | `STOREAF` | 1 | dump | `+0x002:1B(1) +0x005:1B(bool)` | 始终置 `+0x002=1` |
| 08 | `STOREIQWD` | 1 | dump | `+0x002:1B(1) +0x006:1B(1) +0x01B:1B(bool)` | 始终置 `+0x002/+0x006=1` |
| 09 | `STOREDP` | 1 | dump | `+0x002:1B(1) +0x006:1B(1) +0x00B:1B(bool)` | 始终置 `+0x002/+0x006=1` |
| 10 | `STOREDEFECTPIXELDATA` | 1 | dump | `+0x002:1B(1) +0x00C:1B(bool)` | 始终置 `+0x002=1` |
| 11 | `FORCENR` | 1 | pipeline-alter | `+0x01C:1B(bool)` | |
| 12 | `DISABLENR` | 1 | pipeline-alter | `+0x090:1B(bool)` | |
| 13 | `DISABLE_HW_DPC` | 1 | pipeline-alter | `+0x00E:1B(bool)` | |
| 14 | `DISABLE_EX_DPC` | 1 | pipeline-alter | `+0x00F:1B(bool)` | |
| 15 | `DISABLE_BLACK_DPC` | 1 | pipeline-alter | `+0x010:1B(bool)` | |
| 16 | `FORCE_LEXP_DPC` | 1 | pipeline-alter | `+0x011:1B(bool)` | 与 `FORCE_EX_DPC` 共用 `+0x011` |
| 17 | `FORCE_EX_DPC` | 1 | pipeline-alter | `+0x011:1B(bool)` | 与 `FORCE_LEXP_DPC` 共用 `+0x011` |
| 18 | `FORCE_HW_DPC` | 2 | pipeline-alter | `+0x012:1B(bool) +0x014:2B` | |
| 19 | `DISABLE_ALL_NR` | 1 | pipeline-alter | `+0x016:1B(bool)` | |
| 20 | `DISABLEDPC` | 1 | pipeline-alter | `+0x00D:1B(bool)` | |
| 21 | `DISABLEBAYFLT` | 1 | pipeline-alter | `+0x017:1B(bool)` | |
| 22 | `FORCEBAYFLT` | 1 | pipeline-alter | `+0x018:1B(bool)` | |
| 23 | `DISABLEBAYPREFLT` | 1 | pipeline-alter | `+0x019:1B(bool)` | |
| 24 | `FORCEBAYPREFLT` | 1 | pipeline-alter | `+0x01A:1B(bool)` | |
| 25 | `CIS_SVR_SHR_SETTING` | 3 | pipeline-alter | `+0x01F:1B(bool) +0x094:4B` | |
| 26 | `STOREVFPNDATA` | 1 | dump | `+0x022:1B(bool)` | |
| 27 | `DISABLEVFPNCOR` | 1 | pipeline-alter | `+0x091:1B(bool)` | |
| 28 | `FORCE_FINE_SHARPNESS` | 1 | pipeline-alter | `+0x01E:1B(bool)` | |
| 29 | `BULB_DEBUG` | 1 | pipeline-alter | `+0x002:1B(bool) +0x098:1B(bool)` | |
| 30 | `PM_PARAM` | 19 | calib-dangerous | `+0x0A8:1B(bool) +0x0AC:72B` | |
| 31 | `DO_DA_CALIB` | 2 | calib-dangerous | `+0x0F4:1B(bool) +0x0F8:4B` | 读取索引 `0x22` |
| 32 | `DAC_SIZE_LIMIT` | 2 | calib-dangerous | `+0x0FD:3B` | |
| 33 | `DA_PARAM` | 3 | calib-dangerous | `+0x101:5B` | |
| 34 | `DAC_PARAM` | 3 | calib-dangerous | `+0x106:1B(bool) +0x108:4B` | |
| 35 | `DAC_DUMP` | 1 | calib-dangerous | `+0x110:1B(bool)` | |
| 36 | `DA_TONE_FLAT` | 1 | calib-dangerous | `+0x111:1B(bool)` | |
| 37 | `DA_DIS_DAC_CORRECT` | 1 | calib-dangerous | `+0x112:1B(bool)` | |
| 38 | `DAC_STORE_IMG` | 1 | calib-dangerous | `+0x113:1B(bool)` | |
| 39 | `DAC_DEBUG_MODE_BREAK` | 1 | calib-dangerous | `+0x114:1B(bool)` | DA 循环中清除调试模式（索引 `0x2A`） |
| 40 | `DIRECT_GAIN` | 9 | pipeline-alter | `+0x058:1B(1) +0x05C:4B +0x070:32B` | 与 `CIS_DIRECT_GAIN` 共用 `+0x058` |
| 41 | `ENABLE_PHASE_CTL_GUI` | 1 | pipeline-alter | `+0x115:1B(bool)` | |
| 42 | `STORE_CAF` | 1 | dump | `+0x002:1B(bool) +0x116:1B(bool)` | |
| 43 | `STORE_LVAE` | 1 | dump | `+0x002:1B(bool) +0x117:1B(bool)` | |
| 44 | `DISABLE_BULB_ALG` | 1 | pipeline-alter | `+0x118:1B(bool)` | |
| 45 | `LV_MODE` | 2 | pipeline-alter | `+0x119:1B(bool) +0x11C:4B` | |
| 46 | `LV_DEBUG_SW` | 1 | pipeline-alter | `+0x120:1B(bool)` | |
| 47 | `ENABLE_ROLLING_CAPTURE` | 2 | pipeline-alter | `+0x121:3B` | |
| 48 | `ENABLE_ROLLING_STILL` | 4 | pipeline-alter | `+0x124:1B(bool) +0x150:4B` | |
| 49 | `ENABLE_RELEASE_LAP_TIME_DISPLAY` | 1 | **display-safe** | `+0x125:1B(bool)` | 读取索引 `0x58`；`0x1052AE12..0x1052AFA2` 在单次连拍内累加 `obj->half[0xC34]`（松手结束时由 `0x1052CEC6` 归零），第 10 张对第 2..10 张间隔求均值（`/9`）并发送事件 `0x00D00027` → `half[0x6E8]` → UI `0x102AA564`。K-5 IIs 1.07 实测单拍与 10+ 连拍均未在背面 LCD/肩屏见到可见叠加 |
| 50 | `ENABLE_SVD_1EV_UP` | 1 | pipeline-alter | `+0x126:1B(bool)` | |
| 51 | `DISABLE_V_SHADING_CORR` | 1 | pipeline-alter | `+0x127:1B(bool)` | |
| 52 | `DISABLE_H_SHADING_CORR` | 1 | pipeline-alter | `+0x128:1B(bool)` | |
| 53 | `ENABLE_SUPER_HIGH_ISO_NR` | 1 | pipeline-alter | `+0x129:1B(bool)` | |
| 54 | `DISABLE_SUBSTRACT_OB` | 1 | pipeline-alter | `+0x12A:1B(bool)` | |
| 55 | `ENABLE_DUMMY_RELEASE` | 1 | pipeline-alter | `+0x12B:1B(bool)` | |
| 56 | `ENABLE_DARK_FRAME_TV_RATIO` | 2 | pipeline-alter | `+0x12C:1B(bool) +0x12E:2B` | |
| 57 | `ENABLE_STORE_DFS_FRAME` | 1 | dump | `+0x130:1B(bool)` | |
| 58 | `ENABLE_SET_ADDTIONAL_OB` | 2 | pipeline-alter | `+0x131:3B` | |
| 59 | `ENABLE_SET_FLAVOR_OFFSET` | 2 | pipeline-alter | `+0x134:1B(bool) +0x136:2B` | 此前未列出 |
| 60 | `ENABLE_FORCE_ACT_OB_CORRECT` | 1 | pipeline-alter | `+0x138:1B(bool)` | |
| 61 | `DISABLE_ACT_OB_CORRECT` | 1 | pipeline-alter | `+0x139:1B(bool)` | |
| 62 | `DISABLE_BAYER_ALL_FILTER` | 1 | pipeline-alter | `+0x13A:1B(bool)` | |
| 63 | `DISABLE_CIS_GAIN_DOWN` | 1 | pipeline-alter | `+0x13B:1B(bool)` | |
| 64 | `ENABLE_SET_CIS_GAIN_DOWN` | 2 | pipeline-alter | `+0x13C:1B(bool) +0x13E:2B` | |
| 65 | `ENABLE_SET_ADD_DFS_OFFSET` | 2 | pipeline-alter | `+0x140:1B(bool) +0x146:2B` | |
| 66 | `ENABLE_STILL_WINDOW_MODE` | 3 | pipeline-alter | `+0x141:5B` | |
| 67 | `ENABLE_V_SHADING_COEF_FIXED` | 2 | pipeline-alter | `+0x148:1B(bool) +0x14C:4B` | |
| 68 | `KILL_LV_AE` | 3 | pipeline-alter | `+0x154:1B(bool) +0x158:8B` | |
| 69 | `LV_INVALID_OFFSET_V` | 1 | pipeline-alter | `+0x160:1B(bool)` | |
| 70 | `CIS_DIRECT_GAIN` | 2 | pipeline-alter | `+0x058:1B(bool) +0x060:16B` | 与 `DIRECT_GAIN` 共用 `+0x058` |
| 71 | `CIS_SELECT_OFF` | 1 | pipeline-alter | `+0x161:1B(bool)` | |
| 72 | `CIS_CLAMP_OFF` | 1 | pipeline-alter | `+0x162:1B(bool)` | |
| 73 | `CIS_STILL_BLACK_DUMMY` | 2 | pipeline-alter | `+0x163:3B` | |
| 74 | `SET_STILL_CLAMP_LEVEL` | 2 | pipeline-alter | `+0x166:1B(bool) +0x168:2B` | |
| 75 | `SET_STILL_CLAMP_AREA` | 3 | pipeline-alter | `+0x16A:1B(bool) +0x16C:4B` | |
| 76 | `CAPTURE_ALL_PIXEL` | 1 | pipeline-alter | `+0x170:1B(bool)` | |
| 77 | `CAPTURE_ALL_PIXEL_V` | 1 | pipeline-alter | `+0x171:1B(bool)` | |
| 78 | `CIS_READOUT_UPSIDEDOWN` | 1 | pipeline-alter | `+0x172:1B(bool)` | |
| 79 | `WAIT_CLOSING_CURTAIN` | 1 | pipeline-alter | `+0x173:1B(bool)` | |
| 80 | `CHANGE_CIS_AD_TIMING` | 2 | pipeline-alter | `+0x174:2B` | |
| 81 | `DIS_ISO_ADJ_GAIN` | 1 | pipeline-alter | `+0x176:1B(bool)` | |
| 82 | `DIS_RGB_ADJ_GAIN` | 1 | pipeline-alter | `+0x177:1B(bool)` | |
| 83 | `LIVEVIEW_TEMPERATURE_FREE` | 1 | pipeline-alter | `+0x179:1B(bool)` | |
| 84 | `SET_CIS_STILL_HD_CYCLE` | 2 | pipeline-alter | `+0x17A:1B(bool) +0x17C:2B` | |
| 85 | `ENABLE_SR_TRIGGER_26KHZ` | 1 | pipeline-alter | `+0x17E:1B(bool)` | |
| 86 | `TESE0` | 2 | pipeline-alter | `+0x17F:5B` | 原文拼写 `TESE0`；此前未列出 |
| 87 | `TESE1` | 2 | pipeline-alter | `+0x184:1B(bool) +0x188:4B` | 原文拼写 `TESE1`；此前未列出 |
| 88 | `TESE2` | 2 | pipeline-alter | `+0x18C:1B(bool) +0x190:4B` | 原文拼写 `TESE2`；此前未列出 |
| 89 | `LV_SVR_SHR_SETTING` | 3 | pipeline-alter | `+0x021:1B(bool) +0x09A:4B` | 尾部辅助函数；此前未列出 |
| 90 | `LV_INTEG_TIME` | 2 | pipeline-alter | `+0x020:1B(bool) +0x0A0:4B` | 尾部辅助函数；此前未列出 |
| 91 | `LV_FIXED_GAIN` | 2 | pipeline-alter | `+0x02C:1B(bool) +0x0A4:4B` | 尾部辅助函数；此前未列出 |
| 92 | `ENABLE_SR_EVALUATION` | 1 | pipeline-alter | `+0x024:1B(bool)` | 尾部辅助函数；此前未列出 |

## 5. 高价值消费者与 `SysParam_get` 索引摘录

来自 `0x10780E6C` 完整 89 项跳转表与全固件 158 处 `0x104A5ACE` 调用点的静态扫描：

| `idx` | 偏移 | 键名 | 调用点 | 观察到的行为 |
| --- | --- | --- | --- | --- |
| `0x22` | `+0x0F4` | `DO_DA_CALIB` | `0x102AFC00` | 进入 DA 校准循环 |
| `0x26` | `+0x110` | `DAC_DUMP` | `0x1053BEBE` | 写出 `C:\%08d.bin`（`0x1078F4CC`） |
| `0x29` | `+0x113` | `DAC_STORE_IMG` | `0x10535654`、`0x1053BF66` | 写出 `C:\%08d.jpg`（`0x1078F4D8`） |
| `0x2A` | `+0x114` | `DAC_DEBUG_MODE_BREAK` | `0x102B05E0` | 调用 `0x104F786A` 清除 `DEBUG_MODE` |
| `0x2B` | `+0x115` | `ENABLE_PHASE_CTL_GUI` | 6 处（`0x102A89A2`..`0x10556CE0`） | 相位控制调试界面开关 |
| `0x40` | `+0x116` | `STORE_CAF` | `0x105444CA`、`0x10544584`、`0x105560B6` | 反差对焦数据导出 |
| `0x41` | `+0x117` | `STORE_LVAE` | `0x1050E856`、`0x105444E0`、`0x105560DC` | 实时取景 AE 导出 |
| `0x42` | `+0x119` | `LV_MODE` | `0x105526DC` | 实时取景模式覆写 |
| `0x43` | `+0x120` | `LV_DEBUG_SW` | `0x105330EC`、`0x10545E7C`、`0x10546E74` | 实时取景调试开关 |
| `0x44` | `+0x154` | `KILL_LV_AE` | 5 处（`0x105444F6`..`0x10551BD2`） | 关闭实时取景自动曝光 |
| `0x4D` | `+0x170` | `CAPTURE_ALL_PIXEL` | 4 处（`0x1052BF0C`..`0x106AF09E`） | 传感器全像素读出模式 |
| `0x54` | `+0x179` | `LIVEVIEW_TEMPERATURE_FREE` | `0x1053B12C` | 将 `obj+0x478/0x47A/0x47C` 处的 3 个温控阈值覆写为 `200, 210, 220`（`0xC8, 0xD2, 0xDC`）—— **慎用：绕过过热保护** |
| `0x56` | `+0x17E` | `ENABLE_SR_TRIGGER_26KHZ` | `0x106AF084` | 启用 26 kHz SR 触发路径 |
| `0x57` | `+0x024` | `ENABLE_SR_EVALUATION` | `0x104FF788` | 在 `"(CaptureProcess)"`（`0x1078BA58`）导出 `0x4000` 字节 |
| `0x58` | `+0x125` | `ENABLE_RELEASE_LAP_TIME_DISPLAY` | `0x1052AE46`、`0x10533E60` | 生产者 `0x1052AE12..0x1052AFA2` 在第 2 张清零 `0xC005E1B0`、记录第 2..10 张并除以 `9`，发出事件 `0x00D00027` → `half[0x6E8]`；消费者 `0x102AA564`（虚表 `0x1071A43C`）仅在 **`obj+0x350 == 1`** 时才写入 `R9+0x0C = 3, R9+0x08 = half[0x6E8]`，解释了普通连拍无叠加显示的现象 |

其中 `0x04`（`+0x006`）共 20 处调用、`0x10`（`+0x016`，`DISABLE_ALL_NR`）共 12 处，`idx 0x47` 无条件返回 `0`（`0x104A5E76`）。
