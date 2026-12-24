// Virtual Film Magazine (12-slot Custom Image / Four-Seasons / Film Sim) for PENTAX K-5 IIs 1.07.
// Real-hardware hardened build (Tracks H1-H3):
//   - H1: Full R0..R3 ABI save/restore in filmsim_ccm_hook (0x104F04F8).
//   - H2: Self-driving input poller inside key_is_pressed (0x104B73A2), lazy cold-boot activation,
//         GREEN(0x16)+ERASE(0x26) zero-conflict modal chord (single ERASE in Playback untouched!),
//         and MENU+Power-ON kill-switch so official firmware recovery always bypasses hooks.
//   - H3: 4-byte OSD DMA commit pointer hook at 0x104AF652 (replaces 0x1069D482 inside 0x104AF622),
//         dynamic hardware pitch via lcd_dma_get_osd_pitch (0x1069D5B8 -> 0x400400CC),
//         verified K-5 IIs 8-bpp CLUT indices (0x00/0x7F/0x2E/0xFF/0x14), and transparent box clear.
//
// Memory layout:
//   Code & read-only preset tables : ROM cave 0x107CD800 (inside 204.1 KiB 0xFF run 0x107CCF7E..0x107FFFF7)
//   Mutable state, desc & line_buf : on-chip SRAM 0x6A017800..0x6A0178FF (zero FW refs > 0x6A017000)
//
// SRAM state layout @ 0x6A017800 (STATE_BASE):
//   +0x00 magic        = 0x464C4D31 ("FLM1", zero at cold boot until GREEN+ERASE chord)
//   +0x04 menu_open    (0 = standby, 1 = modal menu active)
//   +0x08 active_id    (0 = NATIVE, 1..11 = film preset index)
//   +0x0C saved_id     (remembered roll for GREEN A/B compare; default 3 = KYUSHU)
//   +0x10 page         (0..2)
//   +0x14 cursor       (0..3 within current page)
//   +0x18 mount_mode   (0 = MUTED carrier slot idx=5, 1 = GLOBAL override)
//   +0x1C prev_keys    (10-bit debounced raw button bitmask)
//   +0x20 last_hw_disp (cached R4 passed to lcd_dma_set_osd_addr)
//   +0x24 last_fb_ptr  (cached R5 passed to lcd_dma_set_osd_addr)
//   +0x28 in_poll      (re-entrancy sentinel: 0x504F4C4C "POLL" when active, else idle)
//   +0x2C needs_clear  (1 after menu close -> clears rows 0..6 to 0x00 transparent)
//   +0x30 live_stride  (cached OSD stride >= 640 during render)
//   +0x34 fb_valid     (0x46425631 "FBV1" once osd_dma_commit has captured real handles)
//   +0x40 virtual_ccm_desc (0x2C bytes copied from Muted descriptor 0xC006CBD4)
//   +0x80 line_buf     (64 bytes scratch buffer for firmware sprintf)
//
// Film table entry stride = 48 (0x30) bytes:
//   +0x00 name[20]   (NUL-terminated ASCII, padded)
//   +0x14 r_style[9] (9 x big-endian signed int16 Q13, row-sum == 8192) = 18 B
//   +0x26 mode_id    (u16)
//   +0x28 group_id   (u16: 0=4-SEASONS, 1=PENTAX EXT, 2=FILM SIM)
//   +0x2A pad[6]     (3 x u16) -> 48 (0x30) bytes total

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

