[English](telemetry-and-services.md) | 简体中文

# `(DebugMapper)` 遥测引擎、命名内存池与 64 个 C++ 服务类目录

> 数据来源：对 `fw/fwdc218b_dec.bin` 的静态分析（命名内存池引用扫描、标签提取与反汇编）。本文未在实机上验证。

## 1. 命名内存池分配器（`0x1062E64E` / `0x1062E686` / `0x1062E700`）

FR80 各子系统通过统一的带标签内存池分配缓冲区：
- `mem_pool_instance`（`0x1062E64E`）：获取全局内存池单例。
- `mem_alloc_named(mgr, size, flags, tag_str)`（`0x1062E686`）：全固件共 **306** 处 `LDI:32` 调用点，参数 `tag_str` 为带括号的 ASCII 类名/子系统名 `(ClassName)`。
- `mem_free_named(mgr, ptr, tag_str)`（`0x1062E700`）：释放对应缓冲区。

## 2. 64 个 C++ 服务与模块标签全表

`fw/fwdc218b_dec.bin` 内全部 **64** 处带括号标签横跨 UI、ISP、LiveView、摄像、音频、回放、USB/PTP、数码滤镜与工厂错误状态：

| 子系统域 | 标签（地址） | 引用数 | 首个引用 |
| --- | --- | --- | --- |
| UI / 控制 | `(ScreenControl)`（`0x107812D8`） | 3 | `0x104A8E5A` |
| ISP / 拍摄 | `(BayerFrameOperation)`（`0x1078225C`）、`(DpcService)`（`0x107823F4`）、`(FRes)`（`0x107827A4`）、`(ShootingInfo)`（`0x10782B8C`）、`(StoreImage)`（`0x10782C50`）、`(Suppre)`（`0x10782DB0`） | 2–10 | `0x104BF712`..`0x104D49BC` |
| 拍摄 / 后端 | `(CaptureProcess)`（`0x1078BA58`、`0x1078F3CC`）、`(CaptureCommand)`（`0x10797F44`）、`(BackEndContractor)`（`0x1078C130`）、`(BackEndBrowser)`（`0x1078CCC8`）、`(BackEndService)`（`0x1078CF5C`） | 1–45 | `0x104FF7A8`..`0x105CFC6A` |
| LiveView / 对焦 / 人脸 | `(LiveViewService)`（`0x1078FCD4`）、`(ContrastAfService)`（`0x107BB200`）、`(ContrastAfDetection)`（`0x107BB554`）、`(TrackObjectPipeService)`（`0x107BAC74`）、`(FaceDetectPipeService)`（`0x107BBCB4`） | 1–30 | `0x10552FEC`..`0x106406C6` |
| 摄像 / 音频 | `(Movie)`（`0x107A29D4`）、`(AudioService)`（`0x107BB608`）、`(PlaybackMovie)`（`0x107963BC`、`0x10796D4C`、`0x107BEC58`、`0x107C4CD0`）、`(MovieDigitalFilterParamServer)`（`0x107C7CCC`） | 1–4 | `0x1059EB5E`..`0x106BAB54` |
| 回放 / 索引 | `(IndexProcessPipeService)`（`0x10795884`）、`(PlaybackService)`（`0x107962CC`、`0x10796668`、`0x107977DC`） | 1–2 | `0x10598EEC`..`0x105CC702` |
| USB / PTP | `(PtpFileService)`（`0x1079CF9C`）、`(CUsbDeviceProtocolFactory)`（`0x1079E818`） | 1–2 | `0x105F68F0`、`0x10605AE8` |
| 调试 / 错误 | `(DebugMapper)`（`0x1078B428`）、`(FileNotFound)`（`0x107A0458`）、`(ReadError)`（`0x107A0468`）、`(IncorrectFile)`（`0x107A0474`）、`(WriteError)`（`0x107A0484`）、`(VerifyError)`（`0x107A0494`）、`(OtherError)`（`0x107A04A4`） | 1 | `0x104FCC2C`、`0x10610CEE..0x10610D16` |
| 数码滤镜 / HDR | `(DigitalFilterAfterCare)`、`(DigitalFilterBaseMake)`、`(DigitalFilterCross)`（×2）、`(DigitalFilterCustom)`（×4）、`(DigitalFilterExtractColor)`、`(DigitalFilterHdr)`、`(DigitalFilterMonotone)`、`(DigitalFilterPastel)`、`(DigitalFilterRetro)`、`(DigitalFilterServiceBase)`、`(DigitalFilterWaterColor)`、`(DigitalFilterMiniature)`、`(FilterDustAlart)`、`(DigitalFilterFreeRectRotation)`、`(DigitalFilterBubble)`、`(DigitalFilterToyCamera)`、`(CombineHighDynamicRangeImage)`（27 处）、`(DigitalFilterSoftFocus)`、`(DigitalFilterColor)`、`(DigitalFilterFishEye)`、`(DigitalFilterHighContrast)`、`(DigitalFilterPosterization)` | 1–27 | `0x1064A29A`..`0x106B7E10` |

