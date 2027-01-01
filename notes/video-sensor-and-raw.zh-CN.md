[English](video-sensor-and-raw.md) | 简体中文

# Live View 传感器读出、曝光控制、帧率与 `C:\MOV%04d.RAW`（V3）

> 来源说明：基于 `fw/fwdc218b_dec.bin` 的静态反汇编与 `SYSPARAM` 跳转表扫描。未修改磁盘固件，未在实机上执行写入测试。

## 1. `(LiveViewService)` 内置 RAW 导出钩子（`C:\MOV%04d.RAW` / `C:\Pch%04d.raw`）

两处内置 RAW 转储均位于 `(LiveViewService)`（`0x10552AFE..0x10552C56`）：

| 函数 | 虚拟地址 | 已验证行为 |
| --- | --- | --- |
| `lv_raw_dump_pch` | `0x10552AFE` | 由 `0x10545EC0` 调用。按 `*(uint16_t*)(cfg + 0x80) * *(uint16_t*)(cfg + 0x62)`（`cfg = *(obj + 0x120C)`）计算字节数，格式化 `C:\Pch%04d.raw`（`0x1078FC3C`），经文件系统虚表（`+0x28` open、`+0x40` write、`+0x30` close）写入 SD，计数器对 `9999`（`0x270F`）取模。 |
| `lv_raw_dump_movie` | `0x10552BDE` | 递增全局帧计数器 **`0xC0006558`**，格式化 `C:\MOV%04d.RAW`（`0x1078FC4C`），从环形缓冲 **`*(obj + 0x138C + *(obj + 0x139C) * 4)`** 取出帧指针，并经 `init_hub_settings_c_inst`（`0x1049319E`）→ `+0x2C` → `0x10669982` 同步写入 SD。 |

**RAW 视频可行性结论**：`lv_raw_dump_movie` 证明固件在 Live View 期间本身已维护多槽原始帧环形缓冲（`obj+0x138C`，索引 `obj+0x139C`）；但原厂通过同步 FAT 文件虚表（`0x1058EFB4` / `+0x40`）逐帧写入 SD 的方式仅适合**短时诊断/抓帧**，若要持续录制 RAW 视频必须结合 `[Zoom]` 裁切缩小帧尺寸并引入异步 DMA 写入路径。

## 2. CMOS 驱动模式与寄存器诊断

| 锚点 | 虚拟地址 | 说明 |
| --- | --- | --- |
| `lv_cis_config_lookup` | `0x10552664` | 8 处调用（`0x105457F2..0x10554EFC`），解析 IMX071 时序/读出描述结构 |
| `lv_cis_mode_apply` | `0x10552378` | 6 处调用（`0x1054567E..0x10554F38`），切换 CIS 驱动模式并返回写入 `obj+0x120C` 的配置指针 |
| `[LVS] CHANGE CIS DRIVE MODE 0/1` | `0x10554E42` / `0x10554F0E` | 切换 Live View 驱动模式 `0` / `1`，更新 `obj+0x3774` / `obj+0x120C` 并置脏标志 `obj+0x4261 = 1` |
| `[SENSOR REG]` 导出 | `0x10556320` | 从 `*(obj + 0x84)` 虚表读取 `(reg_idx, uint16_t val)` 成对寄存器，经 `DebugMapper` 写入器（`0x104FCE6C`、`0x104FCD90`、`0x104FCE24`）输出到 `obj + 0x39F4` |

### `CAutoExposureService`（`0x104DA07E`，字符串 `0x10784298..0x10784A00`）

明确暴露 Sony IMX071 实时读出与测光模型：
- **`ESensorMode`**：`0: HBin`（水平合并）、`1: HFul`（水平全读出）、`2: 9Mix`（9 像素合并/低光）。
- **`EFlickerFreq`**：`0: NoDe`、`1: 50Hz`、`2: 60Hz`、`3: Unkn`。
- **APEX 公式**：`iBv8 = iAv8 + iTv8 - iXv8 - iSv8 - iLogMag8`（Q3 / 1/8 EV 精度）。
- **传感器裁切窗口**：`[Zoom] StartX / StartY / SizeH / SizeV`（`0x10784678`）—— 是评估 1:1 裁切录影的直接入口。
- **机械光圈约束**：`MOVIE RECOMMEND AV`（`0x104208A4`）与 `[P-Line] IsNoLens / IsPermitAvRing`（`0x1078430C`）共同决定录影期间光圈拨杆策略。

## 3. 已验证 Live View / 曝光 `SYSPARAM.TXT` 钩子

来自 `SysParam_get`（`0x104A5ACE`，89 项跳转表 `0x10780E6C`）及尾部解析器（`0x104A7ABA`）：