// ---------------- HOOK 1: key_is_pressed (0x104B73A2) ----------------
// Self-driving modal key hook with lazy cold-boot activation & MENU+Power-ON kill-switch:
//   - Re-entrancy guard via in_poll (STATE_BASE + 0x28).
//   - If magic != "FLM1": check MENU(0x07) kill-switch first; activate ONLY on GREEN(0x16)+ERASE(0x26).
//   - Single ERASE(0x26) in Playback/QuickView and single 4WD(0x12) in Standby pass through untouched.
//   - While menu_open==1: swallow UI/nav keys (return 0 so Down never opens Flash!) and escape on SWS/SWR.
filmsim_key_hook:
    ST RP, @-R15
    STM1 (R8,R9,R10)
    MOV R4, R8                  // R8 = key_obj
    MOV R5, R9                  // R9 = key_code
    LDI:32 #0x6A017800, R10     // R10 = STATE_BASE

    // Re-entrancy guard (exact 32-bit sentinel so dirty cold-boot SRAM never deadlocks)
    LDI:8 #0x28, R13
    LD @(R13,R10), R0
    LDI:32 #0x504F4C4C, R1
    CMP R1, R0
    BNE kh_not_reent
    LDI:32 #kh_passthrough, R12
    JMP @R12

kh_not_reent:
    // Verify magic ("FLM1" = 0x464C4D31)
    LD @R10, R0
    LDI:32 #0x464C4D31, R1
    CMP R1, R0
    BEQ kh_active

    // --- Cold-boot / Lazy Activation Path (magic != "FLM1") ---
    LDI:32 #0x504F4C4C, R0
    LDI:8 #0x28, R13
    ST R0, @(R13,R10)           // in_poll = "POLL"

    // Kill-switch: if MENU (0x07) is held (e.g. MENU + Power-ON updater), never activate
    MOV R8, R4
    LDI:8 #0x07, R5
    CALL orig_key_is_pressed
    CMP #0x0, R4
    BNE kh_lazy_bail

    // Activation chord: GREEN (0x16) held AND ERASE (0x26) held
    MOV R8, R4
    LDI:8 #0x16, R5
    CALL orig_key_is_pressed
    CMP #0x0, R4
    BEQ kh_lazy_bail

    MOV R8, R4
    LDI:8 #0x26, R5
    CALL orig_key_is_pressed
    CMP #0x0, R4
    BEQ kh_lazy_bail

    // Initialize SRAM state (preserve +0x20 last_hw_disp & +0x24 last_fb_ptr!)
    LDI:32 #0x464C4D31, R0
    ST R0, @R10                 // magic = "FLM1"
    LDI:8 #0x01, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R10)           // menu_open = 1
    LDI:8 #0x00, R0
    LDI:8 #0x08, R13
    ST R0, @(R13,R10)           // active_id = 0 (NATIVE)
    LDI:8 #0x03, R0
    LDI:8 #0x0C, R13
    ST R0, @(R13,R10)           // saved_id = 3 (KYUSHU for instant GREEN A/B)
    LDI:8 #0x00, R0
    LDI:8 #0x10, R13
    ST R0, @(R13,R10)           // page = 0
    LDI:8 #0x14, R13
    ST R0, @(R13,R10)           // cursor = 0
    LDI:8 #0x18, R13
    ST R0, @(R13,R10)           // mount_mode = 0 (MUTED carrier slot)
    LDI:20 #0x00201, R0         // prev_keys = ERASE(bit0) | GREEN(bit9)
    LDI:8 #0x1C, R13
    ST R0, @(R13,R10)
    LDI:8 #0x00, R0
    LDI:8 #0x2C, R13
    ST R0, @(R13,R10)           // needs_clear = 0

    // Immediately redraw live OSD if fb_ptr has been captured
    LDI:32 #filmsim_refresh_live_osd, R12
    CALL @R12

    LDI:8 #0x00, R0
    LDI:8 #0x28, R13
    ST R0, @(R13,R10)           // in_poll = 0
    LDI:32 #kh_check_swallow, R12
    JMP @R12

kh_lazy_bail:
    LDI:8 #0x00, R0
    LDI:8 #0x28, R13
    ST R0, @(R13,R10)           // in_poll = 0
    LDI:32 #kh_passthrough, R12
    JMP @R12

