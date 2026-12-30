// Virtual Film Magazine (12-slot Custom Image / Four-Seasons / Film Sim) for PENTAX K-5 IIs 1.07.
// Screen 0x0113 (Custom Image / Photo 2) scoped build — 9 hooks, zero INFO home screen impact:
//   - Screen 0x0113 vtable +0x70 (0x1070FE6C, stock 0x1023382A) -> filmsim_ci_enter_hook (onShow)
//   - Screen 0x0113 vtable +0x78 (0x1070FE74, stock 0x10233DEA) -> filmsim_ci_exit_hook  (onHide)
//   - Full 4-hook key isolation (key_is_pressed 0x104B73A2, key_is_rising 0x104B744E,
//     key_is_falling 0x104B747C, key_is_repeat 0x104B74AA); polling runs ONLY in UI-thread
//     key_is_rising (0x104B744E), while key_is_pressed is strictly read-only.
//   - Single-button ERASE(0x26) summon inside Photo 2 (NO-OP in stock Screen 0x0113);
//     GREEN(0x16) remains stock slider reset outside the FilmSim menu.
//   - Cold-boot dirty-SRAM safe sentinels ("FLM1" / "POLL" / "FBV1" / "CISC") + MENU kill-switch.
//   - Native full-screen redraw on menu close via widget_invalidate_all (0x104FB81E) +
//     ui_screen_request_redraw (0x10230018); 2-phase swallow_grace eliminates falling-edge leaks.
//   - Edge-to-edge full-screen modal UI using live OSD geometry (0x400400C4 / 0x400400C6 / 0x400400CC).
//   - Compact standby badge "[%s]" (<=10 chars) strictly inside Photo 2, dynamically centered
//     at (x_center = live_w/2 + 4, y = 352) above Check; active in OVF, LiveView, and Movie (-MV).
//   - Full R0..R3 ABI save/restore in filmsim_ccm_hook (0x104F04F8), active across shooting/LV.
//   - 4-byte OSD DMA commit pointer hook at 0x104AF652 (replaces 0x1069D482 inside 0x104AF622).
//   - 4-byte NVRAM save guard pointer hook at 0x1048B4F6 (replaces 0x10482F62 inside 0x1048B47E)
//     so powering off in any film 01..11 never pollutes Muted slot 5 in NOR flash (0x10004000).
//
// Memory layout:
//   Code & read-only preset tables : ROM cave 0x107CD800 (inside 0x107CD800..0x107CE7FF, 4,096 B)
//   Mutable state, desc & line_buf : on-chip SRAM 0x6A017000..0x6A0170FF (reserved below pool 8 by mods/common.py)
//
// SRAM state layout @ 0x6A017000 (STATE_BASE):
//   +0x00 magic        = 0x464C4D31 ("FLM1")
//   +0x04 menu_open    (0 = standby, 1 = modal menu active)
//   +0x08 active_id    (0 = NATIVE, 1..11 = film preset index)
//   +0x0C saved_id     (remembered roll for GREEN A/B compare; default 6 = KYUSHU)
//   +0x10 page         (0..2)
//   +0x14 cursor       (0..3 within current page)
//   +0x18 mount_mode   (0 = MUTED carrier slot idx=5, 1 = GLOBAL override)
//   +0x1C prev_keys    (10-bit debounced raw button bitmask)
//   +0x20 last_hw_disp (cached R4 passed to lcd_dma_set_osd_addr)
//   +0x24 last_fb_ptr  (cached R5 passed to lcd_dma_set_osd_addr)
//   +0x28 in_poll      (re-entrancy sentinel: 0x504F4C4C "POLL" when active)
//   +0x2C needs_clear  (kept 0 on exit/redraw; fallback clear flag)
//   +0x30 live_pitch   (cached OSD line pitch in bytes >= live_w)
//   +0x34 fb_valid     (0x46425631 "FBV1" once osd_dma_commit has captured handles)
//   +0x38 swallow_mask (closing key bits 0xC1 = OK|MENU|ERASE held until release)
//   +0x3C live_wh      (packed (live_w << 16) | live_h)
//   +0x40 virtual_ccm_desc (0x2C bytes copied from Muted descriptor 0xC006CBD4)
//   +0x70 in_ci_screen (0x43495343 "CISC" while inside Screen 0x0113)
//   +0x74 ci_this      (Screen 0x0113 CustomImageScreen instance pointer)
//   +0x78 swallow_grace (previous-tick swallow_mask so same-tick key_is_falling is swallowed)
//   +0x7C applied_sig  ((bank << 8) | active_id last written to UserSettings slot 5)
//   +0x80 line_buf     (64 bytes scratch buffer for firmware sprintf, <=26 B used)
//   +0xC0 native_sliders (54 bytes: 6 banks * 9 saved clean NATIVE slot-5 slider bytes)
//   +0xF6 native_saved_mask (u8 bitmask of banks 0..5 currently overridden by film 01..11)

.org 0x107CD800

// ---------------- Trampoline Helper: call original key_is_pressed ----------------
// Replays the 8 bytes overwritten at 0x104B73A2 (1781 8FC0 8B48 8B59) and jumps to 0x104B73AA.
orig_key_is_pressed:
    ST RP, @-R15
    STM1 (R8,R9)
    MOV R4, R8
    MOV R5, R9
    LDI:32 #0x104B73AA, R12
    JMP @R12

// ---------------- Screen 0x0113 Vtable Hooks (0x1070FE6C / 0x1070FE74) ----------------
// Real CustomImageScreen primary vtable is 0x1070FDF8:
//   +0x070 (0x1070FE6C) -> ci_screen_on_show (0x1023382A): called EVERY entry (1st & re-entry)
//   +0x078 (0x1070FE74) -> ci_screen_on_hide (0x10233DEA): called EVERY exit (OK/MENU/SWS/LV/etc.)
filmsim_ci_enter_hook:
    ST RP, @-R15
    ST R8, @-R15
    ST R5, @-R15
    MOV R4, R8
    LDI:32 #0x6A017000, R1
    LD @R1, R0
    LDI:32 #0x464C4D31, R12
    CMP R12, R0
    BNE cie_call_show
    MOV R8, R4
    LDI:32 #filmsim_apply_profile_sliders, R12
    CALL @R12
cie_call_show:
    LD @R15+, R5
    MOV R8, R4
    LDI:32 #ci_screen_on_show, R12
    CALL @R12                   // 0x1023382A(ci_this, ctx) -> sets +0x49=1, +0xD8=slot, queues #0x02
    LDI:32 #0x6A017000, R1
    LDI:8 #0x74, R13
    ST R8, @(R13,R1)            // ci_this = R8
    LDI:32 #0x43495343, R0      // "CISC"
    LDI:8 #0x70, R13
    ST R0, @(R13,R1)            // in_ci_screen = "CISC"
    LD @R1, R0
    LDI:32 #0x464C4D31, R12
    CMP R12, R0
    BNE cie_done
    LDI:8 #0x00, R0
    LDI:8 #0x1C, R13
    ST R0, @(R13,R1)            // clear stale prev_keys on every entry
    LDI:8 #0x08, R13
    LD @(R13,R1), R0            // active_id
    CMP #0x0, R0
    BEQ cie_done
    // Event #0x02 inside UiHostClient::show preempts before +0x49/"CISC" are set,
    // so stamp the slot-gated badge immediately onto the fresh Photo 2 framebuffer.
    CALL filmsim_refresh_live_osd
cie_done:
    LD @R15+, R8
    LD @R15+, RP
    RET

// onHide: clear "CISC" & modal state BEFORE stock hide; NEVER set needs_clear=1.
// Preserves R4..R11 & RP for tail-jump to dedicated ci_screen_on_hide (0x10233DEA).
filmsim_ci_exit_hook:
    LDI:32 #0x6A017000, R1
    LDI:8 #0x00, R0
    LDI:8 #0x70, R13
    ST R0, @(R13,R1)            // in_ci_screen = 0
    LDI:8 #0x74, R13
    ST R0, @(R13,R1)            // ci_this = 0
    LD @R1, R12
    LDI:32 #0x464C4D31, R13
    CMP R13, R12
    BNE cix_tail
    LDI:8 #0x04, R13
    ST R0, @(R13,R1)            // menu_open = 0
    LDI:8 #0x1C, R13
    ST R0, @(R13,R1)            // prev_keys = 0
    LDI:8 #0x2C, R13
    ST R0, @(R13,R1)            // needs_clear = 0 (NEVER wipe next screen!)
    LDI:8 #0x38, R13
    ST R0, @(R13,R1)            // swallow_mask = 0
    LDI:8 #0x78, R13
    ST R0, @(R13,R1)            // swallow_grace = 0
cix_tail:
    LDI:32 #ci_screen_on_hide, R12
    JMP @R12