| 键名 | `idx` / 对象偏移 | 已验证调用点 | 作用 |
| --- | --- | --- | --- |
| `LV_MODE` | `idx 0x42`（`+0x119`） | `0x105526DC` | Live View 模式覆盖 |
| `LV_DEBUG_SW` | `idx 0x43`（`+0x120`） | `0x105330EC`、`0x10545E7C`、`0x10546E74` | 开启 LV 诊断转储（`LvGn/AeDa/CAF%04d.txt` @ `0x105564B0..C0`） |
| `KILL_LV_AE` | `idx 0x44`（`+0x154`） | `0x105444F6`、`0x10545BF0`、`0x10545E92`、`0x10551AF6`、`0x10551BD2` | 冻结 Live View 自动曝光环（手动快门/ISO 锁定基础） |
| `LV_INVALID_OFFSET_V` | `idx 0x45`（`+0x160`） | `0x1054664A` | 垂直读出偏移覆盖 |
| `CAPTURE_ALL_PIXEL` | `idx 0x4D`（`+0x170`） | `0x1052BF0C`、`0x1052C732`、`0x106ADE36`、`0x106AF09E` | 全像素 CIS 读出切换 |
| `CAPTURE_ALL_PIXEL_V` | `idx 0x4E`（`+0x171`） | `0x1052C052`、`0x1052C74E` | 垂直全像素读出切换 |
| `CIS_READOUT_UPSIDEDOWN` | `idx 0x4F`（`+0x172`） | `0x1052BF78`、`0x106ADE20` | 传感器 180° 倒置读出 |
| `LV_SVR_SHR_SETTING` | 尾部解析（`0x104A7AC6`，`+0x021`/`+0x09A`） | 直接结构体读取 | LV 手动快门寄存器设置（不经 `jtbl[0x00..0x58]`） |
| `LV_INTEG_TIME` | 尾部解析（`0x104A7B12`，`+0x020`/`+0x0A0`） | 直接结构体读取 | 固定 LV 积分时间（曝光时长） |
| `LV_FIXED_GAIN` | 尾部解析（`0x104A7B4C`，`+0x02C`/`+0x0A4`） | 直接结构体读取 | 固定 LV 模拟/数字增益 |

## 4. Wave 2.5 更新：IMX071 `SVR`/`SHR` 精确公式与快门角度表

来自 `LiveViewService`（`0x10556D32..0x10556E48`）与 `TimingMgr`（`0x107C557C`）：
- **`V_fw = floor((T_VD_us * 1000) / T_H_ns)`**、**`SVR = floor(exp_us / T_VD_us)`**、**`SHR = V_fw - floor(((exp_us - SVR * T_VD_us) * 1000) / T_H_ns)`**。
- **`LV_SVR_SHR_SETTING`**（`+0x21`/`+0x9A`/`+0x9C`）直接**绕过** `LV_INTEG_TIME` 所需的 DebugMode slot 3 门禁（`0x10556CD4`），调用 `CCisDriver::set_svr_shr`（`0x106974BC`）。注意两条路径均未对 `SVR`/`SHR` 做 `0..0xFFF` 钳位，且若同时开启 `CIS_SVR_SHR_SETTING`（`idx 0x1D`）会被后者覆盖。
- **180° 快门角度典型值**：
  - `1080p25` / `720p25`（Row 2，`V_fw=2000, T_H=20.00 µs`）：`1/50 s` = **`(SVR=0, SHR=1000)`**（`20,000 µs`）；`1/25 s` = `(1, 2000)`。
  - `720p30`（Row 4，`V_fw=1500, T_H=22.22 µs`）：`1/60 s` = **`(SVR=0, SHR=750)`**（`16,667 µs`）；`1/30 s` = `(1, 1500)`。
  - `24p`（Row 1，`V_fw=2175, T_H=19.15 µs`）：`1/48 s` = **`(SVR=0, SHR=1088)`**（`20,814 µs`）。
- **Row 3（`48 fps`）表项错配**：`0x107C554C[3]` = `2176`（从 Row 1 `24 fps` 误抄），而实算 `V_fw` = **`1087`**（`2176 / 2 = 1088`）。
- **实机硅片边界实测（K-5 IIs 1.07 静态 LV `0x03` 下 `LV_SVR_SHR_SETTING`）**：
  - `LV_FIXED_GAIN=1,32768` + `LV_SVR_SHR_SETTING=1,0,750`（未开 `KILL_LV_AE`）：传感器快门与增益被锁死，高光下仍在运行的 `LiveViewAeSolver` 被迫驱动镜头机械光圈收缩压亮度；
  - `KILL_LV_AE=1,10000,32768` + `LV_SVR_SHR_SETTING=1,0,0`：彻底冻结光圈与 ISO，且 **`SHR = 0` 直接导致 LiveView 100% 全黑**（证实固件无下限钳位，IMX071 在 `SHR = 0` 处复位脉冲撞车）；
  - `KILL_LV_AE=1,10000,32768` + `LV_SVR_SHR_SETTING=1,0,10`：立刻恢复明亮且锁定的实时取景（严格控制变量实锤全黑源于 `SHR = 0`）；
  - `KILL_LV_AE=1,10000,32768` + `LV_SVR_SHR_SETTING=1,0,4095`（`0x0FFF > V_fw`）：**明亮流畅且零崩溃/不黑屏**——行比较器在 VSYNC 复位前永不匹配 `4095`，不触发电子快门复位脉冲，安全退化为 360° 全帧积分；
  - `KILL_LV_AE=1,10000,32768` + `LV_SVR_SHR_SETTING=1,1,750`：保持正常刷新率无 15 fps 降半，常规静态 LV 模式 `0x03` 忽略跨帧 `SVR`（双帧慢门分支在 `0x10556E80` 受 `LV == 0x0A` 门控）。
- 完整 256 寄存器映射、18 种 LV 读出描述与已证实 SPI/驱动 Bug（**S1-B1..B9**）：[imx071-sensor-modes.zh-CN.md](imx071-sensor-modes.zh-CN.md)、[firmware-bugs-and-audit.zh-CN.md](firmware-bugs-and-audit.zh-CN.md)。