kh_active:
    // Drive rising-edge state machine directly from firmware UI key polling
    LDI:32 #0x504F4C4C, R0
    LDI:8 #0x28, R13
    ST R0, @(R13,R10)           // in_poll = "POLL"
    MOV R8, R4
    LDI:32 #filmsim_poll_input, R12
    CALL @R12
    LDI:8 #0x00, R0
    LDI:8 #0x28, R13
    ST R0, @(R13,R10)           // in_poll = 0

    // Read raw pressed state of the queried key_code
    MOV R8, R4
    MOV R9, R5
    CALL orig_key_is_pressed
    MOV R4, R0                  // R0 = raw pressed (0 or 1)

    // Check menu_open (STATE_BASE + 0x04)
    LDI:8 #0x04, R13
    LD @(R13,R10), R1
    CMP #0x0, R1
    BEQ kh_closed

    // menu_open == 1: instant shutter escape on SWS (0x00) or SWR (0x01)
    CMP #0x00, R9
    BEQ kh_shutter
    CMP #0x01, R9
    BEQ kh_shutter
    BRA kh_check_swallow

kh_shutter:
    CMP #0x0, R0
    BEQ kh_ret_raw
    // Close menu immediately, mark transparent clear, refresh live OSD, pass through 1
    LDI:8 #0x00, R2
    LDI:8 #0x04, R13
    ST R2, @(R13,R10)           // menu_open = 0
    LDI:8 #0x01, R2
    LDI:8 #0x2C, R13
    ST R2, @(R13,R10)           // needs_clear = 1
    LDI:32 #filmsim_refresh_live_osd, R12
    CALL @R12
    LDI:8 #0x01, R4
    BRA kh_done

kh_check_swallow:
    // Swallow all keys owned by the FilmSim modal UI
    CMP #0x06, R9               // 4WOK
    BEQ kh_swallow
    CMP #0x07, R9               // MENU
    BEQ kh_swallow
    CMP #0x09, R9               // INFO
    BEQ kh_swallow
    LDI:8 #0x11, R12            // 4WU
    CMP R12, R9
    BEQ kh_swallow
    LDI:8 #0x12, R12            // 4WD (Down - native Flash!)
    CMP R12, R9
    BEQ kh_swallow
    LDI:8 #0x13, R12            // 4WR
    CMP R12, R9
    BEQ kh_swallow
    LDI:8 #0x14, R12            // 4WL
    CMP R12, R9
    BEQ kh_swallow
    LDI:8 #0x16, R12            // GREEN
    CMP R12, R9
    BEQ kh_swallow
    LDI:8 #0x26, R12            // ERASE
    CMP R12, R9
    BEQ kh_swallow
    LDI:8 #0x2A, R12            // FDL
    CMP R12, R9
    BEQ kh_swallow
    LDI:8 #0x2B, R12            // RDL
    CMP R12, R9
    BEQ kh_swallow
    BRA kh_ret_raw

kh_closed:
    // Prevent leaking ERASE if GREEN is still held right after closing via chord
    LDI:8 #0x26, R12
    CMP R12, R9
    BNE kh_ret_raw
    LDI:8 #0x1C, R13
    LD @(R13,R10), R1           // prev_keys
    LDI:20 #0x00200, R12        // GREEN bit (bit 9)
    AND R12, R1
    CMP #0x0, R1
    BNE kh_swallow

kh_ret_raw:
    MOV R0, R4
    BRA kh_done

kh_swallow:
    LDI:8 #0x00, R4
    BRA kh_done

kh_passthrough:
    MOV R8, R4
    MOV R9, R5
    CALL orig_key_is_pressed

kh_done:
    LDM1 (R8,R9,R10)
    LD @R15+, RP
    RET

// ---------------- HOOK 2: custom_image_get_ccm_desc (0x104F04F8) ----------------
// Track H1: preserves R0..R3 (stock leaf only clobbers R4/R12/R13) and never alters R5.
// Returns virtual SRAM descriptor (0x6A017840) when active_id != 0 AND
// (mount_mode == GLOBAL || mode_idx == 5 [Muted carrier slot]).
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

    // R1 = active_id
    LDI:8 #0x08, R13
    LD @(R13,R0), R1
    CMP #0x0, R1
    BEQ ccm_orig

    // Check mount_mode == GLOBAL (1) OR mode_idx (R5) == 5 (Muted)
    LDI:8 #0x18, R13
    LD @(R13,R0), R12
    CMP #0x1, R12
    BEQ ccm_apply
    CMP #0x5, R5
    BNE ccm_orig