// ---------------- Shared Helper: filmsim_is_ci_ready() ----------------
// Returns R4 = 1 iff inside live, currently-shown Screen 0x0113 (OVF, LiveView, or Movie -MV).
// Belt-and-suspenders: also verifies live vptr (*ci_this == 0x1070FDF8) and
// UiHostClient::m_isShown (*(u8*)(ci_this + 0x49) != 0).
// Clobbers only R0, R1, R4, R12, R13 (preserves R2, R3, R5..R11).
filmsim_is_ci_ready:
    LDI:32 #0x6A017000, R1
    LDI:8 #0x70, R13
    LD @(R13,R1), R0
    LDI:32 #0x43495343, R12     // "CISC"
    CMP R12, R0
    BNE icr_no
    LDI:8 #0x74, R13
    LD @(R13,R1), R1            // R1 = ci_this
    CMP #0x0, R1
    BEQ icr_no
    LD @R1, R0                  // *(u32*)ci_this == 0x1070FDF8
    LDI:32 #0x1070FDF8, R12
    CMP R12, R0
    BNE icr_no
    LDI:8 #0x49, R13
    LDUB @(R13,R1), R0          // UiHostClient::m_isShown (*(u8*)(ci_this + 0x49) != 0)
    CMP #0x0, R0
    BEQ icr_no
    LDI:8 #0x01, R4
    RET
icr_no:
    LDI:8 #0x00, R4
    RET

// ---------------- Shared Helper: filmsim_should_swallow(R4 = key_code) ----------------
// Returns R4 = 1 if key_code must be swallowed across all 4 key hooks, else 0.
// Preserves R8..R11. Strictly scoped to ready Screen 0x0113; self-heals on exit/preview.
filmsim_should_swallow:
    ST RP, @-R15
    MOV R4, R2                  // R2 = key_code (preserved by filmsim_is_ci_ready)
    CALL filmsim_is_ci_ready
    LDI:32 #0x6A017000, R1
    CMP #0x0, R4
    BNE ss_ci_ready

    // Outside ready Screen 0x0113: self-heal modal flags & pass through 100% of keys.
    LD @R1, R0
    LDI:32 #0x464C4D31, R12
    CMP R12, R0
    BNE ss_no
    LDI:8 #0x00, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R1)            // menu_open = 0
    LDI:8 #0x2C, R13
    ST R0, @(R13,R1)            // needs_clear = 0
    LDI:8 #0x38, R13
    ST R0, @(R13,R1)            // swallow_mask = 0
    LDI:8 #0x78, R13
    ST R0, @(R13,R1)            // swallow_grace = 0
    BRA ss_no

ss_ci_ready:
    MOV R2, R4                  // restore key_code
    LD @R1, R0
    LDI:32 #0x464C4D31, R12
    CMP R12, R0
    BNE ss_chk_erase_only

    // menu_open == 1 -> swallow modal key set (leave SWS/SWR/DISP/PRV/MODE/LIVE unswallowed)
    LDI:8 #0x04, R13
    LD @(R13,R1), R0
    CMP #0x0, R0
    BEQ ss_closed

    CMP #0x06, R4               // 4WOK
    BEQ ss_yes
    CMP #0x07, R4               // MENU
    BEQ ss_yes
    CMP #0x09, R4               // INFO
    BEQ ss_yes
    LDI:8 #0x11, R12            // 4WU
    CMP R12, R4
    BEQ ss_yes
    LDI:8 #0x12, R12            // 4WD (Down)
    CMP R12, R4
    BEQ ss_yes
    LDI:8 #0x13, R12            // 4WR
    CMP R12, R4
    BEQ ss_yes
    LDI:8 #0x14, R12            // 4WL
    CMP R12, R4
    BEQ ss_yes
    LDI:8 #0x16, R12            // GREEN (A/B compare inside modal menu)
    CMP R12, R4
    BEQ ss_yes
    LDI:8 #0x26, R12            // ERASE
    CMP R12, R4
    BEQ ss_yes
    LDI:8 #0x2A, R12            // FDL
    CMP R12, R4
    BEQ ss_yes
    LDI:8 #0x2B, R12            // RDL
    CMP R12, R4
    BEQ ss_yes
    BRA ss_no

ss_closed:
    // Single-button ERASE (0x26) is swallowed in Photo 2; GREEN (0x16) stays stock!
    // Closing OK/MENU use (swallow_mask | swallow_grace) to catch same-tick key_is_falling.
    LDI:8 #0x26, R12            // ERASE
    CMP R12, R4
    BEQ ss_yes

    LDI:8 #0x38, R13
    LD @(R13,R1), R0            // swallow_mask
    LDI:8 #0x78, R13
    LD @(R13,R1), R12           // swallow_grace
    OR R12, R0                  // eff_mask = swallow_mask | swallow_grace

    CMP #0x06, R4               // OK (bit 6 = 0x40)
    BNE ss_chk_menu
    LDI:8 #0x40, R12
    AND R0, R12
    CMP #0x0, R12
    BNE ss_yes
    BRA ss_no

ss_chk_menu:
    CMP #0x07, R4               // MENU (bit 7 = 0x80)
    BNE ss_no
    LDI:8 #0x80, R12
    AND R0, R12
    CMP #0x0, R12
    BNE ss_yes
    BRA ss_no

ss_chk_erase_only:
    LDI:8 #0x26, R12            // ERASE (NO-OP in stock Screen 0x0113)
    CMP R12, R4
    BEQ ss_yes

ss_no:
    LDI:8 #0x00, R4
    LD @R15+, RP
    RET
ss_yes:
    LDI:8 #0x01, R4
    LD @R15+, RP
    RET

// ---------------- Shared Helper: filmsim_poll_check(R4 = key_obj) ----------------
// Runs ONLY on UI thread via key_is_rising (0x104B744E) and ONLY inside ready Screen 0x0113.
// Lazy single-button ERASE (0x26) activation (with MENU kill-switch) or active polling.
// Re-entrancy guarded via exact 32-bit sentinel "POLL" (0x504F4C4C).
filmsim_poll_check:
    ST RP, @-R15
    STM1 (R8,R9)
    MOV R4, R8                  // R8 = key_obj
    LDI:32 #0x6A017000, R9      // R9 = STATE_BASE

    LDI:8 #0x28, R13
    LD @(R13,R9), R0
    LDI:32 #0x504F4C4C, R1      // "POLL"
    CMP R1, R0
    BEQ pc_done

    ST R1, @(R13,R9)            // in_poll = "POLL"

    CALL filmsim_is_ci_ready
    CMP #0x0, R4
    BEQ pc_clear_done

    LD @R9, R0
    LDI:32 #0x464C4D31, R1      // "FLM1"
    CMP R1, R0
    BEQ pc_active

    // Cold-boot lazy activation: MENU kill-switch first
    MOV R8, R4
    LDI:8 #0x07, R5
    CALL orig_key_is_pressed
    CMP #0x0, R4
    BNE pc_clear_done

    // Single-button activation inside Photo 2: ERASE(0x26) held
    MOV R8, R4
    LDI:8 #0x26, R5
    CALL orig_key_is_pressed
    CMP #0x0, R4
    BEQ pc_clear_done

    // Initialize SRAM state (preserve +0x20/+0x24/+0x34/+0x70/+0x74 handles!)
    LDI:32 #0x464C4D31, R0
    ST R0, @R9                  // magic = "FLM1"
    LDI:8 #0x01, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R9)            // menu_open = 1
    LDI:8 #0x00, R0
    LDI:8 #0x08, R13
    ST R0, @(R13,R9)            // active_id = 0
    LDI:8 #0x06, R0
    LDI:8 #0x0C, R13
    ST R0, @(R13,R9)            // saved_id = 6 (KYUSHU)
    LDI:8 #0x00, R0
    LDI:8 #0x10, R13
    ST R0, @(R13,R9)            // page = 0
    LDI:8 #0x14, R13
    ST R0, @(R13,R9)            // cursor = 0
    LDI:8 #0x18, R13
    ST R0, @(R13,R9)            // mount_mode = 0 (MUTED)
    LDI:8 #0x01, R0             // prev_keys = ERASE(bit0)
    LDI:8 #0x1C, R13
    ST R0, @(R13,R9)
    LDI:8 #0x00, R0
    LDI:8 #0x2C, R13
    ST R0, @(R13,R9)            // needs_clear = 0
    LDI:8 #0x38, R13
    ST R0, @(R13,R9)            // swallow_mask = 0
    LDI:8 #0x78, R13
    ST R0, @(R13,R9)            // swallow_grace = 0
    LDI:32 #0xFFFFFFFF, R0
    LDI:8 #0x7C, R13
    ST R0, @(R13,R9)            // applied_sig = 0xFFFFFFFF (force initial sync)
    LDI:8 #0x00, R0
    LDI:8 #0xF6, R13
    STB R0, @(R13,R9)           // native_saved_mask = 0

    CALL filmsim_refresh_live_osd
    BRA pc_clear_done

