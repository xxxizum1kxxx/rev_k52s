[English](filmsim.md) | 简体中文

# 模块 2：12 槽交互式虚拟胶片仓（`mods/filmsim` — 按需启用）

在默认强制启用的 `bugfix` 底座之上，通过向 [`mods/build_fw.py`](../../mods/build_fw.py) 传入 `--enable filmsim` 即可启用胶片模拟模块：

```bash
python3 mods/build_fw.py build --enable filmsim --out /tmp/k5iis_bugfix_filmsim.bin
python3 mods/build_fw.py write-sd --enable filmsim --sd-root "/Volumes/K-5 II s"
```

> Custom Image 三层 Q13 色彩管线、MakerNote `0x021A`/`0x021B` 与 `PDCU-MOD` 0 LSB 等价性的完整逆向证明见 [../../notes/custom-image-and-filmsim.zh-CN.md](../../notes/custom-image-and-filmsim.zh-CN.md)。

## 1. 架构特性与零副作用隔离

- **ROM / SRAM 物理空间正交隔离**：汇编 [`mods/filmsim/filmsim.s`](../../mods/filmsim/filmsim.s) 写入 `0x107CD800..0x107CE7FF`，将 20 种机身语言的 `ID=619`（原「淡雅 Muted」槽位重命名为 `"Film"`/`"FILM"`）写入 `0x107CE800..0x107CEFFF`，运行期可变状态置于片上 SRAM `0x6A017800..0x6A0178FF`（与 `mods/bugfix` 的 `0x107D2000` Cave 完全无重叠）。
- **严格限定在「自定义影像」界面（`Screen 0x0113`）**：
  - 仅挂接 `Screen 0x0113` 专属虚表 `onShow`（`0x1070FE6C`）与 `onHide`（`0x1070FE74`）、4 个 `key_is_*` 按键函数（轮询严格限制在 UI 线程 `key_is_rising` `0x104B744E`）、`custom_image_get_ccm_desc`（`0x104F04F8`）、`0x104AF652` 处的 4 字节 OSD DMA 提交指针，以及 `0x1048B4F6` 处的 4 字节 `UserSettings::saveToNvram` 写入保护指针（`filmsim_nvram_save_hook`：写入 NOR Flash `0x10004000` 期间自动将受胶片覆盖的槽位 `5` 临时还原为原 `Muted` 滑块，写完后立即恢复运行态胶片滑块，彻底杜绝任意非 `MUTED` 状态下关机污染 NVRAM）。
  - **INFO 主页 / 回放 / LiveView / 常规菜单 100% 零影响**：退出界面绝不清屏抹黑，回放模式单按 `ERASE` 正常删片，未打开胶片仓菜单时 `GREEN` 绿键 100% 保留原厂滑块归零功能。
  - **`MENU + 开机` 应急直通保护**：采用冷启动懒激活魔数（`FLM1` / `CISC`）与 `MENU` 直通开关，按住 `MENU` 开机时所有钩子自动旁路，直接进入官方升级器。

## 2. 内置 12 槽胶片预设（共 3 页）

全部色彩矩阵均严格保持 D65 白点中性（Q13 每行和恒等于 `8192`），并通过固件原生 `0x104EAE70` 与宾得原厂饱和度、色调、对比度、锐度滑块实时级联生效；切换滤镜（包括切回 `00 NATIVE` 原厂 `Muted`）会统一将对应槽位默认滑块同步写入槽位 `5` 的客户端缓存（`uset + 0x14`）与全局共享主设置区（`*(uset + 0x0C)`，确保退出重进 `Screen 0x0113`、实拍及预览执行 `0x1048D0DC` 时完整保持预设滑块及后续手动微调）、更新 `ModeParam[5]` 默认刻度（`0xC005D464`）及 `GREEN` 键重置目标，并在非 LV 的「上一张照片预览」模式下实时触发 `0x10237818`（`0x01120052` `cmd=0x1C` → `0x10502B84`）重新冲印预览图：

