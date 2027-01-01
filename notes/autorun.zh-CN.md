[English](autorun.md) | 简体中文

# `AUTORUN.541` 规范（K-5 IIs，固件 1.07）

以下全部 25 项关键字、错误码与解析规则均通过在 Nikon FrEmulator（`tools/fremu/K5AutorunHarness.java`）中直接运行固件原生 `AutoTest` / `Autorun` FR80 代码（`0x106094C8`、`0x1060A3E2`、`0x1060A3EC`、`0x1060A48C`、`0x1060A65E`、`0x1060A75A`）验证。原始探测输出见 [fremulator_autorun_probe.txt](fremulator_autorun_probe.txt)。

## 1. 触发条件与格式规则

- **触发**：当 **`SCRIPT_EN_MODE` 开启** 且卡根目录存在 `C:\AUTORUN.541`（`0x1079F264`，按机型代号 `541` 格式化）时，`Boot_special_poweron`（`0x105E81D8`）→ `Boot_try_autorun`（`0x105E4A42`）在开机阶段执行该脚本。
- **输出日志**：`FILEOUT` 通过 `Autorun_append_chkdat`（`0x10609DA4`）向 `C:\CHKDAT.541`（`0x1079F274`）追加文本行（附带 `\r\n`）。
- **长度上限**：
  - 文件大小上限：`0x4E20` = **20,000 字节**（`0x1060943A`）。
  - 单行长度上限：`0xA0` = **160 字节**（`0x1060B166`）。
- **换行符**：**必须使用 CRLF（`0x0D 0x0A`）**（`0x1060B138`），裸 LF 无法正确分行。
- **注释与空白**（`0x1060B186`、`0x1060B20A`）：
  - 行首的 ASCII 空格、`,`、`\t` 以及 Shift-JIS 全角空格（`0x81 0x40`）会被剥离。
  - `//` 表示行注释（预处理 `0x1060A48C` 会将其置为空格）。
  - 标签以 `:`（`0x3A`）结尾，存入 `autorun + 0xA0` 并以 `-1` 终止。
  - 关键字**不区分大小写**（`0x1060A6DE` 会将 `a-z` 转为大写）。
  - 整数字面量（`0x1060B226`，格式表 `0x1079F357`）：`0x...` 按十六进制、`0...` 按八进制，其余按十进制解析。

## 2. 重要修正：不存在外部相机命令表

早期笔记曾推测未匹配的关键字会转发到外层相机命令层。反汇编与 FrEmulator 仿真证明，**K-5 IIs 1.07 的 `AUTORUN.541` 解释器中并不存在外部相机命令表**：

- `0x1060A6D2` 固定遍历 `0x1079F068` 处的 25 个条目（步长 9 字节，`25 * 9 = 0xE1`）。
- 未命中时，`0x1060A71C` 设置 `id = 0x1A` 并返回 `R4 = 1`。
- `0x106094EE` 将非零返回值视为“继续执行下一行”，因此未知命令会被静默跳过（已在 FrEmulator 中实测 `NO_SUCH_CMD`：`OK`、无报错）。

## 3. 内置关键字表（25 项 @ `0x1079F068`，跳转表 @ `0x1079EFD4`）

