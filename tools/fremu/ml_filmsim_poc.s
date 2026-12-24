// Virtual Film Magazine (12-slot Custom Image / Four-Seasons / Film Sim) for PENTAX K-5 IIs 1.07.
// Real-hardware UX & isolation build:
//   - Full 4-hook key isolation (key_is_pressed 0x104B73A2, key_is_rising 0x104B744E,
//     key_is_falling 0x104B747C, key_is_repeat 0x104B74AA) so INFO screen Up/Down NEVER leaks.
//   - Cold-boot dirty-SRAM safe sentinels ("FLM1" / "POLL" / "FBV1") + MENU+Power-ON kill-switch.
//   - GREEN(0x16)+ERASE(0x26) zero-conflict modal chord (Playback single ERASE untouched).
//   - Edge-to-edge full-screen modal UI using live OSD geometry (0x400400C4 / 0x400400C6 / 0x400400CC).
//   - Standby badge "[%.12s]" relocated to (col=12, row=5) above INFO screen AF focus indicator.
//   - Full R0..R3 ABI save/restore in filmsim_ccm_hook (0x104F04F8).
//   - 4-byte OSD DMA commit pointer hook at 0x104AF652 (replaces 0x1069D482 inside 0x104AF622).
//
// Memory layout:
//   Code & read-only preset tables : ROM cave 0x107CD800 (inside 0x107CD800..0x107CEFFF, 6,144 B)
//   Mutable state, desc & line_buf : on-chip SRAM 0x6A017800..0x6A0178FF (zero FW refs > 0x6A017000)
//
// SRAM state layout @ 0x6A017800 (STATE_BASE):
//   +0x00 magic        = 0x464C4D31 ("FLM1")
//   +0x04 menu_open    (0 = standby, 1 = modal menu active)
//   +0x08 active_id    (0 = NATIVE, 1..11 = film preset index)
//   +0x0C saved_id     (remembered roll for GREEN A/B compare; default 3 = KYUSHU)
//   +0x10 page         (0..2)
//   +0x14 cursor       (0..3 within current page)
//   +0x18 mount_mode   (0 = MUTED carrier slot idx=5, 1 = GLOBAL override)
//   +0x1C prev_keys    (10-bit debounced raw button bitmask)
//   +0x20 last_hw_disp (cached R4 passed to lcd_dma_set_osd_addr)
//   +0x24 last_fb_ptr  (cached R5 passed to lcd_dma_set_osd_addr)
//   +0x28 in_poll      (re-entrancy sentinel: 0x504F4C4C "POLL" when active)
//   +0x2C needs_clear  (1 after menu close -> clears full screen to 0x00 transparent)
//   +0x30 live_pitch   (cached OSD line pitch in bytes >= live_w)
//   +0x34 fb_valid     (0x46425631 "FBV1" once osd_dma_commit has captured handles)
//   +0x38 swallow_mask (closing key bits 0xC1 = OK|MENU|ERASE held until release)
//   +0x3C live_wh      (packed (live_w << 16) | live_h)
//   +0x40 virtual_ccm_desc (0x2C bytes copied from Muted descriptor 0xC006CBD4)
//   +0x80 line_buf     (64 bytes scratch buffer for firmware sprintf)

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

// ---------------- Shared Helper: filmsim_should_swallow(R4 = key_code) ----------------
// Returns R4 = 1 if key_code must be swallowed across all 4 key hooks, else 0.
// Preserves R8..R11.
filmsim_should_swallow:
    LDI:32 #0x6A017800, R1
    LD @R1, R0
    LDI:32 #0x464C4D31, R12
    CMP R12, R0
    BNE ss_no

    // menu_open == 1 -> swallow modal key set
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
    LDI:8 #0x16, R12            // GREEN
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
    // Suppress residual closing key press/release stored in swallow_mask (0xC1)
    // and suppress ERASE while GREEN is still held after chord close.
    LDI:8 #0x38, R13
    LD @(R13,R1), R0            // swallow_mask
    LDI:8 #0x26, R12            // ERASE (bit 0)
    CMP R12, R4
    BNE ss_chk_ok
    LDI:8 #0x01, R12
    AND R0, R12
    CMP #0x0, R12
    BNE ss_yes
    LDI:8 #0x1C, R13
    LD @(R13,R1), R0            // prev_keys
    LDI:20 #0x00200, R12        // GREEN bit (bit 9)
    AND R12, R0
    CMP #0x0, R0
    BNE ss_yes
    BRA ss_no