ccm_apply:
    // Guard active_id <= 11
    CMP #0x0C, R1
    BNC ccm_orig

    // Build virtual descriptor at 0x6A017840 (11 words = 44 bytes from Muted 0xC006CBD4)
    LDI:32 #0xC006CBD4, R2      // stock Muted descriptor
    LDI:32 #0x6A017840, R4      // virtual_ccm_desc
    LDI:8 #0x28, R13            // copy 0x28, 0x24, ..., 0x00
ccm_copy_lp:
    LD @(R13,R2), R12
    ST R12, @(R13,R4)
    CMP #0x0, R13
    BEQ ccm_patch_ptrs
    ADDN2 #-4, R13
    BRA ccm_copy_lp

ccm_patch_ptrs:
    // +0x00 = M[0] base matrix (0x107AE890)
    LDI:32 #0x107AE890, R12
    ST R12, @R4
    // Compute entry ptr = film_table + active_id * 48 (48 = 32 + 16)
    MOV R1, R2
    LSL #5, R1                  // active_id * 32
    LSL #4, R2                  // active_id * 16
    ADDN R2, R1                 // active_id * 48
    LDI:32 #film_table, R12
    ADDN R1, R12
    LDI:8 #0x14, R13            // offset to r_style[9]
    ADDN R13, R12
    LDI:8 #0x04, R13
    ST R12, @(R13,R4)           // virtual_ccm_desc->r_style = &entry.r_style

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
    // Replay original 0x104F04F8: CMP #0x9,R5; BNC 0x104F0548; LDI:32 #0x10789160,R13; JMP 0x104F0502
    CMP #0x9, R5
    BNC ccm_orig_nat
    LDI:32 #0x10789160, R13
    LDI:32 #0x104F0502, R12
    JMP @R12
ccm_orig_nat:
    LDI:32 #0x104F0548, R12
    JMP @R12

// ---------------- HOOK 3: filmsim_osd_commit_hook (4-byte ptr @ 0x104AF652) ----------------
// Replaces the LDI:32 immediate operand 0x1069D482 inside osd_dma_commit (0x104AF622).
// Entry: R4 = hw_disp, R5 = fb_ptr.
// Captures live (hw_disp, fb_ptr), renders overlay or clears transparent box, then tail-jumps to 0x1069D482.
filmsim_osd_commit_hook:
    ST RP, @-R15
    STM1 (R8,R9,R10)
    MOV R4, R8                  // R8 = hw_disp
    MOV R5, R9                  // R9 = fb_ptr
    LDI:32 #0x6A017800, R10     // R10 = STATE_BASE

    // Always capture live OSD DMA handles for static-screen refreshes
    LDI:8 #0x20, R13
    ST R8, @(R13,R10)           // last_hw_disp
    LDI:8 #0x24, R13
    ST R9, @(R13,R10)           // last_fb_ptr
    LDI:32 #0x46425631, R0      // "FBV1" sentinel marks captured handles valid
    LDI:8 #0x34, R13
    ST R0, @(R13,R10)

    // Fast-path when not activated yet
    LD @R10, R0
    LDI:32 #0x464C4D31, R1
    CMP R1, R0
    BNE oc_commit

    // If fb_ptr == 0, never write memory
    CMP #0x0, R9
    BEQ oc_commit

    // menu_open == 1 -> render full modal menu
    LDI:8 #0x04, R13
    LD @(R13,R10), R0
    CMP #0x0, R0
    BEQ oc_chk_clear
    MOV R9, R4
    LDI:32 #filmsim_render_osd, R12
    CALL @R12
    BRA oc_commit