| # | 关键字 | 入口 | 风险 | 说明 |
| --- | --- | --- | --- | --- |
| 00 (`0x00`) | `END` | `0x1060950A` | read-only | 结束脚本 |
| 01 (`0x01`) | `EXIT` | `0x10609510` | read-only | 立即退出脚本 |
| 02 (`0x02`) | `PAUSE` | `0x10609516` | read-only | 等待按键 |
| 03 (`0x03`) | `WAIT` | `0x1060951C` | read-only | 延时等待 |
| 04 (`0x04`) | `GOTO` | `0x10609524` | control-flow | 跳转至 `LABEL:` |
| 05 (`0x05`) | `IFGOTO` | `0x1060952C` | control-flow | 条件跳转至 `LABEL:` |
| 06 (`0x06`) | `ALLCLR` | `0x10609534` | read-only | 清屏并将行光标归零（`+0x28 = 0`） |
| 07 (`0x07`) | `CLS` | `0x1060953A` | read-only | 清除指定范围，**必须提供 3 个整数参数**；裸写 `CLS` 会触发 `ERR 0x90` |
| 08 (`0x08`) | `PRINT` | `0x10609542` | read-only | 在 LCD 第 0..9 行打印文本（`0x1060A2C6` → `0x10609A98`） |
| 09 (`0x09`) | `LANGUAGE` | `0x1060954A` | read-only | 设置显示语言 |
| 10 (`0x0A`) | `COLOR` | `0x10609552` | read-only | 设置文本颜色属性 |
| 11 (`0x0B`) | `$` | `0x1060955A` | control-flow | 字符串变量/操作 |
| 12 (`0x0C`) | `%` | `0x10609562` | control-flow | 整数变量/赋值 |
| 13 (`0x0D`) | `GOSUB` | `0x1060956A` | control-flow | 调用子程序 `LABEL:` |
| 14 (`0x0E`) | `IFGOSUB` | `0x10609572` | control-flow | 条件调用子程序 |
| 15 (`0x0F`) | `RETURN` | `0x1060957A` | control-flow | 从子程序返回 |
| 16 (`0x10`) | `IF` | `0x10609580` | control-flow | 条件分支 |
| 17 (`0x11`) | `ELSE` | `0x10609588` | control-flow | 否则分支 |
| 18 (`0x12`) | `WHILE` | `0x10609590` | control-flow | 循环结构 |
| 19 (`0x13`) | `INTERVAL` | `0x10609598` | control-flow | 间隔计时控制 |
| 20 (`0x14`) | `CYCLE` | `0x106095A0` | control-flow | 循环次数控制 |
| 21 (`0x15`) | `FILEOUT` | `0x106095A8` | sd-append | 向 `C:\CHKDAT.541` 追加一行（附 `\r\n`） |
| 22 (`0x16`) | `FSEARCH` | `0x106095B0` | read-only | 搜索 SD 卡文件 |
| 23 (`0x17`) | `TIMERON` | `0x106095B8` | read-only | 启动脚本计时器 |
| 24 (`0x18`) | `TIMEROFF` | `0x106095C0` | read-only | 停止脚本计时器 |

## 4. 错误码（`0x10609C18`，跳转表 @ `0x1079F21C`）

| 错误码 | 提示文本 | 处理地址 |
| --- | --- | --- |
| `0x80` | `Command Error` | `0x10609C36` |
| `0x81` | `Command Not Support` | `0x10609C40` |
| `0x82` | `Command is Rejected` | `0x10609C4A` |
| `0x83` | `Illegal Parameter` | `0x10609C54` |
| `0x90` | `Syntax Error` | `0x10609C5E` |
| `0x91` | `Data Over Flow` | `0x10609C68` |
| 其余 | `Unknown Error` | `0x10609C72` |

报错后，`0x10609C9C` 会紧接着显示 `Script is Finished`（`0x1079F208`）。

## 5. 启动前握手与 `0x82 Command is Rejected` 根因

在执行第 1 行脚本前，`AutoTest_start`（`0x10609372`）会调用 `0x1060B090(this->+0x60)`，发送命令 `(group=0x20, cmd=0x08)`、参数 `(param=0x191, value=0)`：

1. `0x1060B090` → `0x1060B7BA(0x20, 0x08)` → `0x1060BC24` → `InternalCmdBroker`（`0x105CD10E` → `0x105CCC68`，与 USB/`PC VENDOR` 命令代理 `0x105CD426` 是两个不同对象）。
2. 若队列/信箱分配失败（`0x101F56A0`），`0x105CCDEE` 直接返回 `0x82`。
3. 否则 `0x105CCF94` → `0x105CD042` 将 `group = 0x20` 分派给在 `0x105DA3AA` 注册的处理器（`0x105E0F14`，虚表 `0x1079AB90`，同时注册槽位 `0x21`）。
4. **外层门禁（`0x105E101C`）**：检查 `0x1049E2F8(mgr, 2) ∈ {2, 3}`，否则返回 `0x84`。
5. **内层门禁（`0x105E1590` → `0x105E3206(this, 0x191, 0)` → `0x105E31E8`）**：检查 `0x1049E2F8(mgr, 0) == 1`；若不等于 1，则直接返回 **`0x82`（`Command is Rejected`）**。若满足，则经 `0x1048E586`（事务辅助 `0x1048D0B8`/`0x1048D0DC`）将相机参数 `0x191`（`0x100 + 0x91`）写为 `0` 并返回 `0x00`。

