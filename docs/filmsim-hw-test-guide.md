# K-5 IIs (1.07) FilmSim Real-Hardware SD Card Test Guide

[简体中文](filmsim-hw-test-guide.zh-CN.md)

This guide covers the safe, staged flashing and testing workflow for the K-5 IIs (1.07) Virtual Film Magazine built by `tools/build_filmsim_fw.py`. Stock firmware files under `fw/` are never modified.

## Safety Rules

1. **Full battery required** — charge to 100% before every flash. Never power off or eject the SD card while the progress bar is visible.
2. **Keep Stage S0 backups safe** — ensure `KB541CPU.BIN`, `KB541DSP.BIN`, `KB541.ADJ`, `KB541CPU.ADJ`, and `KB541CAM.LOG` are archived in your local `backups/` directory (git-ignored).
3. **Never touch BootROM or coprocessor regions** — `tools/build_filmsim_fw.py` enforces 0 byte diffs in `0x000000..0x0FFFFF` and `0xA00000..0xAC0000`, and passes `pentax_fw.py checksum` before writing.
4. **Always clean `FWDC218B.BIN`** from the SD card after flashing completes.
5. **Instant recovery escape** — if anything behaves unexpectedly in Stage S2, power off, hold **`MENU`**, and power on to enter the official updater and re-flash stock 1.07 (`s0-stock`). Because Stage S2 uses lazy cold-boot activation and a `MENU + Power-ON` kill-switch, hooks stay completely bypassed.

## Three-Stage Workflow

### Stage S0 — Zero-Flash Pre-Check & Stock 1.07 Rollback

1. Archive your camera's ROM/ADJ/LOG backups via `tools/hw_test.py` (`6a..6d`).
2. (Recommended once) Stage unmodified stock 1.07 to confirm `MENU + Power-ON` shows `Ver:1.07 -> Ver:1.07`:
   ```bash
   python3 tools/build_filmsim_fw.py write-sd --stage s0-stock --sd-root "/Volumes/K-5 II s"
   ```

### Stage S1 — Zero-Code 18-Byte Data-Only Test (Lowest Flash Risk)

Replaces **only** the 18-byte `Muted` Q13 style matrix at `0x107AE932` (plus the 4-byte zero word-sum compensation word at `0x9FFFEC`) — **zero executable instructions modified**.

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s1-data-only --preset KYUSHU --sd-root "/Volumes/K-5 II s"
```

Available `--preset` names (`python3 tools/build_filmsim_fw.py presets`): `HARUBENI`, `KATEN`, `KYUSHU`, `FUYUNO`, `SATOBI`, `FLAT`, `GOLD`, `CLASSIC CHROME`, `VELVIA 50`, `KODACHROME 64`, `PORTRA 400`.

Test on camera:
1. Hold **`MENU`** and power on, confirm `COMPLETE`, power off, remove `FWDC218B.BIN`.
2. Power on normally, select Custom Image → **Muted**, and shoot JPEG / DNG or inspect Live View against Natural/Bright.

### Stage S2 — Full 12-Slot Interactive Virtual Film Magazine

After Stage S1 succeeds, stage the full hardened build (runs FrEmulator native call-chain gate + whitelist diff + checksum + SD read-back automatically):

```bash
python3 tools/build_filmsim_fw.py write-sd --stage s2-full --sd-root "/Volumes/K-5 II s"
```

Controls on camera:
- **Standby / Playback**: single `ERASE` deletes photos normally; single `4WD` opens Flash menu normally.
- **Open Virtual Film Magazine**: hold **`GREEN` + press `ERASE`**.
- **Navigate inside menu**:
  - `▲` / `▼` (`4WU` / `4WD`): select film roll (`▼` is swallowed — Flash menu will not open).
  - `◄` / `►` (`4WL` / `4WR`): switch pages (`1/3 4-SEASONS`, `2/3 PENTAX EXT`, `3/3 FILM SIM`).
  - `INFO`: toggle mount mode (`MUTED` carrier slot vs `GLOBAL` override).
  - `GREEN`: instant A/B compare toggle (`active roll ↔ NATIVE`).
  - `OK` / `MENU` / `ERASE`: close menu and clear overlay cleanly to transparent `0x00`.
  - **Half-press shutter (`SWS`)**: immediately closes menu, clears overlay, and proceeds straight to AF/metering/capture.
- **Emergency rollback**: power off → hold **`MENU`** + power on with stock `FWDC218B.BIN` (`s0-stock`).
