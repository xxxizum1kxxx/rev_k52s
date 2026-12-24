English | [简体中文](telemetry-and-services.zh-CN.md)

# `(DebugMapper)` Telemetry, Named Allocator & 64 C++ Service Classes

> Provenance: static analysis of `fw/fwdc218b_dec.bin` (named-pool allocator xref scans, string/label extraction, and disassembly). Not verified on physical hardware.

## 1. Named Memory Pool Allocator (`0x1062E64E` / `0x1062E686` / `0x1062E700`)

FR80 subsystems allocate buffers through a central tagged slab/heap service:
- `mem_pool_instance` (`0x1062E64E`): returns the global pool manager singleton.
- `mem_alloc_named(mgr, size, flags, tag_str)` (`0x1062E686`): **306** `LDI:32` call sites across the firmware, each passing a parenthesized ASCII class/subsystem tag `(ClassName)`.
- `mem_free_named(mgr, ptr, tag_str)` (`0x1062E700`): frees a tagged buffer.

## 2. Complete 64-Class C++ Service & Module Catalog

All **64** parenthesized allocator/debug tags in `fw/fwdc218b_dec.bin` (unique module names span UI, ISP, LiveView, Movie, Audio, Playback, USB/PTP, Digital Filters, and Factory error states):

| Domain | Tag (`0x10xxxxxx`) | Refs | First Ref |
| --- | --- | --- | --- |
| UI / Control | `(ScreenControl)` (`0x107812D8`) | 3 | `0x104A8E5A` |
| ISP / Capture | `(BayerFrameOperation)` (`0x1078225C`), `(DpcService)` (`0x107823F4`), `(FRes)` (`0x107827A4`), `(ShootingInfo)` (`0x10782B8C`), `(StoreImage)` (`0x10782C50`), `(Suppre)` (`0x10782DB0`) | 2–10 | `0x104BF712`..`0x104D49BC` |
| Capture / Backend | `(CaptureProcess)` (`0x1078BA58`, `0x1078F3CC`), `(CaptureCommand)` (`0x10797F44`), `(BackEndContractor)` (`0x1078C130`), `(BackEndBrowser)` (`0x1078CCC8`), `(BackEndService)` (`0x1078CF5C`) | 1–45 | `0x104FF7A8`..`0x105CFC6A` |
| LiveView / AF / Face | `(LiveViewService)` (`0x1078FCD4`), `(ContrastAfService)` (`0x107BB200`), `(ContrastAfDetection)` (`0x107BB554`), `(TrackObjectPipeService)` (`0x107BAC74`), `(FaceDetectPipeService)` (`0x107BBCB4`) | 1–30 | `0x10552FEC`..`0x106406C6` |
| Movie / Audio | `(Movie)` (`0x107A29D4`), `(AudioService)` (`0x107BB608`), `(PlaybackMovie)` (`0x107963BC`, `0x10796D4C`, `0x107BEC58`, `0x107C4CD0`), `(MovieDigitalFilterParamServer)` (`0x107C7CCC`) | 1–4 | `0x1059EB5E`..`0x106BAB54` |
| Playback / Index | `(IndexProcessPipeService)` (`0x10795884`), `(PlaybackService)` (`0x107962CC`, `0x10796668`, `0x107977DC`) | 1–2 | `0x10598EEC`..`0x105CC702` |
| USB / PTP | `(PtpFileService)` (`0x1079CF9C`), `(CUsbDeviceProtocolFactory)` (`0x1079E818`) | 1–2 | `0x105F68F0`, `0x10605AE8` |
| Debug / Errors | `(DebugMapper)` (`0x1078B428`), `(FileNotFound)` (`0x107A0458`), `(ReadError)` (`0x107A0468`), `(IncorrectFile)` (`0x107A0474`), `(WriteError)` (`0x107A0484`), `(VerifyError)` (`0x107A0494`), `(OtherError)` (`0x107A04A4`) | 1 | `0x104FCC2C`, `0x10610CEE..0x10610D16` |
| Digital Filters / HDR | `(DigitalFilterAfterCare)`, `(DigitalFilterBaseMake)`, `(DigitalFilterCross)` (×2), `(DigitalFilterCustom)` (×4), `(DigitalFilterExtractColor)`, `(DigitalFilterHdr)`, `(DigitalFilterMonotone)`, `(DigitalFilterPastel)`, `(DigitalFilterRetro)`, `(DigitalFilterServiceBase)`, `(DigitalFilterWaterColor)`, `(DigitalFilterMiniature)`, `(FilterDustAlart)`, `(DigitalFilterFreeRectRotation)`, `(DigitalFilterBubble)`, `(DigitalFilterToyCamera)`, `(CombineHighDynamicRangeImage)` (27 refs), `(DigitalFilterSoftFocus)`, `(DigitalFilterColor)`, `(DigitalFilterFishEye)`, `(DigitalFilterHighContrast)`, `(DigitalFilterPosterization)` | 1–27 | `0x1064A29A`..`0x106B7E10` |