ss_chk_ok:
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

ss_no:
    LDI:8 #0x00, R4
    RET
ss_yes:
    LDI:8 #0x01, R4
    RET

// ---------------- Shared Helper: filmsim_poll_check(R4 = key_obj) ----------------
// Runs lazy GREEN+ERASE activation (with MENU+Power-ON kill-switch) or active polling.
// Re-entrancy guarded via exact 32-bit sentinel "POLL" (0x504F4C4C).
filmsim_poll_check:
    ST RP, @-R15
    STM1 (R8,R9)
    MOV R4, R8                  // R8 = key_obj
    LDI:32 #0x6A017800, R9      // R9 = STATE_BASE

    LDI:8 #0x28, R13
    LD @(R13,R9), R0
    LDI:32 #0x504F4C4C, R1      // "POLL"
    CMP R1, R0
    BEQ pc_done

    ST R1, @(R13,R9)            // in_poll = "POLL"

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

    // Activation chord: GREEN(0x16) held AND ERASE(0x26) held
    MOV R8, R4
    LDI:8 #0x16, R5
    CALL orig_key_is_pressed
    CMP #0x0, R4
    BEQ pc_clear_done

    MOV R8, R4
    LDI:8 #0x26, R5
    CALL orig_key_is_pressed
    CMP #0x0, R4
    BEQ pc_clear_done

    // Initialize SRAM state (preserve +0x20/+0x24/+0x34 live OSD handles!)
    LDI:32 #0x464C4D31, R0
    ST R0, @R9                  // magic = "FLM1"
    LDI:8 #0x01, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R9)            // menu_open = 1
    LDI:8 #0x00, R0
    LDI:8 #0x08, R13
    ST R0, @(R13,R9)            // active_id = 0
    LDI:8 #0x03, R0
    LDI:8 #0x0C, R13
    ST R0, @(R13,R9)            // saved_id = 3 (KYUSHU)
    LDI:8 #0x00, R0
    LDI:8 #0x10, R13
    ST R0, @(R13,R9)            // page = 0
    LDI:8 #0x14, R13
    ST R0, @(R13,R9)            // cursor = 0
    LDI:8 #0x18, R13
    ST R0, @(R13,R9)            // mount_mode = 0 (MUTED)
    LDI:20 #0x00201, R0         // prev_keys = ERASE(bit0) | GREEN(bit9)
    LDI:8 #0x1C, R13
    ST R0, @(R13,R9)
    LDI:8 #0x00, R0
    LDI:8 #0x2C, R13
    ST R0, @(R13,R9)            // needs_clear = 0
    LDI:8 #0x38, R13
    ST R0, @(R13,R9)            // swallow_mask = 0

    LDI:32 #filmsim_refresh_live_osd, R12
    CALL @R12
    BRA pc_clear_done

pc_active:
    MOV R8, R4
    LDI:32 #filmsim_poll_input, R12
    CALL @R12

pc_clear_done:
    LDI:8 #0x00, R0
    LDI:8 #0x28, R13
    ST R0, @(R13,R9)            // in_poll = 0
pc_done:
    LDM1 (R8,R9)
    LD @R15+, RP
    RET

// ---------------- HOOK 1A: key_is_pressed (0x104B73A2) ----------------
filmsim_key_hook:
    ST RP, @-R15
    STM1 (R8,R9,R10)
    MOV R4, R8                  // R8 = key_obj
    MOV R5, R9                  // R9 = key_code
    LDI:32 #0x6A017800, R10     // R10 = STATE_BASE

    // Avoid re-entrant polling when orig_key_is_pressed is called internally
    LDI:8 #0x28, R13
    LD @(R13,R10), R0
    LDI:32 #0x504F4C4C, R1
    CMP R1, R0
    BEQ kh_passthrough

    // Update state machine
    MOV R8, R4
    CALL filmsim_poll_check

    // Raw pressed state
    MOV R8, R4
    MOV R9, R5
    CALL orig_key_is_pressed
    MOV R4, R0

    // Instant shutter escape on SWS (0x00) or SWR (0x01) when menu is open
    LD @R10, R1
    LDI:32 #0x464C4D31, R12
    CMP R12, R1
    BNE kh_ret_r0
    LDI:8 #0x04, R13
    LD @(R13,R10), R1
    CMP #0x0, R1
    BEQ kh_chk_sw
    CMP #0x00, R9
    BEQ kh_shutter
    CMP #0x01, R9
    BEQ kh_shutter
    BRA kh_chk_sw