代理状态码到 `AUTORUN` 错误码的映射表（`0x1060BCFC`，跳转表 `0x1079F498`）：`0x02 → 0x80`、`0x04 → 0x81`、`0x08 → 0x82`、`0x10 → 0x83`、`0x20 → 0x84`。

已在 FrEmulator 中动态复现（`tools/fremu/build.sh --autorun --probe-handshake`，无实机）：

| `mode2`（`0x1049E2F8(mgr, 2)`） | `mode0`（`0x1049E2F8(mgr, 0)`） | 返回码 | 参数写入 |
| --- | --- | --- | --- |
| `0` | `0` | `0x84`（外层门禁拦截） | 无 |
| `2` | `0` 或 `2` | `0x82`（`Command is Rejected`） | 无 |
| `2` 或 `3` | `1` | `0x00`（`OK`） | `(0x191, 0)` |

退出清理时，`0x1060B0CE` 发送 `(0x00, 0x09)`、参数 `(1, 0)`。

### 具体状态对象与 `boot_class` 真值表（`0x105E7D76`）

`AutorunSlot20_init`（`0x105E0F9E`）实际存入 `this+0x10` 的是 **`*(settings_c + 0x08)`**（而非 `0xC005C2F4` 对象本身）。开机同步函数 **`0x105E7D76(boot_info)`**（调用点 `0x105E64F6`、`0x105E6564`、`0x105E67A4`）经 `body_state_set`（`0x1049E19E`）分别通过跳转表 `0x1079B4FC`（`field 0`）与 `0x1079B50C`（`field 2`）写入状态，并把持久标志同步到字段 `3..5`（`DEBUG_MODE` `0x105EC2A2`、`0x105EC2B4`、`WRITE_CF_VNDR` `0x105EC2C6`）：

| `boot_class` | `field 0`（内层需为 `1`） | `field 2`（外层需为 `2` 或 `3`） | 握手结果 |
| --- | --- | --- | --- |
| `0` | `3` | `1` 或 `2`（`subflag ? 1 : 2`） | `0x84` / `0x82` |
| `1` | `2` | `4` | `0x84` |
| **`2`** | **`1`** | **`3`** | **`0x00 OK`** |
| `3` | `1` | `0` | `0x84` |
| `≥ 4` | `0` | `5`（`4` 时）/ `0` | `0x84` |

可见只有 **`boot_class == 2`** 能同时通过双层门禁（`field 0 == 1` 且 `field 2 == 3`）。

- **实机台架验证（K-5 IIs 1.07，开启 `DEBUG_MODE + SW_DEBUG_MENU + SCRIPT_EN_MODE`，部署只读 `AUTORUN.541`）**：
  - 关紧卡仓门常规开机，以及按住 `▶ (PLAY)`、`OK` 或 `INFO` 键开机，全部实机复现 **`0x82 Command is Rejected` / `Script is Finished`**（`boot_class == 0`，未生成 `CHKDAT.541`）；
  - 打开卡仓门开机触发仓门保护待机/关机，不执行 `AUTORUN.541`；
  - 证实 **`boot_class == 2` 不由常规机身按键或卡仓门开关触发**，需外部 USB/工厂夹具引导或在固件 `0x105E1590` 内联绕过门禁。

## 6. 工具用法

```bash
python3 tools/make_autorun.py presets
python3 tools/make_autorun.py commands --risk read-only
python3 tools/make_autorun.py check sdcard/autorun-hello/AUTORUN.541 --emulate
tools/fremu/build.sh --autorun --probe-all
tools/fremu/build.sh --autorun --probe-handshake
```