pc_active:
    MOV R8, R4
    CALL filmsim_poll_input

pc_clear_done:
    LDI:8 #0x00, R0
    LDI:8 #0x28, R13
    ST R0, @(R13,R9)            // in_poll = 0
pc_done:
    LDM1 (R8,R9)
    LD @R15+, RP
    RET

// ---------------- HOOK 1A: key_is_pressed (0x104B73A2) ----------------
// Pure read-only (never polls input or draws OSD from background RTOS tasks!).
filmsim_key_hook:
    ST RP, @-R15
    STM1 (R8,R9,R10)
    MOV R4, R8                  // R8 = key_obj
    MOV R5, R9                  // R9 = key_code
    LDI:32 #0x6A017000, R10     // R10 = STATE_BASE

    // Avoid re-entrancy when orig_key_is_pressed is called internally
    LDI:8 #0x28, R13
    LD @(R13,R10), R0
    LDI:32 #0x504F4C4C, R1
    CMP R1, R0
    BEQ kh_passthrough

    // Raw pressed state
    MOV R8, R4
    MOV R9, R5
    CALL orig_key_is_pressed
    MOV R4, R0

    // Instant external escape on SWS(0x00)/SWR(0x01)/DISP(0x0A)/PRV(0x18)/LIVE(0x22)
    LD @R10, R1
    LDI:32 #0x464C4D31, R12
    CMP R12, R1
    BNE kh_ret_r0
    LDI:8 #0x04, R13
    LD @(R13,R10), R1
    CMP #0x0, R1
    BEQ kh_chk_sw
    CMP #0x0, R0
    BEQ kh_chk_sw
    CMP #0x00, R9               // SWS
    BEQ kh_escape
    CMP #0x01, R9               // SWR
    BEQ kh_escape
    CMP #0x0A, R9               // DISP (Playback)
    BEQ kh_escape
    LDI:8 #0x18, R12            // PRV
    CMP R12, R9
    BEQ kh_escape
    LDI:8 #0x22, R12            // LIVE
    CMP R12, R9
    BEQ kh_escape
    BRA kh_chk_sw

kh_escape:
    LDI:8 #0x00, R2
    LDI:8 #0x04, R13
    ST R2, @(R13,R10)           // menu_open = 0
    LDI:8 #0x2C, R13
    ST R2, @(R13,R10)           // needs_clear = 0
    LDI:8 #0x38, R13
    ST R2, @(R13,R10)           // swallow_mask = 0
    LDI:8 #0x78, R13
    ST R2, @(R13,R10)           // swallow_grace = 0
    LDI:8 #0x01, R4
    BRA kh_done

kh_chk_sw:
    ST R0, @-R15
    MOV R9, R4
    CALL filmsim_should_swallow
    LD @R15+, R0
    CMP #0x0, R4
    BEQ kh_ret_r0
    LDI:8 #0x00, R4
    BRA kh_done

kh_ret_r0:
    MOV R0, R4
    BRA kh_done

kh_passthrough:
    MOV R8, R4
    MOV R9, R5
    CALL orig_key_is_pressed

kh_done:
    LDM1 (R8,R9,R10)
    LD @R15+, RP
    RET

// ---------------- HOOK 1B: key_is_rising (0x104B744E) ----------------
// Replays 8B prologue (1781 1708 C36C AAC5) into 0x104B7456 with exact CCR flags & stack.
filmsim_rising_hook:
    ST RP, @-R15
    ST R8, @-R15
    ST R4, @-R15
    ST R5, @-R15
    CALL filmsim_poll_check
    LD @R15, R4                 // peek key_code
    CALL filmsim_should_swallow
    CMP #0x0, R4
    BEQ rh_pass
    LD @R15+, R5
    LD @R15+, R4
    LD @R15+, R8
    LD @R15+, RP
    LDI:8 #0x00, R4
    RET
rh_pass:
    LD @R15+, R5
    LD @R15+, R4
    LDI:32 #0x104B7456, R13
    LDI:8 #0x36, R12
    CMP R12, R5
    JMP @R13

// ---------------- HOOK 1C: key_is_falling (0x104B747C) ----------------
filmsim_falling_hook:
    ST RP, @-R15
    ST R8, @-R15
    ST R4, @-R15
    ST R5, @-R15
    MOV R5, R4
    CALL filmsim_should_swallow
    CMP #0x0, R4
    BEQ fh_pass
    LD @R15+, R5
    LD @R15+, R4
    LD @R15+, R8
    LD @R15+, RP
    LDI:8 #0x00, R4
    RET
fh_pass:
    LD @R15+, R5
    LD @R15+, R4
    LDI:32 #0x104B7484, R13
    LDI:8 #0x36, R12
    CMP R12, R5
    JMP @R13

// ---------------- HOOK 1D: key_is_repeat (0x104B74AA) ----------------
filmsim_repeat_hook:
    ST RP, @-R15
    ST R8, @-R15
    ST R4, @-R15
    ST R5, @-R15
    MOV R5, R4
    CALL filmsim_should_swallow
    CMP #0x0, R4
    BEQ rph_pass
    LD @R15+, R5
    LD @R15+, R4
    LD @R15+, R8
    LD @R15+, RP
    LDI:8 #0x00, R4
    RET
rph_pass:
    LD @R15+, R5
    LD @R15+, R4
    LDI:32 #0x104B74B2, R13
    LDI:8 #0x36, R12
    CMP R12, R5
    JMP @R13

// ---------------- HOOK 2: custom_image_get_ccm_desc (0x104F04F8) ----------------
// Full R0..R3 ABI save/restore; returns virtual SRAM descriptor (0x6A017040) when active.
filmsim_ccm_hook:
    ST R0, @-R15
    ST R1, @-R15
    ST R2, @-R15
    ST R3, @-R15

    LDI:32 #0x6A017000, R0
    LD @R0, R12
    LDI:32 #0x464C4D31, R1
    CMP R1, R12
    BNE ccm_orig

    LDI:8 #0x08, R13
    LD @(R13,R0), R1
    CMP #0x0, R1
    BEQ ccm_orig

    LDI:8 #0x18, R13
    LD @(R13,R0), R12
    CMP #0x1, R12
    BEQ ccm_apply
    CMP #0x5, R5
    BNE ccm_orig

ccm_apply:
    CMP #0x0C, R1
    BNC ccm_orig

    LDI:32 #0xC006CBD4, R2
    LDI:32 #0x6A017040, R4
    LDI:8 #0x28, R13
ccm_copy_lp:
    LD @(R13,R2), R12
    ST R12, @(R13,R4)
    CMP #0x0, R13
    BEQ ccm_patch_ptrs
    ADDN2 #-4, R13
    BRA ccm_copy_lp

ccm_patch_ptrs:
    LDI:32 #0x107AE890, R12
    ST R12, @R4
    MOV R1, R2
    LSL #5, R1
    LSL #4, R2
    ADDN R2, R1
    LDI:32 #film_table, R12
    ADDN R1, R12
    LDI:8 #0x14, R13
    ADDN R13, R12
    LDI:8 #0x04, R13
    ST R12, @(R13,R4)

    LD @R15+, R3
    LD @R15+, R2
    LD @R15+, R1
    LD @R15+, R0
    RET

ccm_orig:
    LD @R15+, R3
    LD @R15+, R2
    LD @R15+, R1
    LD @R15+, R0
    CMP #0x9, R5
    BNC ccm_orig_nat
    LDI:32 #0x10789160, R13
    LDI:32 #0x104F0502, R12
    JMP @R12
ccm_orig_nat:
    LDI:32 #0x104F0548, R12
    JMP @R12

// ---------------- HOOK 3: filmsim_osd_commit_hook (4-byte ptr @ 0x104AF652) ----------------
filmsim_osd_commit_hook:
    ST RP, @-R15
    STM1 (R8,R9,R10)
    MOV R4, R8                  // R8 = hw_disp
    MOV R5, R9                  // R9 = fb_ptr
    LDI:32 #0x6A017000, R10

    LDI:8 #0x20, R13
    ST R8, @(R13,R10)           // last_hw_disp
    LDI:8 #0x24, R13
    ST R9, @(R13,R10)           // last_fb_ptr
    LDI:32 #0x46425631, R0      // "FBV1"
    LDI:8 #0x34, R13
    ST R0, @(R13,R10)

    LD @R10, R0
    LDI:32 #0x464C4D31, R1
    CMP R1, R0
    BNE oc_commit

    CMP #0x0, R9
    BEQ oc_commit

    // Strictly scoped to active Screen 0x0113 (zero writes on INFO / LV home / Playback)
    CALL filmsim_is_ci_ready
    CMP #0x0, R4
    BEQ oc_commit

    LDI:8 #0x04, R13
    LD @(R13,R10), R0
    CMP #0x0, R0
    BEQ oc_chk_clear
    MOV R9, R4
    CALL filmsim_render_osd
    BRA oc_commit