kh_shutter:
    CMP #0x0, R0
    BEQ kh_ret_r0
    LDI:8 #0x00, R2
    LDI:8 #0x04, R13
    ST R2, @(R13,R10)           // menu_open = 0
    LDI:8 #0x38, R13
    ST R2, @(R13,R10)           // swallow_mask = 0
    LDI:8 #0x01, R2
    LDI:8 #0x2C, R13
    ST R2, @(R13,R10)           // needs_clear = 1
    LDI:32 #filmsim_refresh_live_osd, R12
    CALL @R12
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
// Full R0..R3 ABI save/restore; returns virtual SRAM descriptor (0x6A017840) when active.
filmsim_ccm_hook:
    ST R0, @-R15
    ST R1, @-R15
    ST R2, @-R15
    ST R3, @-R15

    LDI:32 #0x6A017800, R0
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
    LDI:32 #0x6A017840, R4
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
    LDI:32 #0x6A017800, R10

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

    LDI:8 #0x04, R13
    LD @(R13,R10), R0
    CMP #0x0, R0
    BEQ oc_chk_clear
    MOV R9, R4
    LDI:32 #filmsim_render_osd, R12
    CALL @R12
    BRA oc_commit

oc_chk_clear:
    LDI:8 #0x2C, R13
    LD @(R13,R10), R0
    CMP #0x0, R0
    BEQ oc_chk_badge
    LDI:8 #0x00, R0
    ST R0, @(R13,R10)
    MOV R9, R4
    LDI:32 #filmsim_clear_osd_box, R12
    CALL @R12

oc_chk_badge:
    LDI:8 #0x08, R13
    LD @(R13,R10), R0
    CMP #0x0, R0
    BEQ oc_commit
    MOV R9, R4
    LDI:32 #filmsim_render_osd, R12
    CALL @R12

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
    LDI:32 #0x6A017800, R1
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
    LDI:32 #filmsim_osd_commit_hook, R12
    CALL @R12
rlo_done:
    LD @R15+, RP
    RET

// Helper: query live OSD geometry (width, height, pitch) & cache at STATE_BASE + 0x30 / 0x3C
get_live_osd_geom:
    ST RP, @-R15
    STM1 (R8,R9,R10)
    LDI:32 #0x6A017800, R10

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
    LDI:32 #0x6A017800, R1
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
    LDI:32 #0x6A017800, R1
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
    LDI:32 #0x6A017800, R9      // R9 = STATE_BASE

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

    // Release any cleared bits in swallow_mask (swallow_mask &= curr)
    LDI:8 #0x38, R13
    LD @(R13,R9), R0
    AND R10, R0
    ST R0, @(R13,R9)

    CMP #0x0, R11
    BNE pi_has_edge
    LDI:32 #pi_exit, R12
    JMP @R12

pi_has_edge:
    LDI:8 #0x04, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BNE pi_menu_open

    // Re-open ONLY on GREEN held + ERASE rising + MENU not held
    MOV R10, R0
    LDI:8 #0x80, R1
    AND R1, R0
    CMP #0x0, R0
    BNE pi_closed_exit
    MOV R10, R0
    LDI:20 #0x00200, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_closed_exit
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
    LDI:32 #pi_redraw_exit, R12
    JMP @R12

pi_closed_exit:
    LDI:32 #pi_exit, R12
    JMP @R12

pi_menu_open:
    // SWS (bit 1): close immediately with swallow_mask = 0
    MOV R11, R0
    LDI:8 #0x02, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_close
    LDI:8 #0x00, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R9)
    LDI:8 #0x38, R13
    ST R0, @(R13,R9)
    LDI:8 #0x01, R0
    LDI:8 #0x2C, R13
    ST R0, @(R13,R9)
    LDI:32 #pi_redraw_exit, R12
    JMP @R12