oc_chk_clear:
    // needs_clear == 1 -> wipe rows 0..6 back to 0x00 (transparent)
    LDI:8 #0x2C, R13
    LD @(R13,R10), R0
    CMP #0x0, R0
    BEQ oc_chk_badge
    LDI:8 #0x00, R0
    ST R0, @(R13,R10)           // needs_clear = 0
    MOV R9, R4
    LDI:32 #filmsim_clear_osd_box, R12
    CALL @R12

oc_chk_badge:
    // If active_id != 0, draw compact standby badge
    LDI:8 #0x08, R13
    LD @(R13,R10), R0
    CMP #0x0, R0
    BEQ oc_commit
    MOV R9, R4
    LDI:32 #filmsim_render_osd, R12
    CALL @R12

oc_commit:
    MOV R8, R4                  // restore R4 = hw_disp
    MOV R9, R5                  // restore R5 = fb_ptr
    LDM1 (R8,R9,R10)
    LD @R15+, RP
    LDI:32 #lcd_dma_set_osd_addr, R12
    JMP @R12

// Helper: refresh live OSD immediately if handles were captured ("FBV1") and last_fb_ptr != 0
filmsim_refresh_live_osd:
    ST RP, @-R15
    LDI:32 #0x6A017800, R1
    LDI:8 #0x34, R13
    LD @(R13,R1), R0
    LDI:32 #0x46425631, R2      // "FBV1"
    CMP R2, R0
    BNE rlo_done
    LDI:8 #0x24, R13
    LD @(R13,R1), R5            // last_fb_ptr
    CMP #0x0, R5
    BEQ rlo_done
    LDI:8 #0x20, R13
    LD @(R13,R1), R4            // last_hw_disp
    LDI:32 #filmsim_osd_commit_hook, R12
    CALL @R12
rlo_done:
    LD @R15+, RP
    RET

// Helper: query live OSD stride from lcd_dma_get_osd_pitch (0x1069D5B8 -> 0x400400CC).
// Falls back to 640 if hardware pitch reads < 640 (e.g. uninitialized emulator MMIO).
get_live_osd_stride:
    ST RP, @-R15
    LDI:32 #lcd_dma_get_osd_pitch, R12
    CALL @R12
    LDI:20 #0x00280, R12        // 640
    CMP R12, R4
    BGE glos_ok
    MOV R12, R4
glos_ok:
    LD @R15+, RP
    RET

// Helper: clear rows 0..6 (336 lines x 640 B = 160 words/line) to 0x00 (transparent)
filmsim_clear_osd_box:
    ST RP, @-R15
    STM1 (R8,R9)
    MOV R4, R8                  // R8 = fb_ptr
    CALL get_live_osd_stride
    MOV R4, R9                  // R9 = live stride
    LDI:8 #0x00, R0             // transparent pixel byte (x4)
    LDI:20 #0x00150, R3         // 336 scanlines (7 * 48)
clb_row:
    LDI:20 #0x000A0, R12        // 160 words (640 bytes)
    LDI:8 #0x00, R13
clb_col:
    ST R0, @(R13,R8)
    ADDN #4, R13
    ADDN2 #-1, R12
    CMP #0x0, R12
    BNE clb_col
    ADDN R9, R8                 // next scanline using live stride
    ADDN2 #-1, R3
    CMP #0x0, R3
    BNE clb_row
    LDM1 (R8,R9)
    LD @R15+, RP
    RET

// ---------------- Input Poller: filmsim_poll_input(R4 = key_obj) ----------------
// Samples raw buttons via orig_key_is_pressed, computes rising edges against prev_keys,
// and drives the modal state machine with GREEN+ERASE chord activation and live redraw.
filmsim_poll_input:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    MOV R4, R8                  // R8 = key_obj
    LDI:32 #0x6A017800, R9      // R9 = STATE_BASE

    // Build current raw bitmask in R10:
    //   bit 0: ERASE(0x26), bit 1: SWS(0x00), bit 2: 4WU(0x11), bit 3: 4WD(0x12),
    //   bit 4: 4WL(0x14),   bit 5: 4WR(0x13), bit 6: OK(0x06),  bit 7: MENU(0x07),
    //   bit 8: INFO(0x09),  bit 9: GREEN(0x16)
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
    LD @(R13,R9), R0            // prev
    ST R10, @(R13,R9)           // store curr as new prev
    LDI:32 #0xFFFFFFFF, R1
    EOR R1, R0                  // ~prev
    AND R10, R0
    MOV R0, R11                 // R11 = rising edge mask

    // Fast exit when no new rising edge
    CMP #0x0, R11
    BNE pi_has_edge
    LDI:32 #pi_exit, R12
    JMP @R12