oc_chk_clear:
    LDI:8 #0x2C, R13
    LD @(R13,R10), R0
    CMP #0x0, R0
    BEQ oc_chk_badge
    LDI:8 #0x00, R0
    ST R0, @(R13,R10)
    MOV R9, R4
    CALL filmsim_clear_osd_box

oc_chk_badge:
    LDI:8 #0x08, R13
    LD @(R13,R10), R0
    CMP #0x0, R0
    BEQ oc_commit

    // Slot gating: MUTED -> only slot 5 (FILM); GLOBAL -> all except slot 8 (Monochrome)
    LDI:8 #0x74, R13
    LD @(R13,R10), R1           // ci_this (non-null since is_ci_ready passed)
    LDI:8 #0xD8, R13
    LDUH @(R13,R1), R1          // active Custom Image slot (0..8)
    LDI:8 #0x18, R13
    LD @(R13,R10), R0           // mount_mode (0=MUTED, 1=GLOBAL)
    CMP #0x0, R0
    BNE oc_chk_global
    CMP #0x5, R1
    BNE oc_commit
    BRA oc_draw_badge
oc_chk_global:
    CMP #0x8, R1
    BEQ oc_commit
oc_draw_badge:
    MOV R9, R4
    CALL filmsim_render_osd

oc_commit:
    MOV R8, R4
    MOV R9, R5
    LDM1 (R8,R9,R10)
    LD @R15+, RP
    LDI:32 #lcd_dma_set_osd_addr, R12
    JMP @R12

// Helper: refresh live OSD immediately if "FBV1" is valid and last_fb_ptr != 0
filmsim_refresh_live_osd:
    ST RP, @-R15
    LDI:32 #0x6A017000, R1
    LDI:8 #0x34, R13
    LD @(R13,R1), R0
    LDI:32 #0x46425631, R2
    CMP R2, R0
    BNE rlo_done
    LDI:8 #0x24, R13
    LD @(R13,R1), R5
    CMP #0x0, R5
    BEQ rlo_done
    LDI:8 #0x20, R13
    LD @(R13,R1), R4
    CALL filmsim_osd_commit_hook
rlo_done:
    LD @R15+, RP
    RET

// Helper: query live OSD geometry (width, height, pitch) & cache at STATE_BASE + 0x30 / 0x3C
get_live_osd_geom:
    ST RP, @-R15
    STM1 (R8,R9,R10)
    LDI:32 #0x6A017000, R10

    // width from 0x400400C4 (fallback 640)
    LDI:32 #lcd_dma_get_osd_stride, R12
    CALL @R12
    LDI:20 #0x00280, R12
    CMP R12, R4
    BGE gog_w_ok
    MOV R12, R4
gog_w_ok:
    MOV R4, R8                  // R8 = live_w

    // height from 0x400400C6 (fallback 480)
    LDI:32 #lcd_dma_get_osd_height, R12
    CALL @R12
    LDI:20 #0x001E0, R12
    CMP R12, R4
    BGE gog_h_ok
    MOV R12, R4
gog_h_ok:
    MOV R4, R9                  // R9 = live_h

    // pitch from 0x400400CC (fallback live_w)
    LDI:32 #lcd_dma_get_osd_pitch, R12
    CALL @R12
    CMP R8, R4
    BGE gog_p_ok
    MOV R8, R4
gog_p_ok:
    LDI:8 #0x30, R13
    ST R4, @(R13,R10)           // live_pitch

    // pack (live_w << 16) | live_h -> +0x3C
    MOV R8, R0
    LSL #15, R0
    LSL #1, R0
    OR R9, R0
    LDI:8 #0x3C, R13
    ST R0, @(R13,R10)

    LDM1 (R8,R9,R10)
    LD @R15+, RP
    RET

// Helper: filmsim_fill_rect_rows(R4=fb_ptr, R5=y_start, R6=num_rows, R7=fill_word32)
// Uses cached live_pitch (+0x30) and live_w (+0x3C >> 16).
filmsim_fill_rect_rows:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    LDI:32 #0x6A017000, R1
    LDI:8 #0x30, R13
    LD @(R13,R1), R9            // R9 = live_pitch
    LDI:8 #0x3C, R13
    LD @(R13,R1), R10
    LSR #15, R10
    LSR #1, R10                 // R10 = live_w
    LSR #2, R10                 // R10 = words per row (live_w / 4)

    MOV R4, R8                  // R8 = row ptr
    CMP #0x0, R5
    BEQ frr_row_chk
frr_skip:
    ADDN R9, R8
    ADDN2 #-1, R5
    CMP #0x0, R5
    BNE frr_skip

frr_row_chk:
    CMP #0x0, R6
    BEQ frr_done
frr_row:
    MOV R10, R12                // words remaining
    MOV R8, R11                 // cur word ptr
frr_col:
    ST R7, @R11
    ADDN #4, R11
    ADDN2 #-1, R12
    CMP #0x0, R12
    BNE frr_col
    ADDN R9, R8
    ADDN2 #-1, R6
    CMP #0x0, R6
    BNE frr_row

frr_done:
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// Helper: clear ENTIRE live_w x live_h framebuffer to 0x00 (transparent)
filmsim_clear_osd_box:
    ST RP, @-R15
    STM1 (R8,R9)
    MOV R4, R8                  // R8 = fb_ptr
    CALL get_live_osd_geom
    LDI:32 #0x6A017000, R1
    LDI:8 #0x3C, R13
    LD @(R13,R1), R6
    LDI:20 #0x0FFFF, R12
    AND R12, R6                 // live_h
    MOV R8, R4
    LDI:8 #0x00, R5             // y_start = 0
    LDI:8 #0x00, R7             // 0x00000000 transparent
    CALL filmsim_fill_rect_rows
    LDM1 (R8,R9)
    LD @R15+, RP
    RET

// ---------------- Input Poller: filmsim_poll_input(R4 = key_obj) ----------------
filmsim_poll_input:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    MOV R4, R8                  // R8 = key_obj
    LDI:32 #0x6A017000, R9      // R9 = STATE_BASE

    LDI:8 #0x00, R10
    LDI:8 #0x26, R5
    LDI:8 #0x00, R6
    CALL pi_bit
    LDI:8 #0x00, R5
    LDI:8 #0x01, R6
    CALL pi_bit
    LDI:8 #0x11, R5
    LDI:8 #0x02, R6
    CALL pi_bit
    LDI:8 #0x12, R5
    LDI:8 #0x03, R6
    CALL pi_bit
    LDI:8 #0x14, R5
    LDI:8 #0x04, R6
    CALL pi_bit
    LDI:8 #0x13, R5
    LDI:8 #0x05, R6
    CALL pi_bit
    LDI:8 #0x06, R5
    LDI:8 #0x06, R6
    CALL pi_bit
    LDI:8 #0x07, R5
    LDI:8 #0x07, R6
    CALL pi_bit
    LDI:8 #0x09, R5
    LDI:8 #0x08, R6
    CALL pi_bit
    LDI:8 #0x16, R5
    LDI:8 #0x09, R6
    CALL pi_bit

    // rising = curr & (~prev) -> R11
    LDI:8 #0x1C, R13
    LD @(R13,R9), R0
    ST R10, @(R13,R9)
    LDI:32 #0xFFFFFFFF, R1
    EOR R1, R0
    AND R10, R0
    MOV R0, R11

    // 2-phase swallow latch: swallow_grace keeps previous mask for same-tick key_is_falling
    LDI:8 #0x38, R13
    LD @(R13,R9), R0
    LDI:8 #0x78, R13
    ST R0, @(R13,R9)            // swallow_grace = old swallow_mask
    AND R10, R0
    LDI:8 #0x38, R13
    ST R0, @(R13,R9)            // swallow_mask = old & curr

    CMP #0x0, R11
    BNE pi_has_edge
    LDI:32 #pi_exit, R12
    JMP @R12

pi_has_edge:
    LDI:8 #0x04, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BNE pi_menu_open

    // Re-open on single ERASE rising + MENU not held (GREEN stays stock slider reset!)
    MOV R10, R0
    LDI:8 #0x80, R1
    AND R1, R0
    CMP #0x0, R0
    BNE pi_closed_exit
    MOV R11, R0
    LDI:8 #0x01, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_closed_exit

    LDI:8 #0x01, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R9)            // menu_open = 1
    LDI:8 #0x00, R0
    LDI:8 #0x2C, R13
    ST R0, @(R13,R9)            // needs_clear = 0
    LDI:8 #0x38, R13
    ST R0, @(R13,R9)            // swallow_mask = 0
    LDI:8 #0x78, R13
    ST R0, @(R13,R9)            // swallow_grace = 0
    LDI:32 #pi_redraw_exit, R12
    JMP @R12