pi_chk_close:
    // ERASE(bit0) / OK(bit6) / MENU(bit7): close and latch swallow_mask until release
    MOV R11, R0
    LDI:8 #0xC1, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_info
    LDI:8 #0x00, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R9)
    MOV R10, R0
    LDI:8 #0xC1, R1
    AND R1, R0
    LDI:8 #0x38, R13
    ST R0, @(R13,R9)            // swallow_mask = curr & 0xC1
    LDI:8 #0x01, R0
    LDI:8 #0x2C, R13
    ST R0, @(R13,R9)
    LDI:32 #pi_redraw_exit, R12
    JMP @R12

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
    LDI:32 #pi_redraw_exit, R12
    JMP @R12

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
    LDI:32 #pi_redraw_exit, R12
    JMP @R12
pi_ab_restore:
    LDI:8 #0x0C, R13
    LD @(R13,R9), R0
    LDI:8 #0x08, R13
    ST R0, @(R13,R9)
    LDI:32 #pi_sync_pos, R12
    JMP @R12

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
    BRA pi_redraw_exit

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

pi_redraw_exit:
    LDI:32 #filmsim_refresh_live_osd, R12
    CALL @R12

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

// ---------------- OSD Renderer: filmsim_render_osd(R4 = fb_ptr) ----------------
// Edge-to-edge full-screen menu (10 rows on 480 px) & relocated standby badge (col=12, row=5).
filmsim_render_osd:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    ADDSP #-0x018
    MOV R4, R8                  // R8 = fb_ptr
    LDI:32 #0x6A017800, R9      // R9 = STATE_BASE

    CALL get_live_osd_geom

    LDI:8 #0x04, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BNE ro_draw_menu

    // Standby badge above INFO screen AF focus indicator: (col=12, row=5)
    LDI:8 #0x08, R13
    LD @(R13,R9), R4
    CMP #0x0, R4
    BEQ ro_done_jmp
    CALL entry_name_ptr
    MOV R4, R6
    LDI:32 #0x6A017880, R4
    LDI:32 #fmt_badge, R5       // "[%.12s]"
    LDI:32 #sprintf, R12
    CALL @R12
    LDI:32 #0x6A017880, R5
    LDI:8 #0x0C, R6             // col = 12 (288 px)
    LDI:8 #0x05, R7             // row = 5 (240 px, above INFO AF indicator)
    LDI:8 #0x14, R0             // yellow fg
    LDI:8 #0x7F, R1             // translucent dark pill bg
    CALL ro_draw_str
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
    LDI:32 #0x6A017880, R4
    LDI:32 #fmt_title, R5
    LDI:32 #sprintf, R12
    CALL @R12
    LDI:32 #0x6A017880, R5
    LDI:8 #0x00, R6
    LDI:8 #0x00, R7
    LDI:8 #0x14, R0
    LDI:8 #0x2E, R1
    CALL ro_draw_str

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
    LDI:32 #0x6A017880, R4
    LDI:32 #fmt_status, R5
    LDI:32 #sprintf, R12
    CALL @R12
    LDI:32 #0x6A017880, R5
    LDI:8 #0x00, R6
    LDI:8 #0x01, R7
    LDI:8 #0xFF, R0
    LDI:8 #0x7F, R1
    CALL ro_draw_str

    // Row 2: Divider
    LDI:32 #str_divider, R5
    LDI:8 #0x00, R6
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
    LDI:32 #0x6A017880, R4
    LDI:32 #fmt_item, R5
    ST R7, @R15
    ST R1, @(R15,0x04)
    MOV R6, R7
    MOV R0, R6
    LDI:32 #sprintf, R12
    CALL @R12

    LDI:32 #0x6A017880, R5
    LDI:8 #0x00, R6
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
    CALL ro_draw_str
    ADDN #1, R11
    CMP #0x04, R11
    BNE ro_item_lp

    // Row 7: Hint line 1
    LDI:32 #str_hint1, R5
    LDI:8 #0x00, R6
    LDI:8 #0x07, R7
    LDI:8 #0xFF, R0
    LDI:8 #0x7F, R1
    CALL ro_draw_str

    // Row 8: Hint line 2
    LDI:32 #str_hint2, R5
    LDI:8 #0x00, R6
    LDI:8 #0x08, R7
    LDI:8 #0xFF, R0
    LDI:8 #0x7F, R1
    CALL ro_draw_str

    // Row 9: Footer (fg=0x14, bg=0x2E)
    LDI:32 #str_footer, R5
    LDI:8 #0x00, R6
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