pi_has_edge:
    // Check menu_open (STATE_BASE + 0x04)
    LDI:8 #0x04, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BNE pi_menu_open

    // --- menu_open == 0: re-open ONLY on GREEN held + ERASE rising + MENU not held ---
    MOV R10, R0
    LDI:8 #0x80, R1             // MENU bit (bit 7)
    AND R1, R0
    CMP #0x0, R0
    BNE pi_closed_exit
    MOV R10, R0
    LDI:20 #0x00200, R1         // GREEN held (bit 9)
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_closed_exit
    MOV R11, R0
    LDI:8 #0x01, R1             // ERASE rising (bit 0)
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_closed_exit

    // Open modal menu
    LDI:8 #0x01, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R9)            // menu_open = 1
    LDI:8 #0x00, R0
    LDI:8 #0x2C, R13
    ST R0, @(R13,R9)            // needs_clear = 0
    LDI:32 #pi_redraw_exit, R12
    JMP @R12

pi_closed_exit:
    LDI:32 #pi_exit, R12
    JMP @R12

pi_menu_open:
    // --- menu_open == 1 ---
    // bit 1 (SWS), bit 0 (ERASE), bit 6 (OK), bit 7 (MENU) close menu & clear box
    MOV R11, R0
    LDI:8 #0xC3, R1             // 0x80 | 0x40 | 0x02 | 0x01
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_info
    LDI:8 #0x00, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R9)            // menu_open = 0
    LDI:8 #0x01, R0
    LDI:8 #0x2C, R13
    ST R0, @(R13,R9)            // needs_clear = 1
    LDI:32 #pi_redraw_exit, R12
    JMP @R12

pi_chk_info:
    // bit 8 (0x100): INFO toggles mount_mode (MUTED <-> GLOBAL)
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
    // bit 9 (0x200): GREEN toggles A/B compare with NATIVE (0)
    MOV R11, R0
    LDI:20 #0x00200, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_down
    LDI:8 #0x08, R13
    LD @(R13,R9), R0            // active_id
    CMP #0x0, R0
    BEQ pi_ab_restore
    LDI:8 #0x0C, R13
    ST R0, @(R13,R9)            // saved_id = active_id
    LDI:8 #0x00, R0
    LDI:8 #0x08, R13
    ST R0, @(R13,R9)            // active_id = 0
    LDI:32 #pi_redraw_exit, R12
    JMP @R12
pi_ab_restore:
    LDI:8 #0x0C, R13
    LD @(R13,R9), R0            // saved_id
    LDI:8 #0x08, R13
    ST R0, @(R13,R9)            // active_id = saved_id
    LDI:32 #pi_sync_pos, R12
    JMP @R12

pi_chk_down:
    // bit 3 (0x08): 4WD increments active_id (0..11 wrap)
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
    // bit 2 (0x04): 4WU decrements active_id (0..11 wrap)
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
    // bit 5 (0x20): 4WR next page (0->1->2->0), selects first item on page
    MOV R11, R0
    LDI:8 #0x20, R1
    AND R1, R0
    CMP #0x0, R0
    BEQ pi_chk_left
    LDI:8 #0x10, R13
    LD @(R13,R9), R0            // page
    ADDN #1, R0
    CMP #0x03, R0
    BLT pi_set_page
    LDI:8 #0x00, R0
    BRA pi_set_page