pi_closed_exit:
    LDI:32 #pi_exit, R12
    JMP @R12

pi_menu_open:
    // SWS (bit 1): close immediately without wiping; firmware exits Photo 2 to shoot
    MOV R11, R0
    LDI:8 #0x02, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_close
    LDI:8 #0x00, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R9)
    LDI:8 #0x2C, R13
    ST R0, @(R13,R9)
    LDI:8 #0x38, R13
    ST R0, @(R13,R9)
    LDI:8 #0x78, R13
    ST R0, @(R13,R9)
    LDI:32 #pi_exit, R12
    JMP @R12

pi_chk_close:
    // ERASE(bit0) / OK(bit6) / MENU(bit7): close, latch both masks, request native Photo 2 redraw
    MOV R11, R0
    LDI:8 #0xC1, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_info
    LDI:8 #0x00, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R9)
    LDI:8 #0x2C, R13
    ST R0, @(R13,R9)            // needs_clear = 0 (native redraw repaints full Photo 2)
    MOV R10, R0
    LDI:8 #0xC1, R1
    AND R1, R0
    LDI:8 #0x38, R13
    ST R0, @(R13,R9)            // swallow_mask = curr & 0xC1
    LDI:8 #0x78, R13
    ST R0, @(R13,R9)            // swallow_grace = curr & 0xC1
    CALL filmsim_close_and_redraw_ci
    BRA pi_exit

pi_chk_info:
    MOV R11, R0
    LDI:20 #0x00100, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_green
    LDI:8 #0x18, R13
    LD @(R13,R9), R0
    LDI:8 #0x01, R1
    EOR R1, R0
    ST R0, @(R13,R9)
    BRA pi_preview_and_redraw

pi_chk_green:
    MOV R11, R0
    LDI:20 #0x00200, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_down
    LDI:8 #0x08, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BEQ pi_ab_restore
    LDI:8 #0x0C, R13
    ST R0, @(R13,R9)
    LDI:8 #0x00, R0
    LDI:8 #0x08, R13
    ST R0, @(R13,R9)
    BRA pi_apply_and_redraw
pi_ab_restore:
    LDI:8 #0x0C, R13
    LD @(R13,R9), R0
    LDI:8 #0x08, R13
    ST R0, @(R13,R9)
    BRA pi_sync_pos

pi_chk_down:
    MOV R11, R0
    LDI:8 #0x08, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_up
    LDI:8 #0x08, R13
    LD @(R13,R9), R0
    ADDN #1, R0
    CMP #0x0C, R0
    BLT pi_store_id
    LDI:8 #0x00, R0
    BRA pi_store_id

pi_chk_up:
    MOV R11, R0
    LDI:8 #0x04, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_right
    LDI:8 #0x08, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BEQ pi_wrap_top
    ADDN2 #-1, R0
    BRA pi_store_id
pi_wrap_top:
    LDI:8 #0x0B, R0
    BRA pi_store_id

pi_chk_right:
    MOV R11, R0
    LDI:8 #0x20, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_left
    LDI:8 #0x10, R13
    LD @(R13,R9), R0
    ADDN #1, R0
    CMP #0x03, R0
    BLT pi_set_page
    LDI:8 #0x00, R0
    BRA pi_set_page

pi_chk_left:
    MOV R11, R0
    LDI:8 #0x10, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_exit
    LDI:8 #0x10, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BEQ pi_pg_wrap
    ADDN2 #-1, R0
    BRA pi_set_page
pi_pg_wrap:
    LDI:8 #0x02, R0

pi_set_page:
    LDI:8 #0x10, R13
    ST R0, @(R13,R9)
    LDI:8 #0x00, R1
    LDI:8 #0x14, R13
    ST R1, @(R13,R9)
    LSL #2, R0
    LDI:8 #0x08, R13
    ST R0, @(R13,R9)
    BRA pi_apply_and_redraw

pi_store_id:
    LDI:8 #0x08, R13
    ST R0, @(R13,R9)
pi_sync_pos:
    LDI:8 #0x08, R13
    LD @(R13,R9), R0
    MOV R0, R1
    LSR #2, R0
    LDI:8 #0x10, R13
    ST R0, @(R13,R9)
    LDI:8 #0x03, R2
    AND R2, R1
    LDI:8 #0x14, R13
    ST R1, @(R13,R9)

pi_apply_and_redraw:
    LDI:8 #0x74, R13
    LD @(R13,R9), R4
    CALL filmsim_apply_profile_sliders

pi_preview_and_redraw:
    CALL filmsim_request_ci_preview

pi_redraw_exit:
    CALL filmsim_refresh_live_osd

pi_exit:
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

pi_bit:
    ST RP, @-R15
    MOV R8, R4
    CALL orig_key_is_pressed
    CMP #0x0, R4
    BEQ pi_bit_ret
    LDI:8 #0x01, R0
    CMP #0x0, R6
    BEQ pi_bit_or
    MOV R6, R1
pi_sh_lp:
    LSL #1, R0
    ADDN2 #-1, R1
    CMP #0x0, R1
    BNE pi_sh_lp
pi_bit_or:
    OR R0, R10
pi_bit_ret:
    LD @R15+, RP
    RET

// Helper: request OVF last-photo preview re-development (0x10237818; NO-OP in LV/Movie/headless)
filmsim_request_ci_preview:
    ST RP, @-R15
    LDI:32 #0x6A017000, R1
    LDI:8 #0x74, R13
    LD @(R13,R1), R4            // ci_this
    CMP #0x0, R4
    BEQ rcp_done
    LDI:8 #0x64, R13
    LD @(R13,R4), R0            // UiHost *(ci_this + 0x64)
    CMP #0x0, R0
    BEQ rcp_done
    LDI:32 #ci_request_still_preview, R12
    CALL @R12                   // 0x10237818(ci_this) -> posts 0x01120052 (cmd=0x1C)
rcp_done:
    LD @R15+, RP
    RET

// Helper: filmsim_slot5_ptr(R4 = data_buf, R5 = bank) -> R4 = data_buf + bank*0x368 + 0x223
// Matches 0x104886D6/0x1048872A (0x1B8 + bank*0x368 + 0x38 + slot5*10 + field1). Preserves R1..R3, R5..R11.
filmsim_slot5_ptr:
    LDI:20 #0x00223, R12
    ADDN R12, R4
    MOV R5, R0
    CMP #0x0, R0
    BEQ s5p_done
    LDI:20 #0x00368, R12
s5p_lp:
    ADDN R12, R4
    ADDN2 #-1, R0
    CMP #0x0, R0
    BNE s5p_lp
s5p_done:
    RET

// Helper: filmsim_copy9(R4 = dst, R5 = src) copies 9 contiguous slot-5 slider bytes. Preserves R1..R11.
filmsim_copy9:
    LDI:8 #0x00, R13
cp9_lp:
    LDUB @(R13,R5), R0
    STB R0, @(R13,R4)
    ADDN #1, R13
    CMP #0x09, R13
    BNE cp9_lp
    RET

// ---------------- HOOK 9: filmsim_nvram_save_hook (4-byte ptr @ 0x1048B4F6) ----------------
// Intercepts UserSettings::saveToNvram -> nvram_flash_write(flash_obj, dst, src_ram, len_hw).
// Temporarily swaps any bank overridden by FilmSim 01..11 in 0xC005A790 back to its clean
// saved 00 NATIVE (Muted) sliders during the NOR flash write, then restores live film sliders.
filmsim_nvram_save_hook:
    LDI:32 #0x6A017000, R0
    LD @R0, R12
    LDI:32 #0x464C4D31, R1      // "FLM1"
    CMP R1, R12
    BNE nsh_passthrough
    LDI:32 #0xC005A790, R1      // UserSettings master SDRAM buffer
    CMP R1, R6
    BNE nsh_passthrough
    LDI:8 #0xF6, R13
    LDUB @(R13,R0), R12         // native_saved_mask (overridden banks 0..5)
    CMP #0x0, R12
    BNE nsh_wrap
nsh_passthrough:
    LDI:32 #nvram_flash_write, R12
    JMP @R12

nsh_wrap:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    ADDSP #-0x04C               // +0x00..+0x10 = R4..R7,mask; +0x14..+0x49 = 6*9B live film backup
    ST R4, @R15
    ST R5, @(R15,0x04)
    ST R6, @(R15,0x08)
    ST R7, @(R15,0x0C)
    ST R12, @(R15,0x10)
    MOV R12, R8                 // R8 = mask
    LDI:32 #0x6A017000, R9      // R9 = STATE_BASE

    // Phase 1: save live film slot-5 bytes -> stack, swap clean NATIVE sliders -> 0xC005A790
    LDI:8 #0x00, R10
    LDI:8 #0x01, R11