entry_name_ptr:
    MOV R4, R12
    LSL #5, R4
    LSL #4, R12
    ADDN R12, R4
    LDI:32 #film_table, R12
    ADDN R12, R4
    RET

// Calls firmware osd_draw_string(ctx=0xC004CF2C, str=R5, x=R6, y=R7) with live pitch & height
ro_draw_str:
    ST RP, @-R15
    ADDSP #-0x018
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
pg_t0: .asciz "4-SEASONS"
pg_t1: .asciz "PENTAX EXT"
pg_t2: .asciz "FILM SIM"

.align 4
page_titles:
    .word pg_t0, pg_t1, pg_t2

fmt_title:   .asciz " FILMSIM %d/3 [%-10s]"
fmt_status:  .asciz " %-6s > %-14.14s"
fmt_item:    .asciz " %c %02d %-14s %c"
fmt_badge:   .asciz "[%.12s]"
str_divider: .asciz " ------------------------"
str_muted:   .asciz "MUTED"
str_global:  .asciz "GLOBAL"
str_hint1:   .asciz " INF:MNT(MUTED/GLOBAL)"
str_hint2:   .asciz " GRN:A/B  OK/ERASE:EXIT"
str_footer:  .asciz " UD:SEL LR:PG SWS:SHOOT"

.align 4
film_table:
    // 00: NATIVE
    .asciz "NATIVE"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 8192, 0, 0, 0, 8192, 0, 0, 0, 8192
    .half 0, 0, 0, 0, 0

    // 01: HARUBENI (mode 29)
    .asciz "HARUBENI"
    .byte 0,0,0,0,0,0,0,0,0,0,0
    .half 8969, 1010, -1787, -735, 10060, -1133, -1238, 2711, 6719
    .half 29, 0, 0, 0, 0

    // 02: KATEN (mode 30)
    .asciz "KATEN"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 9436, -894, -350, 154, 9509, -1471, 442, -821, 8571
    .half 30, 0, 0, 0, 0

    // 03: KYUSHU (mode 31)
    .asciz "KYUSHU"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 8939, -1642, 895, 1247, 5915, 1030, 57, 2165, 5970
    .half 31, 0, 0, 0, 0

    // 04: FUYUNO (mode 32)
    .asciz "FUYUNO"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 5924, 2000, 268, 325, 7046, 821, 401, 2237, 5554
    .half 32, 0, 0, 0, 0

    // 05: SATOBI (mode 28)
    .asciz "SATOBI"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 7198, 1159, -165, 1119, 6130, 943, 810, 1588, 5794
    .half 28, 1, 0, 0, 0

    // 06: FLAT (mode 27)
    .asciz "FLAT"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 8224, 67, -99, 620, 7664, -92, 268, 194, 7730
    .half 27, 1, 0, 0, 0

    // 07: GOLD (mode 33)
    .asciz "GOLD"
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
    .half 7736, 385, 71, -118, 8011, 299, -186, 175, 8203
    .half 33, 1, 0, 0, 0

    // 08: CLASSIC CHROME
    .asciz "CLASSIC CHROME"
    .byte 0,0,0,0,0
    .half 7600, 900, -308, 420, 6950, 822, 320, 1750, 6122
    .half 100, 2, 0, 0, 0

    // 09: VELVIA 50
    .asciz "VELVIA 50"
    .byte 0,0,0,0,0,0,0,0,0,0
    .half 10650, -1420, -1038, -680, 10820, -1948, -900, -820, 9912
    .half 101, 2, 0, 0, 0

    // 10: KODACHROME 64
    .asciz "KODACHROME 64"
    .byte 0,0,0,0,0,0
    .half 9350, -250, -908, 520, 8250, -578, 350, 1450, 6392
    .half 102, 2, 0, 0, 0

    // 11: PORTRA 400
    .asciz "PORTRA 400"
    .byte 0,0,0,0,0,0,0,0,0
    .half 8680, 320, -808, -120, 8620, -308, -180, 920, 7452
    .half 103, 2, 0, 0, 0