## 3. `(DebugMapper)` Telemetry Serializer (`0x104FCC10..0x104FED00`)

`DebugMapper` (`0x104FCC10`, tag `0x1078B428`) formats internal camera state into structured text dumps (via writer helpers `0x104FCE6C` label, `0x104FCD90` value, `0x104FCE24` newline). All **55** `[LABEL]` fields in exact dump order:

| Group | Code Range | Telemetry Fields | Backing Object / Source |
| --- | --- | --- | --- |
| Exposure / APEX | `0x104FD0BC..0x104FD204` | `[TVD]`, `[AVD]`, `[SVD]`, `[XVD]`, `[PROGRAM MODE]`, `[AEB XVD]` | `*(ctx+0x1C)` vtable `+0x10` (arg `0,1,2,...`) |
| SAFOX X Phase AF | `0x104FD258..0x104FD460` | `[SELECT AREA]`, `[IN FOCUS AREA]`, `[PREDICTOR]`, `[DEFOCUS]`, `[INTEG TIME 2msStep]`, `[CAL FLAG]`, `[CONTRAST FLAG]`, `[PRECAL FLAG]`, `[SELECT SENSOR]` | Phase-AF measurement block |
| Lens ROM | `0x104FD4B4..0x104FD5BC` | `[LENS KIND]`, `[LENS NO.]`, `[LC0]`, `[LC2]`, `[LC8]` | `*(ctx+0x3C)` vtable `+0x10` |
| Flash / P-TTL | `0x104FD610..0x104FD814` | `[STATUS]`, `[MODE]`, `[EXT MODE]`, `[MAG]`, `[TTLDAAchUp]`, `[TTLDAAchDown]`, `[TTLDABchUp]`, `[TTLDABchDown]` | P-TTL flash pre-flash metering channels A/B |
| 77-Zone Metering | `0x104FD86C..0x104FDE82` | `[LV' 1-77]`, `[DEB 0-31]`, `[BVD 1-77]` | 77-segment AE sensor luminance/brightness vectors |
| Battery / Power A/D | `0x104FDF7C..0x104FE0D4` | `[KIND]`, `[STATE LEVEL BODY]`, `[STATE LEVEL GRIP]`, `[BODY NO LOAD A/D]`, `[BODY LOAD A/D]`, `[GRIP NO LOAD A/D]`, `[GRIP LOAD A/D]` | Body & battery grip unloaded/loaded ADC readings |
| Timing / DPC | `0x104FE11E..0x104FE4AA` | `[COUNT]`, `[RESULT]`, `[SWS-SWR Time]`, `[DPC COUNT]` | Half-to-full shutter lag & defective pixel count |
| Sensor HW Readout | `0x104FE5F6..0x104FE9B6` | `[HW LV1 0/1]`, `[HW LV2 0/1]`, `[HW LV3 0]`, `[HW 1R2S BIN H 0]`, `[HW 1R2S 4 MIX 0]` | CMOS binning / LiveView readout mode metrics |
| Multi-Frame AE | `0x104FEAE4..0x104FECAE` | `[TVD%x]`, `[AVD%x]`, `[SVD%x]`, `[XVD%x]`, `[AE ALG%x]`, `[LVD' 1-77%x]` | Per-frame AE log (indexed by `%x`) |

## 4. SR Evaluation Binary Dump (`ENABLE_SR_EVALUATION`, `0x104FF788`)

When `SYSPARAM` `ENABLE_SR_EVALUATION` (`idx 0x57`, `+0x24`) is non-zero, `0x104FF788` (`"(CaptureProcess)"`):
1. Allocates `0x4000` (16,384) bytes via `mem_alloc_named`.
2. Calls `0x1049D226` and `0x1049ACF0` using `init_hub_settings_c_inst()` (`0x1049319E`) to fetch SR evaluation telemetry from the Body/SR CPU chain.
3. Formats `C:\SR%04d.bin` (`0x1078BA8C`) and writes all `0x4000` bytes to SD.