nsh_pre_lp:
    MOV R8, R0
    AND R11, R0
    CMP #0x0, R0
    BEQ nsh_pre_next
    MOV R10, R1
    LSL #3, R1
    ADDN R10, R1                // R1 = bank * 9
    LD @(R15,0x08), R4
    MOV R10, R5
    CALL filmsim_slot5_ptr
    MOV R4, R2                  // R2 = &master[bank].slot5[1..9]
    MOV R15, R4
    LDI:8 #0x14, R12
    ADDN R12, R4
    ADDN R1, R4                 // dst = R15 + 0x14 + bank*9
    MOV R2, R5
    CALL filmsim_copy9
    MOV R2, R4
    LDI:8 #0xC0, R5
    ADDN R9, R5
    ADDN R1, R5                 // src = STATE_BASE + 0xC0 + bank*9
    CALL filmsim_copy9
nsh_pre_next:
    LSL #1, R11
    ADDN #1, R10
    CMP #0x06, R10
    BNE nsh_pre_lp

    // Phase 2: write clean Muted sliders to NOR flash (0x10004000)
    LD @R15, R4
    LD @(R15,0x04), R5
    LD @(R15,0x08), R6
    LD @(R15,0x0C), R7
    LDI:32 #nvram_flash_write, R12
    CALL @R12
    ST R4, @R15                 // preserve return value

    // Phase 3: restore live film sliders from stack back into 0xC005A790
    LD @(R15,0x10), R8
    LDI:8 #0x00, R10
    LDI:8 #0x01, R11
nsh_post_lp:
    MOV R8, R0
    AND R11, R0
    CMP #0x0, R0
    BEQ nsh_post_next
    MOV R10, R1
    LSL #3, R1
    ADDN R10, R1
    LD @(R15,0x08), R4
    MOV R10, R5
    CALL filmsim_slot5_ptr
    MOV R15, R5
    LDI:8 #0x14, R12
    ADDN R12, R5
    ADDN R1, R5
    CALL filmsim_copy9
nsh_post_next:
    LSL #1, R11
    ADDN #1, R10
    CMP #0x06, R10
    BNE nsh_post_lp

    LD @R15, R4
    ADDSP #0x04C
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// Helper: sync ModeParam[5] (0xC005D464) & shared UserSettings slot 5 (uset+0x14 AND *(uset+0x0C)).
// Uniform across all 12 slots: 00 NATIVE restores stock Muted defaults (Key+4/Cont-3/Sharp-2)
// and clears the bank's NVRAM-guard bit; 01..11 snapshot clean NATIVE sliders before overriding
// so filmsim_nvram_save_hook never pollutes NOR flash on shutdown.
filmsim_apply_profile_sliders:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    ADDSP #-0x008               // @R15=bank, +0x04=active_id
    MOV R4, R8                  // R8 = ci_this
    LDI:32 #0x6A017000, R9      // R9 = STATE_BASE
    LDI:8 #0x08, R13
    LD @(R13,R9), R0            // active_id (0..11)
    CMP #0x0C, R0
    BNC aps_done_jmp
    ST R0, @(R15,0x04)
    MOV R0, R4
    CALL entry_name_ptr
    LDI:8 #0x27, R13
    ADDN R13, R4
    MOV R4, R10                 // R10 = film_table + active_id*48 + 0x27

    // Always update ModeParam[5] (0xC005D464) factory defaults for ticks & GREEN reset
    LDI:32 #0xC005D464, R2
    LDI:32 #mp_slot5_offs, R3
    LDI:8 #0x00, R11
aps_mp_lp:
    MOV R11, R13
    LDUB @(R13,R10), R0
    LDUB @(R13,R3), R1
    MOV R1, R13
    STB R0, @(R13,R2)
    ADDN #1, R11
    CMP #0x09, R11
    BNE aps_mp_lp

    // Sync UserSettings slot 5 only when (bank, active_id) changes
    CMP #0x0, R8
    BEQ aps_done_jmp
    LDI:8 #0x54, R13
    LD @(R13,R8), R1            // mgr = *(ci_this + 0x54)
    CMP #0x0, R1
    BEQ aps_done_jmp
    LDI:8 #0x10, R13
    LD @(R13,R1), R8            // uset = *(mgr + 0x10)
    CMP #0x0, R8
    BNE aps_have_uset
aps_done_jmp:
    BRA aps_done

aps_have_uset:
    LDI:20 #0x019A8, R13
    LDUB @(R13,R8), R11         // R11 = bank = *(u8*)(uset + 0x19A8)
    ST R11, @R15
    MOV R11, R0
    LSL #8, R0
    LD @(R15,0x04), R1          // R1 = active_id
    OR R1, R0                   // R0 = new_sig = (bank << 8) | active_id
    LDI:8 #0x7C, R13
    LD @(R13,R9), R12           // R12 = old_sig
    CMP R12, R0
    BEQ aps_done
    ST R0, @(R13,R9)            // applied_sig = new_sig

    // Maintain per-bank NATIVE snapshot (+0xC0..+0xF5) & overridden-bank bitmask (+0xF6)
    CMP #0x06, R11
    BNC aps_write_us

    LDI:8 #0x01, R2
    MOV R11, R4
    CMP #0x0, R4
    BEQ aps_bit_ok
aps_bit_lp:
    LSL #1, R2
    ADDN2 #-1, R4
    CMP #0x0, R4
    BNE aps_bit_lp
aps_bit_ok:
    LDI:8 #0xF6, R13
    LDUB @(R13,R9), R3          // R3 = native_saved_mask
    CMP #0x0, R1                // active_id == 0 (00 NATIVE)?
    BNE aps_chk_snap
    LDI:32 #0xFFFFFFFF, R0
    EOR R0, R2
    AND R2, R3
    STB R3, @(R13,R9)           // clear overridden bit: 00 NATIVE saves normally to NVRAM
    BRA aps_write_us

aps_chk_snap:
    MOV R3, R0
    AND R2, R0
    CMP #0x0, R0
    BNE aps_write_us
    OR R2, R3
    STB R3, @(R13,R9)           // mark bank as overridden & snapshot clean NATIVE sliders
    LDI:8 #0x0C, R13
    LD @(R13,R8), R4
    CMP #0x0, R4
    BNE aps_snap_ptr
    MOV R8, R4
    LDI:8 #0x14, R13
    ADDN R13, R4
aps_snap_ptr:
    MOV R11, R5
    CALL filmsim_slot5_ptr
    MOV R4, R5                  // src = &master[bank].slot5[1..9]
    MOV R11, R4
    LSL #3, R4
    ADDN R11, R4
    LDI:8 #0xC0, R13
    ADDN R13, R4
    ADDN R9, R4                 // dst = STATE_BASE + 0xC0 + bank*9
    CALL filmsim_copy9

aps_write_us:
    // Write local snapshot (uset + 0x14)
    MOV R8, R4
    LDI:8 #0x14, R13
    ADDN R13, R4
    MOV R11, R5
    CALL filmsim_slot5_ptr
    MOV R10, R5
    CALL filmsim_copy9

    // Write shared master SDRAM (*(uset + 0x0C)) so 0x1048D0DC keeps preset sliders
    // across Screen 0x0113 exit/re-entry, still capture & OVF preview
    LDI:8 #0x0C, R13
    LD @(R13,R8), R4
    CMP #0x0, R4
    BEQ aps_done
    MOV R11, R5
    CALL filmsim_slot5_ptr
    MOV R10, R5
    CALL filmsim_copy9

aps_done:
    ADDSP #0x008
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// Helper: trigger stock full-screen redraw of Screen 0x0113 when closing modal menu
filmsim_close_and_redraw_ci:
    ST RP, @-R15
    STM1 (R8,R9)
    LDI:32 #0x6A017000, R9
    LDI:8 #0x74, R13
    LD @(R13,R9), R8            // R8 = ci_this
    CMP #0x0, R8
    BEQ crc_fallback
    LDI:8 #0x54, R13
    LD @(R13,R8), R4            // R4 = root widget *(ci_this + 0x54)
    CMP #0x0, R4
    BEQ crc_fallback
    LDI:8 #0x10, R13
    LD @(R13,R4), R0            // uset = *(mgr + 0x10)
    CMP #0x0, R0
    BEQ crc_chk_subw
    MOV R8, R4
    CALL filmsim_apply_profile_sliders
    MOV R8, R4
    LDI:32 #ci_load_active_sliders, R12
    CALL @R12                   // 0x102378D0(ci_this)
    MOV R8, R4
    LDI:32 #ci_cache_default_sliders, R12
    CALL @R12                   // 0x1023E806(ci_this)
crc_chk_subw:
    LDI:8 #0x88, R13
    LD @(R13,R8), R4            // preview sub-widget *(ci_this + 0x88)
    CMP #0x0, R4
    BEQ crc_chk_ui
    LDI:32 #ci_cache_subwidget_sliders, R12
    CALL @R12                   // 0x10230EA0(subwidget)