| 分页 | 槽位 | 名称 | 状态角标 | 默认滑块（对比 / 锐度 / 高低调 / 高光 / 阴影） | 色彩风格概述 |
| --- | --- | --- | --- | --- | --- |
| **1/3 `PENTAX EXT`** | `00` | `NATIVE`（`MUTED`） | *（不显示）* | `-3 / -2 / +4 / 0 / 0`（原厂 `Muted` 默认值） | 保持宾得原厂宿主槽位原始矩阵 |
| **1/3 `PENTAX EXT`** | `01` | `SATOBI`（里び） | `[SATOBI]` | `+2 / 0 / 0 / 0 / 0` | 怀旧乡野大地色、橄榄绿与微青暖调天空 |
| **1/3 `PENTAX EXT`** | `02` | `FLAT` | `[FLAT]` | `-4 / 0 / 0 / 0 / 0` | 低饱和度宽容后期基准，完整保留肤色与暗部过渡 |
| **1/3 `PENTAX EXT`** | `03` | `GOLD` | `[GOLD]` | `0 / -3 / 0 / 0 / 0` | 黄金时刻暖金阳光与柔和肤色响应 |
| **2/3 `4-SEASONS`** | `04` | `HARUBENI`（春紅） | `[HARUBENI]` | `+2 / -1 / 0 / 0 / -2`（展开明暗部） | 宾得四季·春：柔暖樱粉与清透浅青天空 |
| **2/3 `4-SEASONS`** | `05` | `KATEN`（夏茜） | `[KATEN]` | `+4 / +1 / 0 / +3 / -3`（展开明暗部） | 宾得四季·夏：浓郁晚霞绯红与深邃琥珀暖调 |
| **2/3 `4-SEASONS`** | `06` | `KYUSHU`（九秋） | `[KYUSHU]` | `+1 / 0 / -1 / 0 / -1`（展开明暗部） | 宾得四季·秋：金秋红叶与深钴蓝天空（`PDCU-MOD` 基准验证） |
| **2/3 `4-SEASONS`** | `07` | `FUYUNO`（冬野） | `[FUYUNO]` | `+4 / +1 / +3 / -4 / +4`（展开明暗部） | 宾得四季·冬：冷冽空气感、克制暖色与纯净暗部层次 |
| **3/3 `FILM SIM`** | `08` | `CLASSIC CHROME` | `[C-CHROME]` | `0 / 0 / 0 / 0 / 0`（中间态） | 纪实印刷感：收敛红黄饱和度、深青蓝天空与厚重暗部 |
| **3/3 `FILM SIM`** | `09` | `VELVIA 50` | `[VELVIA50]` | `0 / 0 / 0 / 0 / 0`（中间态） | 高饱和反转片：鲜明翠绿、深蓝天空与通透红色分离 |
| **3/3 `FILM SIM`** | `10` | `KODACHROME 64` | `[KODACH64]` | `0 / 0 / 0 / 0 / 0`（中间态） | 经典柯达克罗姆：厚重暖红、内敛绿调与复古钴蓝 |
| **3/3 `FILM SIM`** | `11` | `PORTRA 400` | `[PORTRA]` | `0 / 0 / 0 / 0 / 0`（中间态） | 负片人像肤色平滑过渡与柔和粉彩高光 |

## 3. 实机按键操作指南

1. **进入自定义影像设置界面（`Screen 0x0113`）**：按四向键右键 `►`（或 `INFO` → 自定义影像），切至 **`Film` / `FILM`** 槽位（原「淡雅」槽位，已适配 20 种机身语言）。
   - 当已选模拟胶片（`01..11`）生效时，「检查」正上方会按实机 LCD 行宽像素级动态居中显示当前胶片角标（如 `[KYUSHU]`，`x_center = live_w/2 + 4, y = 352`），在 **OVF、LiveView 与视频模式（`-MV`）** 下均一致可用。
2. **唤出虚拟胶片仓全屏菜单**：在自定义影像界面内单按 **`🗑️`（`ERASE` 删除键）**（该键在原厂 `Screen 0x0113` 下为空操作 NO-OP）。
3. **胶片仓菜单内交互**：
   - `▲` / `▼`（`4WU` / `4WD`）：上下选择胶片（4 个按键钩子全模态吞噬隔离，底层原厂界面绝不联动）。
   - `◄` / `►`（`4WL` / `4WR`）：左右切换分页（`1/3 PENTAX EXT` / `2/3 4-SEASONS` / `3/3 FILM SIM`）。
   - `INFO`：切换挂载范围——**`MUTED`**（仅挂载在 `Film`/淡雅宿主槽位）或 **`GLOBAL`**（全局覆盖所有彩色自定义影像槽位，单色槽位保持原厂不变）。
   - `GREEN`（绿键）：一键在「当前模拟胶片 ↔ `NATIVE` 原厂色彩」之间快速 A/B 对比切换。
   - `OK` / `MENU` / `ERASE`：关闭菜单并触发原厂全屏重绘（`widget_invalidate_all` + 六轴色盘多边形 `0x1023D4F8` + 非 LV 照片预览冲印 `0x10237818` + `ui_screen_request_redraw`），立即刷新滑块、六边形色盘与上一张照片预览（双相位 `swallow_grace` 彻底拦截松手同帧下降沿泄漏）。
   - **半按快门（`SWS`）/ `LV` / 回放 `DISP` / 数码预览 `PRV`**：瞬时关闭菜单并安全放行对应操作，绝不擦除下一界面的画面。