pi_chk_left:
    // bit 4 (0x10): 4WL prev page (0->2->1->0), selects first item on page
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
    ST R1, @(R13,R9)            // cursor = 0
    LSL #2, R0                  // active_id = page * 4
    LDI:8 #0x08, R13
    ST R0, @(R13,R9)
    BRA pi_redraw_exit

pi_store_id:
    LDI:8 #0x08, R13
    ST R0, @(R13,R9)
pi_sync_pos:
    // page = active_id >> 2, cursor = active_id & 3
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

// Helper: pi_bit(R8=key_obj, R5=key_code, R6=bit_pos) -> sets bit in R10 if pressed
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
// Uses real firmware sprintf (0x106EEA1A), osd_draw_string (0x1048354A),
// live pitch (0x1069D5B8 -> 0x400400CC), and real K-5 IIs 8-bpp CLUT indices:
//   0x00 = transparent, 0x7F = translucent dark OSD bg, 0x2E = dark title bar,
//   0xFF = crisp white text, 0x14 = highlight yellow text.
filmsim_render_osd:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    ADDSP #-0x018
    MOV R4, R8                  // R8 = fb_ptr
    LDI:32 #0x6A017800, R9      // R9 = STATE_BASE

    // Cache live OSD stride once per frame at STATE_BASE + 0x30
    CALL get_live_osd_stride
    LDI:8 #0x30, R13
    ST R4, @(R13,R9)

    // Check menu_open
    LDI:8 #0x04, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BNE ro_draw_menu

    // Standby badge if active_id != 0
    LDI:8 #0x08, R13
    LD @(R13,R9), R4
    CMP #0x0, R4
    BEQ ro_done_jmp
    CALL entry_name_ptr
    MOV R4, R6
    LDI:32 #0x6A017880, R4
    LDI:32 #fmt_badge, R5
    LDI:32 #sprintf, R12
    CALL @R12
    LDI:32 #0x6A017880, R5
    LDI:8 #0x00, R6
    LDI:8 #0x00, R7
    LDI:8 #0x14, R0             // yellow fg
    LDI:8 #0x7F, R1             // translucent dark bg
    CALL ro_draw_str
ro_done_jmp:
    LDI:32 #ro_exit, R12
    JMP @R12

ro_draw_menu:
    // Row 0: Title "FILMSIM %d/3 [%s]" (fg=0x14 yellow, bg=0x2E dark header)
    LDI:8 #0x10, R13
    LD @(R13,R9), R10           // R10 = page (0..2)
    MOV R10, R6
    ADDN #1, R6                 // 1-based page
    LDI:32 #page_titles, R1
    MOV R10, R2
    LSL #2, R2
    MOV R2, R13
    LD @(R13,R1), R7            // page title string
    LDI:32 #0x6A017880, R4
    LDI:32 #fmt_title, R5
    LDI:32 #sprintf, R12
    CALL @R12
    LDI:32 #0x6A017880, R5
    LDI:8 #0x00, R6
    LDI:8 #0x00, R7
    LDI:8 #0x14, R0             // yellow fg
    LDI:8 #0x2E, R1             // dark header bg
    CALL ro_draw_str

    // Row 1: Status "%-6s > %-14.14s" (fg=0xFF white, bg=0x7F dark OSD)
    LDI:8 #0x18, R13
    LD @(R13,R9), R0            // mount_mode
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
    MOV R4, R7                  // active name
    LDI:32 #0x6A017880, R4
    LDI:32 #fmt_status, R5
    LDI:32 #sprintf, R12
    CALL @R12
    LDI:32 #0x6A017880, R5
    LDI:8 #0x00, R6
    LDI:8 #0x01, R7
    LDI:8 #0xFF, R0             // white fg
    LDI:8 #0x7F, R1             // translucent dark bg
    CALL ro_draw_str

    // Rows 2..5: 4 items for current page
    LDI:8 #0x00, R11            // slot i = 0..3