crc_chk_ui:
    LDI:8 #0x30, R13
    LD @(R13,R8), R0            // UiContainer *(ci_this + 0x30)
    CMP #0x0, R0
    BEQ crc_inval
    MOV R8, R4
    LDI:32 #ci_refresh_slider_widgets, R12
    CALL @R12                   // 0x10237D98(ci_this)
    MOV R8, R4
    LDI:32 #ci_refresh_radar_chart, R12
    CALL @R12                   // 0x10237E46(ci_this)
    MOV R8, R4
    LDI:32 #ci_update_radar_polygon, R12
    CALL @R12                   // 0x1023D4F8(ci_this)
crc_inval:
    LDI:8 #0x54, R13
    LD @(R13,R8), R4
    LDI:32 #widget_invalidate_all, R12
    CALL @R12                   // 0x104FB81E(root)
    CALL filmsim_request_ci_preview
    MOV R8, R4
    LDI:8 #0x01, R5
    LDI:32 #ui_screen_request_redraw, R12
    CALL @R12                   // 0x10230018(ci_this, 1)
    BRA crc_done
crc_fallback:
    LDI:8 #0x34, R13
    LD @(R13,R9), R0
    LDI:32 #0x46425631, R1
    CMP R1, R0
    BNE crc_done
    LDI:8 #0x24, R13
    LD @(R13,R9), R4
    CMP #0x0, R4
    BEQ crc_done
    CALL filmsim_clear_osd_box
    CALL filmsim_refresh_live_osd
crc_done:
    LDM1 (R8,R9)
    LD @R15+, RP
    RET

// ---------------- OSD Renderer: filmsim_render_osd(R4 = fb_ptr) ----------------
// Edge-to-edge full-screen menu (10 rows on 480 px) & pixel-centered Photo 2 badge.
filmsim_render_osd:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    ADDSP #-0x018
    MOV R4, R8                  // R8 = fb_ptr
    LDI:32 #0x6A017000, R9      // R9 = STATE_BASE

    CALL get_live_osd_geom

    LDI:8 #0x04, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BNE ro_draw_menu

    // Compact standby badge directly above Check label inside Photo 2:
    //   x_center = (live_w >> 1) + 4  (324 on 640x480 real LCD, 364 on 720x480)
    //   x_px     = x_center - len * 12  (204..444 for 10-char badges on 640x480)
    //   y_px     = 352                  (cell 352..399: below hex 'C', above Check)
    LDI:8 #0x08, R13
    LD @(R13,R9), R4
    CMP #0x0, R4
    BEQ ro_done_jmp
    CMP #0x0C, R4
    BNC ro_done_jmp
    LSL #2, R4
    MOV R4, R13
    LDI:32 #badge_names, R1
    LD @(R13,R1), R6
    LDI:32 #fmt_badge, R5       // "[%s]"
    CALL ro_sprintf

    // Compute strlen(0x6A017080) -> R6
    LDI:32 #0x6A017080, R1
    LDI:8 #0x00, R6
ro_badge_len_lp:
    LDUB @R1, R0
    CMP #0x0, R0
    BEQ ro_badge_len_done
    ADDN #1, R6
    ADDN #1, R1
    BRA ro_badge_len_lp
ro_badge_len_done:
    // half_w = len * 12 = (len << 3) + (len << 2) -> R7
    MOV R6, R7
    LSL #3, R7
    LSL #2, R6
    ADDN R6, R7

    // x_center = (live_w >> 1) + 4 -> R2; x_px = x_center - half_w -> R2
    LDI:8 #0x3C, R13
    LD @(R13,R9), R2
    LSR #15, R2
    LSR #1, R2                  // live_w
    LSR #1, R2                  // live_w >> 1
    ADDN #4, R2                 // x_center = (live_w >> 1) + 4
    SUB R7, R2                  // x_px

    // y_offset = 352 * live_pitch = (p << 8) + (p << 6) + (p << 5) -> R1
    LDI:8 #0x30, R13
    LD @(R13,R9), R0            // live_pitch
    MOV R0, R1
    LSL #8, R1
    MOV R0, R4
    LSL #6, R4
    ADDN R4, R1
    LSL #5, R0
    ADDN R0, R1
    ADDN R2, R1                 // byte offset = 352 * live_pitch + x_px

    ST R8, @-R15
    ADDN R1, R8                 // offset fb_ptr safely (osd_draw_glyph uses byte stores)
    LDI:8 #0x00, R7             // y_cell = 0
    LDI:8 #0x14, R0             // yellow fg
    LDI:8 #0x7F, R1             // translucent dark pill bg
    CALL ro_draw_buf
    LD @R15+, R8
ro_done_jmp:
    LDI:32 #ro_exit, R12
    JMP @R12

ro_draw_menu:
    // Read live_h -> save on stack slot? No, read from STATE_BASE + 0x3C whenever needed.
    // Fill edge-to-edge full-screen bands:
    //   Header: y = 0..47          -> 0x2E2E2E2E
    //   Body:   y = 48..(h - 49)   -> 0x7F7F7F7F
    //   Footer: y = (h - 48)..(h-1)-> 0x2E2E2E2E
    MOV R8, R4
    LDI:8 #0x00, R5
    LDI:8 #0x30, R6             // 48 rows
    LDI:32 #0x2E2E2E2E, R7
    CALL filmsim_fill_rect_rows

    LDI:8 #0x3C, R13
    LD @(R13,R9), R6
    LDI:20 #0x0FFFF, R12
    AND R12, R6                 // live_h
    LDI:8 #0x60, R12            // 96
    SUB R12, R6                 // live_h - 96
    MOV R8, R4
    LDI:8 #0x30, R5             // y = 48
    LDI:32 #0x7F7F7F7F, R7
    CALL filmsim_fill_rect_rows

    LDI:8 #0x3C, R13
    LD @(R13,R9), R5
    LDI:20 #0x0FFFF, R12
    AND R12, R5                 // live_h
    LDI:8 #0x30, R12            // 48
    SUB R12, R5                 // y = live_h - 48
    MOV R8, R4
    LDI:8 #0x30, R6             // 48 rows
    LDI:32 #0x2E2E2E2E, R7
    CALL filmsim_fill_rect_rows

    // Row 0: Title " FILMSIM %d/3 [%-10s]" (fg=0x14, bg=0x2E)
    LDI:8 #0x10, R13
    LD @(R13,R9), R10           // R10 = page (0..2)
    MOV R10, R6
    ADDN #1, R6
    LDI:32 #page_titles, R1
    MOV R10, R2
    LSL #2, R2
    MOV R2, R13
    LD @(R13,R1), R7
    LDI:32 #fmt_title, R5
    CALL ro_sprintf
    LDI:8 #0x00, R7
    LDI:8 #0x14, R0
    LDI:8 #0x2E, R1
    CALL ro_draw_buf

    // Row 1: Status " %-6s > %-14.14s" (fg=0xFF, bg=0x7F)
    LDI:8 #0x18, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BEQ ro_mnt_muted
    LDI:32 #str_global, R6
    BRA ro_mnt_ok
ro_mnt_muted:
    LDI:32 #str_muted, R6
ro_mnt_ok:
    LDI:8 #0x08, R13
    LD @(R13,R9), R4
    CALL entry_name_ptr
    MOV R4, R7
    LDI:32 #fmt_status, R5
    CALL ro_sprintf
    LDI:8 #0x01, R7
    LDI:8 #0xFF, R0
    LDI:8 #0x7F, R1
    CALL ro_draw_buf

    // Row 2: Divider
    LDI:32 #str_divider, R5
    LDI:8 #0x02, R7
    LDI:8 #0xFF, R0
    LDI:8 #0x7F, R1
    CALL ro_draw_str

    // Rows 3..6: 4 items for current page
    LDI:8 #0x00, R11
ro_item_lp:
    MOV R10, R4
    LSL #2, R4
    ADDN R11, R4
    MOV R4, R6
    LDI:8 #0x14, R13
    LD @(R13,R9), R0
    CMP R11, R0
    BEQ ro_cur_gt
    LDI:8 #0x20, R5
    BRA ro_chk_act
ro_cur_gt:
    LDI:8 #0x3E, R5
ro_chk_act:
    LDI:8 #0x08, R13
    LD @(R13,R9), R0
    CMP R4, R0
    BEQ ro_act_star
    LDI:8 #0x20, R2
    BRA ro_fmt_item
ro_act_star:
    LDI:8 #0x2A, R2