## 3. `(DebugMapper)` 遥测序列化器（`0x104FCC10..0x104FED00`）

`DebugMapper`（`0x104FCC10`，标签 `0x1078B428`）将相机内部状态按结构化文本写出（辅助函数：`0x104FCE6C` 输出标签、`0x104FCD90` 输出数值、`0x104FCE24` 换行）。按输出顺序汇总全部 **55** 个 `[LABEL]` 字段：

| 分组 | 代码范围 | 遥测字段 | 数据来源对象 |
| --- | --- | --- | --- |
| 曝光 / APEX | `0x104FD0BC..0x104FD204` | `[TVD]`、`[AVD]`、`[SVD]`、`[XVD]`、`[PROGRAM MODE]`、`[AEB XVD]` | `*(ctx+0x1C)` 虚表 `+0x10`（索引 `0,1,2,...`） |
| SAFOX X 相位 AF | `0x104FD258..0x104FD460` | `[SELECT AREA]`、`[IN FOCUS AREA]`、`[PREDICTOR]`、`[DEFOCUS]`、`[INTEG TIME 2msStep]`、`[CAL FLAG]`、`[CONTRAST FLAG]`、`[PRECAL FLAG]`、`[SELECT SENSOR]` | 相位对焦测量结构 |
| 镜头 ROM | `0x104FD4B4..0x104FD5BC` | `[LENS KIND]`、`[LENS NO.]`、`[LC0]`、`[LC2]`、`[LC8]` | `*(ctx+0x3C)` 虚表 `+0x10` |
| 闪光 / P-TTL | `0x104FD610..0x104FD814` | `[STATUS]`、`[MODE]`、`[EXT MODE]`、`[MAG]`、`[TTLDAAchUp]`、`[TTLDAAchDown]`、`[TTLDABchUp]`、`[TTLDABchDown]` | P-TTL 预闪测光 A/B 通道 |
| 77 区测光 | `0x104FD86C..0x104FDE82` | `[LV' 1-77]`、`[DEB 0-31]`、`[BVD 1-77]` | 77 分区亮度/测光向量 |
| 电池 / 压降 A/D | `0x104FDF7C..0x104FE0D4` | `[KIND]`、`[STATE LEVEL BODY]`、`[STATE LEVEL GRIP]`、`[BODY NO LOAD A/D]`、`[BODY LOAD A/D]`、`[GRIP NO LOAD A/D]`、`[GRIP LOAD A/D]` | 机身与手柄空载/带载 A/D 读数 |
| 时滞 / 坏点 | `0x104FE11E..0x104FE4AA` | `[COUNT]`、`[RESULT]`、`[SWS-SWR Time]`、`[DPC COUNT]` | 半按至全按时滞与坏点计数 |
| 传感器硬件读出 | `0x104FE5F6..0x104FE9B6` | `[HW LV1 0/1]`、`[HW LV2 0/1]`、`[HW LV3 0]`、`[HW 1R2S BIN H 0]`、`[HW 1R2S 4 MIX 0]` | CMOS 合并 / 实时取景读出统计 |
| 多帧 AE | `0x104FEAE4..0x104FECAE` | `[TVD%x]`、`[AVD%x]`、`[SVD%x]`、`[XVD%x]`、`[AE ALG%x]`、`[LVD' 1-77%x]` | 按 `%x` 索引的逐帧 AE 日志 |

## 4. SR 评估二进制转储（`ENABLE_SR_EVALUATION`，`0x104FF788`）

当 `SYSPARAM` `ENABLE_SR_EVALUATION`（`idx 0x57`，`+0x24`）非零时，`0x104FF788`（`"(CaptureProcess)"`）：
1. 经 `mem_alloc_named` 分配 `0x4000`（16,384）字节。
2. 通过 `init_hub_settings_c_inst()`（`0x1049319E`）调用 `0x1049D226` 与 `0x1049ACF0` 拉取防抖评估遥测。
3. 格式化 `C:\SR%04d.bin`（`0x1078BA8C`）并将 `0x4000` 字节写入 SD 卡。