ro_item_lp:
    MOV R10, R4
    LSL #2, R4
    ADDN R11, R4                // id = page * 4 + i
    MOV R4, R6                  // id
    LDI:8 #0x14, R13
    LD @(R13,R9), R0            // cursor
    CMP R11, R0
    BEQ ro_cur_gt
    LDI:8 #0x20, R5             // ' '
    BRA ro_chk_act
ro_cur_gt:
    LDI:8 #0x3E, R5             // '>'
ro_chk_act:
    LDI:8 #0x08, R13
    LD @(R13,R9), R0            // active_id
    CMP R4, R0
    BEQ ro_act_star
    LDI:8 #0x20, R2             // ' '
    BRA ro_fmt_item
ro_act_star:
    LDI:8 #0x2A, R2             // '*'
ro_fmt_item:
    MOV R5, R0                  // save prefix
    MOV R2, R1                  // save star
    MOV R6, R4                  // id
    CALL entry_name_ptr
    MOV R4, R7                  // name ptr
    LDI:32 #0x6A017880, R4      // dst
    LDI:32 #fmt_item, R5        // "%c%02d %-14s %c"
    ST R7, @R15                 // arg 4 = name ptr
    ST R1, @(R15,0x04)          // arg 5 = star char
    MOV R6, R7                  // arg 3 = id
    MOV R0, R6                  // arg 2 = prefix ('>' or ' ')
    LDI:32 #sprintf, R12
    CALL @R12

    LDI:32 #0x6A017880, R5
    LDI:8 #0x00, R6
    MOV R11, R7
    ADDN #2, R7                 // row = 2 + i
    LDI:8 #0x14, R13
    LD @(R13,R9), R0
    CMP R11, R0
    BNE ro_row_norm
    LDI:8 #0x14, R0             // yellow highlight fg
    LDI:8 #0x7F, R1             // translucent dark bg
    BRA ro_row_go
ro_row_norm:
    LDI:8 #0xFF, R0             // white fg
    LDI:8 #0x7F, R1             // translucent dark bg
ro_row_go:
    CALL ro_draw_str
    ADDN #1, R11
    CMP #0x04, R11
    BNE ro_item_lp

    // Row 6: Footer hint (fg=0xFF white, bg=0x7F dark OSD)
    LDI:32 #str_footer, R5
    LDI:8 #0x00, R6
    LDI:8 #0x06, R7
    LDI:8 #0xFF, R0
    LDI:8 #0x7F, R1
    CALL ro_draw_str

ro_exit:
    LDI:8 #0x00, R4
    ADDSP #0x018
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// Helper: R4 = id (0..11) -> returns R4 = &film_table[id].name
entry_name_ptr:
    MOV R4, R12
    LSL #5, R4                  // id * 32
    LSL #4, R12                 // id * 16
    ADDN R12, R4                // id * 48
    LDI:32 #film_table, R12
    ADDN R12, R4
    RET

// Helper: calls firmware osd_draw_string(ctx=0xC004CF2C, str=R5, x=R6, y=R7)
// Uses R8=fb_ptr, R9=STATE_BASE (live_stride at +0x30), fg=R0, bg=R1.
ro_draw_str:
    ST RP, @-R15
    ADDSP #-0x018
    ST R8, @R15
    LDI:8 #0x30, R13
    LD @(R13,R9), R2            // live_stride (>= 640)
    LDI:8 #0x06, R13
    STH R2, @(R13,R15)
    LDI:20 #0x01E0, R2          // height = 480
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

fmt_title:  .asciz "FILMSIM %d/3 [%-10s]"
fmt_status: .asciz "%-6s > %-14.14s"
fmt_item:   .asciz "%c%02d %-14s %c"
fmt_badge:  .asciz "[FILM:%s]"
str_muted:  .asciz "MUTED"
str_global: .asciz "GLOBAL"
str_footer: .asciz "UD:SEL LR:PG INF:MNT GR:0"

// 12 entries x 48 bytes (name[20] + 9 x be i16 Q13 + mode_id(u16) + group_id(u16) + pad[6])
.align 4
film_table:
    // 00: NATIVE (identity)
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