ro_fmt_item:
    MOV R5, R0
    MOV R2, R1
    MOV R6, R4
    CALL entry_name_ptr
    MOV R4, R7
    LDI:32 #fmt_item, R5
    ST R7, @R15
    ST R1, @(R15,0x04)
    MOV R6, R7
    MOV R0, R6
    CALL ro_sprintf

    MOV R11, R7
    ADDN #3, R7                 // row = 3 + i
    LDI:8 #0x14, R13
    LD @(R13,R9), R0
    CMP R11, R0
    BNE ro_row_norm
    LDI:8 #0x14, R0             // yellow highlight
    LDI:8 #0x7F, R1
    BRA ro_row_go
ro_row_norm:
    LDI:8 #0xFF, R0
    LDI:8 #0x7F, R1
ro_row_go:
    CALL ro_draw_buf
    ADDN #1, R11
    CMP #0x04, R11
    BNE ro_item_lp

    // Row 7: Hint line 1
    LDI:32 #str_hint1, R5
    LDI:8 #0x07, R7
    LDI:8 #0xFF, R0
    LDI:8 #0x7F, R1
    CALL ro_draw_str

    // Row 8: Hint line 2
    LDI:32 #str_hint2, R5
    LDI:8 #0x08, R7
    LDI:8 #0xFF, R0
    LDI:8 #0x7F, R1
    CALL ro_draw_str

    // Row 9: Footer (fg=0x14, bg=0x2E)
    LDI:32 #str_footer, R5
    LDI:8 #0x09, R7
    LDI:8 #0x14, R0
    LDI:8 #0x2E, R1
    CALL ro_draw_str

ro_exit:
    LDI:8 #0x00, R4
    ADDSP #0x018
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

ro_sprintf:
    LDI:8 #0x80, R4
    ADDN R9, R4
    LDI:32 #sprintf, R12
    JMP @R12

entry_name_ptr:
    MOV R4, R12
    LSL #5, R4
    LSL #4, R12
    ADDN R12, R4
    LDI:32 #film_table, R12
    ADDN R12, R4
    RET

// Calls firmware osd_draw_string(ctx=0xC004CF2C, str=R5, x=0, y=R7) with live pitch & height
ro_draw_buf:
    LDI:8 #0x80, R5
    ADDN R9, R5
ro_draw_str:
    ST RP, @-R15
    ADDSP #-0x018
    LDI:8 #0x00, R6
    ST R8, @R15
    LDI:8 #0x30, R13
    LD @(R13,R9), R2            // live_pitch
    LDI:8 #0x06, R13
    STH R2, @(R13,R15)
    LDI:8 #0x3C, R13
    LD @(R13,R9), R2
    LDI:20 #0x0FFFF, R12
    AND R12, R2                 // live_h
    LDI:8 #0x0A, R13
    STH R2, @(R13,R15)
    LDI:8 #0x0E, R13
    STH R0, @(R13,R15)
    LDI:8 #0x12, R13
    STH R1, @(R13,R15)
    LDI:32 #0xC004CF2C, R4
    LDI:32 #osd_draw_string, R12
    CALL @R12
    ADDSP #0x018
    LD @R15+, RP
    RET

// ---------------- Read-Only Strings & 12-Slot Film Table ----------------
.align 4
pg_t0: .asciz "PENTAX EXT"
pg_t1: .asciz "4-SEASONS"
pg_t2: .asciz "FILM SIM"

.align 4
page_titles:
    .word pg_t0, pg_t1, pg_t2

fmt_title:   .asciz " FILMSIM %d/3 [%-10s]"
fmt_status:  .asciz " %-6s > %-14.14s"
fmt_item:    .asciz " %c %02d %-14s %c"
fmt_badge:   .asciz "[%s]"
str_divider: .asciz " ------------------------"
str_muted:   .asciz "MUTED"
str_global:  .asciz "GLOBAL"
str_hint1:   .asciz " INF:MNT(MUTED/GLOBAL)"
str_hint2:   .asciz " GRN:A/B  OK/MENU/ERS:EXIT"
str_footer:  .asciz " UD:SEL LR:PG SWS:SHOOT"

bn_0:  .asciz "NATIVE"
bn_1:  .asciz "SATOBI"
bn_2:  .asciz "FLAT"
bn_3:  .asciz "GOLD"
bn_4:  .asciz "HARUBENI"
bn_5:  .asciz "KATEN"
bn_6:  .asciz "KYUSHU"
bn_7:  .asciz "FUYUNO"
bn_8:  .asciz "C-CHROME"
bn_9:  .asciz "VELVIA50"
bn_10: .asciz "KODACH64"
bn_11: .asciz "PORTRA"

.align 4
badge_names:
    .word bn_0, bn_1, bn_2, bn_3, bn_4, bn_5
    .word bn_6, bn_7, bn_8, bn_9, bn_10, bn_11

.align 4
mp_slot5_offs:
    .byte 1, 2, 5, 3, 4, 10, 11, 6, 7

.align 4
film_table:
    // +0x26..+0x2F: mode_id, f1_sat, f2_hue, f3_cont, f4_sharp, f5_key, f6_smode, f7_hs_en, f8_hi, f9_sh
    // Raw slider values: 0=-4 .. 4=0 .. 8=+4; f6_smode=0 Normal; f7_hs_en=0 Off / 1 On.
    // Page 1/3 PENTAX EXT (00..03): NATIVE(MUTED), SATOBI, FLAT, GOLD
    // 00: NATIVE (stock Muted defaults)
    .asciz "NATIVE"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 8192, 0, 0, 0, 8192, 0, 0, 0, 8192
    .byte 0, 4, 4, 1, 2, 8, 0, 0, 4, 4

    // 01: SATOBI (Pentax mode 28)
    .asciz "SATOBI"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 7198, 1159, -165, 1119, 6130, 943, 810, 1588, 5794
    .byte 28, 4, 4, 6, 4, 4, 0, 0, 4, 4

    // 02: FLAT (Pentax mode 27)
    .asciz "FLAT"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 8224, 67, -99, 620, 7664, -92, 268, 194, 7730
    .byte 27, 4, 4, 0, 4, 4, 0, 0, 4, 4

    // 03: GOLD (Pentax mode 33)
    .asciz "GOLD"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 7736, 385, 71, -118, 8011, 299, -186, 175, 8203
    .byte 33, 4, 4, 4, 1, 4, 0, 0, 4, 4

    // Page 2/3 4-SEASONS (04..07): HARUBENI, KATEN, KYUSHU, FUYUNO
    // 04: HARUBENI (KF 0x021A mode 29)
    .asciz "HARUBENI"
    .byte 0,0,0,0,0,0,0,0,0,0,0
    .half 8969, 1010, -1787, -735, 10060, -1133, -1238, 2711, 6719
    .byte 29, 4, 4, 6, 3, 4, 0, 1, 4, 2

    // 05: KATEN (KF 0x021A mode 30)
    .asciz "KATEN"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 9436, -894, -350, 154, 9509, -1471, 442, -821, 8571
    .byte 30, 4, 4, 8, 5, 4, 0, 1, 7, 1

    // 06: KYUSHU (KF 0x021A mode 31)
    .asciz "KYUSHU"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 8939, -1642, 895, 1247, 5915, 1030, 57, 2165, 5970
    .byte 31, 4, 4, 5, 4, 3, 0, 1, 4, 3

    // 07: FUYUNO (KF 0x021A mode 32)
    .asciz "FUYUNO"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 5924, 2000, 268, 325, 7046, 821, 401, 2237, 5554
    .byte 32, 4, 4, 8, 5, 7, 0, 1, 0, 8

    // Page 3/3 FILM SIM (08..11): CLASSIC CHROME, VELVIA 50, KODACHROME 64, PORTRA 400

    // 08: CLASSIC CHROME (non-Pentax: neutral middle)
    .asciz "CLASSIC CHROME"
    .byte 0,0,0,0,0
    .half 7600, 900, -308, 420, 6950, 822, 320, 1750, 6122
    .byte 100, 4, 4, 4, 4, 4, 0, 0, 4, 4

    // 09: VELVIA 50 (non-Pentax: neutral middle)
    .asciz "VELVIA 50"
    .byte 0,0,0,0,0,0,0,0,0,0
    .half 10650, -1420, -1038, -680, 10820, -1948, -900, -820, 9912
    .byte 101, 4, 4, 4, 4, 4, 0, 0, 4, 4

    // 10: KODACHROME 64 (non-Pentax: neutral middle)
    .asciz "KODACHROME 64"
    .byte 0,0,0,0,0,0
    .half 9350, -250, -908, 520, 8250, -578, 350, 1450, 6392
    .byte 102, 4, 4, 4, 4, 4, 0, 0, 4, 4

    // 11: PORTRA 400 (non-Pentax: neutral middle)
    .asciz "PORTRA 400"
    .byte 0,0,0,0,0,0,0,0,0
    .half 8680, 320, -808, -120, 8620, -308, -180, 920, 7452
    .byte 103, 4, 4, 4, 4, 4, 0, 0, 4, 4
