// Video Enhancement Suite (`mods/video`) for PENTAX K-5 IIs 1.07.
// Occupies FR80 ROM cave 0x107CF000..0x107D1FFF (code & tables) + 0x107D2800..0x107D37FF (Flat-Log 4K LUT)
// and SRAM 0x6A017100..0x6A0171FF reserved below pool 8 by mods/common.py.
// Zero byte overlap with mandatory `mods/bugfix` (0x107D2000..0x107D27FF) and
// optional `mods/filmsim` (0x107CD800..0x107CEFFF, SRAM 0x6A017000..0x6A0170FF).
//
// SRAM state layout @ 0x6A017100 (VID_STATE):
//   +0x00 magic               = 0x56494431 ("VID1")
//   +0x04 vid_mode            (0=Stock Menu, 1=16:9 24p HQ 1920x1080,
//                              2=3x3 OpenGate 1616x1072@24p, 3=2.39:1 Wide 2176x912@24p)
//   +0x08 exp_mode            (0=Auto P, 1=Fixed Av, 2=Cinema TAv 180d+AutoISO, 3=Manual M)
//   +0x0C tv_idx              (0=AUTO, 1=180d Sync, 2..19=manual 1/24..1/4000s)
//   +0x10 iso_idx             (0=AUTO, 1..15=manual ISO 100..12800)
//   +0x14 ael_frozen          (0=live, 1=AE-L locked)
//   +0x18 frozen_exp_us       (locked shutter integration time in microseconds)
//   +0x1C frozen_g_q13        (locked total gain in Q13: 0x2000=ISO100 .. 0x100000=ISO12800)
//   +0x20 gamma_mode          (0=Standard, 1=Shadow-Lift 0x107B4EF2, 2=Flat-Log 0x107D2800)
//   +0x24 mic_mode            (0=Auto AGC, 1=0dB, 2=+6dB, 3=+12dB, 4=+20dB, 5=+30dB manual PGA + boost)
//   +0x28 auto_4gb            (1=seamless 4 GiB auto-continue ON, 0=OFF)
//   +0x2C clean_hdmi          (0=HDMI OSD ON, 1=Clean HDMI 0x400408C0=0x8000)
//   +0x30 s117_magic          (0x53313137 "S117" strictly while Screen 0x0117 is active)
//   +0x34 s117_this           (Screen 0x0117 instance pointer)
//   +0x38 page2_open          (0=Movie 1/2 stock widgets, 1=Movie 2/2 enhanced page)
//   +0x3C cursor_row          (0..6 cursor index on Movie 2/2)
//   +0x40 tune_axis           (0=none, 1=ISO live dial tuning, 2=Tv live dial tuning in -MV)
//   +0x44 seg_count           (count of 4 GiB seamless rollovers)
//   +0x48 rollover_pending    (2=closing 4 GiB segment, 1=inject SWR start on next UI poll, 0=idle)
//   +0x4C last_ae_exp_us      (latest LiveViewAeSolver target shutter in us)
//   +0x50 last_applied_exp_us (latest committed shutter in us)
//   +0x54 last_applied_g_q13  (latest committed ISO gain in Q13)
//   +0x58 last_hw_disp        (cached R4 from lcd_dma_set_osd_addr)
//   +0x5C last_fb_ptr         (cached R5 OSD framebuffer pointer)
//   +0x60 fb_valid            (0x56464231 "VFB1" once OSD framebuffer captured)
//   +0x64 live_pitch          (OSD pitch in bytes >= live_w)
//   +0x68 live_wh             ((live_w << 16) | live_h)
//   +0x6C in_poll             (0x56504F4C "VPOL" re-entrancy sentinel)
//   +0x70 prev_keys           (debounced raw key bitmask)
//   +0x74 swallow_mask        (held modal exit keys mask)
//   +0x78 swallow_grace       (1-tick grace mask for same-tick key_is_falling)
//   +0x7C in_osd              (re-entrancy guard for OSD drawing)
//   +0x80 line_buf            (64-byte scratch buffer for sprintf: 0x80..0xBF)
//   +0xC0 diag_rec_active     (DIAG opt-in only: 1 while recording, 0 stopped/frozen)
//   +0xC4 diag_vsync_rec      (DIAG opt-in only: VSYNC count while diag_rec_active == 1)
//   +0xC8 diag_enc_rec        (DIAG opt-in only: HW resize/enc frame count while recording)

.org 0x107CF000

// ============================================================================
// Core Helpers: Hardware 32-bit Unsigned Division & Cold-Boot Safe State Init
// ============================================================================

// udiv32(R4 = numerator, R5 = denominator) -> R4 = quotient (0 if den == 0).
// Clobbers only R4 and MDL; preserves R0..R3, R5..R13.
udiv32:
    CMP #0x0, R5
    BEQ udiv_zero
    .half 0xB354                // MOV R4, MDL
    .half 0x9755                // DIV0U R5
udiv32_steps:                   // D0=D1=0, MDH:MDL / R5, requires MDH < R5
    .half 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765
    .half 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765
    .half 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765
    .half 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765, 0x9765
    MOV MDL, R4
    RET
udiv_zero:
    LDI:8 #0x00, R4
    RET

// ============================================================================
// Screen 0x0117 Vtable Hooks: onShow (0x107592F4) & onHide (0x107592FC)
// Real Screen 0x0117 primary vtable is 0x10759280 (ctor @ 0x104083FA):
//   +0x74 (0x107592F4) -> 0x104084A6 (onShow)
//   +0x7C (0x107592FC) -> 0x1022FF60 (UiHostClient::onHide)
// ============================================================================

video_s117_enter_hook:
    ST RP, @-R15
    ST R8, @-R15
    MOV R4, R8
    LDI:32 #0x104084A6, R12     // stock Screen 0x0117::onShow(this, ctx)
    CALL @R12
    LDI:32 #video_get_state, R12
    CALL @R12
    LDI:8 #0x34, R13
    ST R8, @(R13,R4)            // s117_this = R8
    LDI:32 #0x53313137, R0      // "S117"
    LDI:8 #0x30, R13
    ST R0, @(R13,R4)            // s117_magic = "S117"
    LDI:8 #0x00, R0
    LDI:8 #0x38, R13
    ST R0, @(R13,R4)            // start on Movie 1/2
    LDI:8 #0x40, R13
    ST R0, @(R13,R4)            // clear -MV tune_axis
    LDI:8 #0x70, R13
    ST R0, @(R13,R4)            // clear prev_keys
    LDI:8 #0x74, R13
    ST R0, @(R13,R4)            // clear swallow_mask
    LDI:8 #0x78, R13
    ST R0, @(R13,R4)            // clear swallow_grace
    // Initial onShow draw preempts before "S117" is stamped; refresh OSD immediately so
    // the top-right "[2/2:...]" hint badge appears on the very first frame of Movie 1/2.
    LDI:32 #video_refresh_live_osd, R12
    CALL @R12
    LD @R15+, R8
    LD @R15+, RP
    RET

video_s117_exit_hook:
    LDI:32 #0x6A017100, R1
    LDI:8 #0x00, R0
    LDI:8 #0x30, R13
    ST R0, @(R13,R1)            // s117_magic = 0
    LDI:8 #0x34, R13
    ST R0, @(R13,R1)            // s117_this = 0
    LD @R1, R12
    LDI:32 #0x56494431, R13
    CMP R13, R12
    BNE s117x_tail
    LDI:8 #0x38, R13
    ST R0, @(R13,R1)            // page2_open = 0
    LDI:8 #0x70, R13
    ST R0, @(R13,R1)            // prev_keys = 0
    LDI:8 #0x74, R13
    ST R0, @(R13,R1)            // swallow_mask = 0
    LDI:8 #0x78, R13
    ST R0, @(R13,R1)            // swallow_grace = 0
s117x_tail:
    LDI:32 #0x1022FF60, R12     // stock UiHostClient::onHide (vtable +0x7C)
    JMP @R12

// ============================================================================
// Three custom 24p modes: sensor, resizer, JPEG crop, bitrate and OpenDML AVI
// ============================================================================

// Helper: video_peek_state() -> R4 = 0x6A017100 iff initialized ("VID1"), else 0 (strictly READ-ONLY!).
// Preserves R1..R3, R5..R11.
video_peek_state:
    LDI:32 #0x6A017100, R4
    LD @R4, R0
    LDI:32 #0x56494431, R12     // "VID1"
    CMP R12, R0
    BNE vps_uninit
    RET
vps_uninit:
    LDI:8 #0x00, R4
    RET

// Helper: get_active_vid_mode() -> R4 = vid_mode (1..3) iff initialized & 1..3, else 0 (strictly READ-ONLY!).
// Preserves R1..R3, R5..R11.
get_active_vid_mode:
    LDI:32 #0x6A017100, R4
    LD @R4, R0
    LDI:32 #0x56494431, R12     // "VID1"
    CMP R12, R0
    BNE gavm_zero
    LDI:8 #0x04, R13
    LD @(R13,R4), R4
    CMP #0x1, R4
    BLT gavm_zero
    CMP #0x3, R4
    BGT gavm_zero
    RET
gavm_zero:
    LDI:8 #0x00, R4
    RET

// Hook @ 0x10552664 (lv_cis_config_lookup): replaces 1781 8fc0 8b48 a806
// Entry: R4=lv_obj, R5=still_lv_sel, R6=is_movie, R7=zoom_mag
video_cis_lookup_hook:
    ST RP, @-R15
    STM1 (R8,R9)
    MOV R4, R8
    CMP #0x0, R6
    BEQ vcl_stock_lv            // R6 == 0 is Still LiveView -> 100% untouched!
    MOV R7, R9
    CALL get_active_vid_mode
    CMP #0x0, R4
    BEQ vcl_stock_mv
    LDI:32 #tbl_mode_lv_id, R12
    LSL #2, R4
    MOV R4, R13
    LD @(R13,R12), R8           // R8 = 0x10 (Mode 1/3), 0x02 (Mode 2)
    LDI:32 #0x105526D4, R12     // proceed through SYSPARAM override check & return R8
    JMP @R12
vcl_stock_lv:
    MOV R7, R9
    LDI:32 #0x105526B6, R12
    JMP @R12
vcl_stock_mv:
    MOV R8, R4                  // restore lv_obj (stock 0x10552670 passes R4 to 0x104F42C4)
    LDI:32 #0x10552670, R12
    JMP @R12

// Hook @ 0x10697396 (cis_driver_set_lv_mode): replaces 1781 a1f5 c12c aac5
// Maps Mode 2 (LV 0x02 -> CIS 0x09 = Row 1 24.00 fps).
video_set_lv_mode_hook:
    ST RP, @-R15
    ST R4, @-R15
    ST R5, @-R15
    CALL get_active_vid_mode
    MOV R4, R0
    LD @R15+, R5
    LD @R15+, R4
    CMP #0x2, R0
    BNE vslm_stock
    CMP #0x2, R5
    BNE vslm_stock
    LDI:8 #0x09, R5             // CIS 0x09 -> TimingMgr Row 1 (24.00 fps, full 3:2 1620x1072)
    LDI:32 #0x106973EA, R12
    JMP @R12
vslm_stock:
    ADDN2 #-1, R5
    LDI:8 #0x12, R12
    CMP R12, R5
    LDI:32 #0x1069739E, R12
    JMP @R12

// LV 0x10 (Slot 6 2432x912) 16:9 LiveView Framing Hooks (disjoint from bugfix W3B-B1):
// 1) 0x1054AF8A (replaces 8b10 b430 a050 b350). NOTE: bugfix cave_w3b_b1_af24 clobbers R12 with its
//    jump target, so reload lv_mode from *(lv_obj=R4 + 0x3770) (R0/R1/R4/R5 preserved).
video_lv10_16_9_af8a:
    LDI:20 #0x03770, R13
    LD @(R13,R4), R12
    LDI:8 #0x10, R13
    CMP R13, R12
    BEQ v16_af30
    MOV R1, R0
    LSL #3, R0
    ADDN #0x5, R0
    .half 0xB350                // MOV R0, MDL
    LDI:32 #0x1054AF92, R12
    JMP @R12
v16_af30:
    LDI:32 #0x1054AF30, R12
    JMP @R12

// 2) 0x1054AFFA (replaces 004c a8dc e203 004c; R13=0x3770, R4=lv_obj)
video_lv10_16_9_affa:
    LD @(R13,R4), R12
    ST R0, @-R15
    LDI:8 #0x10, R0
    CMP R0, R12
    LD @R15+, R0
    BEQ v16_aff4
    CMP #0xD, R12
    BEQ v16_b006
    LDI:32 #0x1054B002, R12
    JMP @R12
v16_aff4:
    LDI:32 #0x1054AFF4, R12
    JMP @R12
v16_b006:
    LDI:32 #0x1054B006, R12
    JMP @R12

// 3) 0x1055528C (replaces c10d 0161 c12d 0160; R8 = lv_obj). bugfix cave_w3b_b1_5278 clobbers R12,
//    so reload lv_mode from *(R8 + 0x3770). R4==0 means "not already 16:9".
video_lv10_16_9_528c:
    CMP #0x0, R4
    BNE v16_528c_cont
    LDI:20 #0x03770, R13
    LD @(R13,R8), R12
    LDI:8 #0x10, R13
    CMP R13, R12
    BNE v16_528c_cont
    LDI:20 #0x00195, R3
    LDI:8 #0x25, R4
v16_528c_cont:
    LDI:8 #0x10, R13
    LDUH @(R13,R6), R1
    LDI:8 #0x12, R13
    LDUH @(R13,R6), R0
    LDI:32 #0x10555294, R12
    JMP @R12

// Hook @ 0x105525C0 (lv_get_movie_out_width): replaces 10B (a845 e50c 9f8d 1079 0118)
video_out_width_hook:
    ST RP, @-R15
    ST R5, @-R15
    CALL get_active_vid_mode
    LD @R15+, R5
    CMP #0x0, R4
    BEQ vow_stock
    LDI:32 #tbl_mode_out_w, R12
    LSL #2, R4
    MOV R4, R13
    LD @(R13,R12), R4
    LD @R15+, RP
    RET
vow_stock:
    LD @R15+, RP
    CMP #0x4, R5
    BNC vow_bnc
    LDI:32 #0x10790118, R13
    LDI:32 #0x105525CA, R12
    JMP @R12
vow_bnc:
    LDI:32 #0x105525DC, R12
    JMP @R12

// Hook @ 0x105525E2 (lv_get_movie_out_height -> MCU-aligned buffer height): replaces 10B
video_out_height_hook:
    ST RP, @-R15
    ST R5, @-R15
    CALL get_active_vid_mode
    LD @R15+, R5
    CMP #0x0, R4
    BEQ voh_stock
    LDI:32 #tbl_mode_buf_h, R12
    LSL #2, R4
    MOV R4, R13
    LD @(R13,R12), R4
    LD @R15+, RP
    RET
voh_stock:
    LD @R15+, RP
    CMP #0x4, R5
    BNC voh_bnc
    LDI:32 #0x10790128, R13
    LDI:32 #0x105525EC, R12
    JMP @R12
voh_bnc:
    LDI:32 #0x10552604, R12
    JMP @R12

// Hook @ 0x105524A2 (lv_get_disp_height(lv_obj=R4, disp_type=R5, is_zoom=R6, is_movie=R7,
// movie_res_idx=*(SP+0))): replaces 8B (0f01 2010 c001 a800).
// In Mode 2 (3x3 Open-Gate), forces R7 = 0 (exact Still LiveView 3:2 display height:
// 424 px = 0x01A8 on 640x480 Rear LCD & NTSC, 508 px on PAL, 480 px zoomed) so the 3:2
// LiveView fills 640x424 full width with zero left/right pillarbox and zero 16:9 crop!
video_lv_disp_height_hook:
    ENTER #0x004
    CMP #0x0, R7
    BEQ vldh_stock
    ST RP, @-R15
    ST R4, @-R15
    CALL get_active_vid_mode
    MOV R4, R0
    LD @R15+, R4
    LD @R15+, RP
    CMP #0x2, R0
    BNE vldh_stock
    LDI:8 #0x00, R7             // Mode 2 Open-Gate -> Still 3:2 height (424 px on Rear LCD)
vldh_stock:
    LD @(R14,0x004), R0
    LDI:8 #0x00, R1
    CMP #0x0, R0
    BEQ vldh_is0
    LDI:32 #0x105524AC, R12
    JMP @R12
vldh_is0:
    LDI:32 #0x105524B0, R12
    JMP @R12

// Hook @ 0x1054DC80 (Movie LV 64-row 16:9 top-letterbox YUV DMA shift): replaces 8B (61f7 c006 a807 e229).
// Preserves live R0 (CbCr x-off), R3, R4 (x-off), R5 (Y x-off), R8, R9, R14.
// In Mode 2 (3x3 Open-Gate), skips the 64-row (0x1E000) top letterbox shift -> exact Still 3:2 framing!
video_lv_letterbox_shift_hook:
    LDUB @(R14,0x1F), R7
    LDI:8 #0x00, R6
    CMP #0x0, R7
    BEQ vlls_no_shift
    ST RP, @-R15
    ST R0, @-R15
    ST R4, @-R15
    CALL get_active_vid_mode
    MOV R4, R1
    LD @R15+, R4
    LD @R15+, R0
    LD @R15+, RP
    CMP #0x2, R1
    BEQ vlls_no_shift
    LDI:32 #0x1054DC88, R12
    JMP @R12
vlls_no_shift:
    LDI:32 #0x1054DCDA, R12
    JMP @R12

// Hook @ 0x1054DF3C (FUN_1054de56 anisotropic pixel aspect for LV 0x10 Slot 6 2432x912):
// Replaces 8B (9b01 0100 c0ad 1101). Slot 6 is 2:1 H-bin + 3:1 V-skip (V_pitch/H_pitch = 3/2
// = 0x180/0x100 = 1.500), matching stock LV 0x0D/0x0E (5/3 = 0x1AB/0x100). Without this,
// the PRIME II resizer crops 33% horizontally and stretches 24p HQ & 2.39W by 1.50x!
// Entry: R0 = lv_obj + 0x16C (jump stub clobbers R12, so reload lv_mode from *(R0 + 0x3604)).
video_slot6_par_hook:
    LDI:20 #0x00100, R1
    LDI:8 #0x0A, R13
    STH R1, @(R13,R0)           // *(lv_obj + 0x176) = 0x0100 (H pixel pitch = 1.000)
    LDI:20 #0x03604, R13        // 0x3770 - 0x16C
    LD @(R13,R0), R12           // reload *(lv_obj + 0x3770) = lv_mode
    LDI:8 #0x10, R13
    CMP R13, R12                // lv_mode == 0x10 (Slot 6 2432x912)?
    BNE vsp6_done
    LDI:20 #0x00180, R1         // *(lv_obj + 0x178) = 0x0180 (V pixel pitch = 1.500 = 3/2)
vsp6_done:
    LDI:32 #0x1054DF44, R12     // stock: LDI:8 #0x0C,R13; STH R1,@(R13,R0)
    JMP @R12

// Hook @ 0x1054DF62 (lv_setup_movie_resize active height: 1088 -> 1080, else exact R4)
video_resize_active_h_hook:
    LDI:20 #0x00440, R0
    CMP R0, R4
    BEQ vrah_1080
    MOV R4, R0
    BRA vrah_store
vrah_1080:
    LDI:20 #0x00438, R0
vrah_store:
    ST R0, @(R14,-0x014)
    LDI:32 #diag_osd_enable, R12
    LD @R12, R12
    CMP #0x0, R12
    BEQ vrah_done
    ST R0, @-R15
    ST R4, @-R15
    LDI:32 #0x6A017100, R4
    LD @R4, R0
    LDI:32 #0x56494431, R12     // "VID1"
    CMP R12, R0
    BNE vrah_diag_pop
    LDI:8 #0xC0, R13
    LD @(R13,R4), R0            // diag_rec_active
    CMP #0x0, R0
    BEQ vrah_diag_pop
    LDI:8 #0xC8, R13
    LD @(R13,R4), R0            // diag_enc_rec++
    ADDN #1, R0
    ST R0, @(R13,R4)
vrah_diag_pop:
    LD @R15+, R4
    LD @R15+, R0
vrah_done:
    LDI:32 #0x1054DF72, R12
    JMP @R12

// Hook @ 0x1054F93C (movie_jpeg_crop_h: crop_enable=1, crop_h=1080 iff active out_h == 1080)
video_jpeg_crop_h_hook:
    ST RP, @-R15
    CALL get_active_vid_mode
    LD @R15+, RP
    CMP #0x0, R4
    BEQ vjch_stock
    LDI:8 #0x00, R1
    CMP #0x1, R4                // Mode 1 (1920x1080) crops 1088 -> 1080; Modes 2/3 are 16-aligned
    BNE vjch_done
    LDI:8 #0x01, R1
    BRA vjch_done
vjch_stock:
    LDI:8 #0x00, R1
    LD @(R14,-0x00C), R0
    LDI:8 #0x38, R12
    CMP R12, R0
    BEQ vjch_set1
    CMP #0x8, R0
    BNE vjch_done
vjch_set1:
    LDI:8 #0x01, R1
vjch_done:
    LDI:32 #0x1054F94E, R12
    JMP @R12

// Hook @ 0x104FAC3E (cam_param_get_movie_res(mgr=R4)): replaces 12B (1781 9b05 010c 9f8c 104f be8a)
// Controls Screen 0x1D (-MV LiveViewScreen) aspect mask bars, AF bounds & framing:
//   - Mode 2 (3x3 Open-Gate): returns 0x01 -> full 3:2 480px LCD LiveView (zero 16:9 black bars!)
//   - Modes 1, 3: returns 0x38 -> 16:9 base framing (never 4:3 pillarbox even if NVRAM was VGA)
//   - Mode 0 (Stock): passes through to cam_param_get(mgr, 0x010C)
video_movie_res_ui_hook:
    ST RP, @-R15
    ST R4, @-R15
    CALL get_active_vid_mode
    MOV R4, R0
    LD @R15+, R4
    CMP #0x0, R0
    BEQ vmru_stock
    CMP #0x2, R0
    BEQ vmru_3_2
    LDI:8 #0x38, R4
    LD @R15+, RP
    RET
vmru_3_2:
    LDI:8 #0x01, R4
    LD @R15+, RP
    RET
vmru_stock:
    LDI:20 #0x0010C, R5
    LDI:32 #0x104FBE8A, R12
    CALL @R12
    LD @R15+, RP
    RET

// Hook @ 0x1040EF9E (Screen 0x1D Rear LCD LiveView composition grid aspect):
// Replaces 8B (c14c aac4 f302 c011) right after cam_param_get_movie_res() -> R4.
// Selects R1 = 0 (full 480px 3:2 grid) for Mode 2 (0x01) & VGA (0x14), else R1 = 1 (16:9 grid).
video_lv_grid_3_2_hook:
    CMP #0x1, R4
    BEQ vlg32_full
    LDI:8 #0x14, R12
    CMP R12, R4
    BEQ vlg32_full
    LDI:8 #0x01, R1
    LDI:32 #0x1040EFA8, R12
    JMP @R12
vlg32_full:
    LDI:8 #0x00, R1
    LDI:32 #0x1040EFA8, R12
    JMP @R12

// Hook @ 0x104FF9EA (res_enum_to_wh(flag_ptr=R4, res_enum=R5, w_ptr=R6, h_ptr=R7)):
// Strictly overrides ONLY movie res_enum (0x14 VGA, 0x26 HD, 0x38 FHD); Still enums 100% untouched!
video_res_enum_to_wh_hook:
    LDI:8 #0x38, R12
    CMP R12, R5
    BEQ vrew_mv
    LDI:8 #0x26, R12
    CMP R12, R5
    BEQ vrew_mv
    LDI:8 #0x14, R12
    CMP R12, R5
    BEQ vrew_mv
vrew_stock:
    ADDN2 #-1, R5
    LDI:8 #0x3D, R12
    CMP R12, R5
    BC vrew_in_tbl
    LDI:32 #0x104FFC22, R12
    JMP @R12
vrew_in_tbl:
    LDI:32 #0x104FF9FA, R12
    JMP @R12
vrew_mv:
    ST RP, @-R15
    ST R5, @-R15
    CALL get_active_vid_mode
    LD @R15+, R5
    LD @R15+, RP
    CMP #0x0, R4
    BEQ vrew_stock
    LSL #2, R4
    MOV R4, R13
    LDI:32 #tbl_mode_out_w, R12
    LD @(R13,R12), R0
    STH R0, @R6
    LDI:32 #tbl_mode_out_h, R12
    LD @(R13,R12), R0
    STH R0, @R7
    RET

// Hook @ 0x104FFDEC (movie_calc_target_frame_bytes(obj=R4, star_q=R5, res_enum=R6)):
// Returns optimal M-JPEG per-frame byte budget (~81-96 Mbps, safely <= 12.1 MB/s SD High-Speed).
video_calc_target_bytes_hook:
    ST RP, @-R15
    ST R5, @-R15
    ST R6, @-R15
    CALL get_active_vid_mode
    LD @R15+, R6
    LD @R15+, R5
    CMP #0x0, R4
    BEQ vctb_stock

    // Load 3-star base target for modes 1..3
    LSL #2, R4
    MOV R4, R13
    LDI:32 #tbl_mode_3star_bytes, R12
    LD @(R13,R12), R4           // R4 = 3-star target bytes
    // Scale by quality star setting R5: 0 (3-star)=100%, 1 (2-star)=75%, else (1-star)=53%
    CMP #0x0, R5
    BEQ vctb_ret
    CMP #0x1, R5
    BEQ vctb_2star
    // 1-star: (base * 17) >> 5 (~53.1%)
    MOV R4, R0
    LSL #4, R4
    ADDN R0, R4
    LSR #5, R4
    BRA vctb_ret
vctb_2star:
    // 2-star: (base * 3) >> 2 (75.0%)
    MOV R4, R0
    LSL #1, R4
    ADDN R0, R4
    LSR #2, R4
vctb_ret:
    LD @R15+, RP
    RET

vctb_stock:
    // Replay stock prologue 104ffdee..104ffdf2 (RP is already pushed on stack!)
    LD @R15+, RP
    ST RP, @-R15
    ENTER #0x00C
    STM1 (R8,R9)
    CMP #0x3, R5
    LDI:32 #0x104FFDF4, R12
    JMP @R12

// Hook @ 0x1052B96A (CaptureController::start_movie fps_int & rate store):
// Replaces 3fc0 2b90 3ffa 3fd0; overrides R0 (fps_int = 24 or 48) for active custom modes.
video_start_cfg_fps_hook:
    ST RP, @-R15
    ST R0, @-R15
    CALL get_active_vid_mode
    MOV R4, R1
    LDI:32 #diag_osd_enable, R12
    LD @R12, R12
    CMP #0x0, R12
    BEQ vscf_no_diag
    ST R1, @-R15
    CALL video_get_state        // ensures VID1 init even in Mode 0 before visiting Movie 2/2
    LDI:8 #0x01, R0
    LDI:8 #0xC0, R13
    ST R0, @(R13,R4)            // diag_rec_active = 1
    LDI:8 #0x00, R0
    LDI:8 #0xC4, R13
    ST R0, @(R13,R4)            // diag_vsync_rec = 0
    LDI:8 #0xC8, R13
    ST R0, @(R13,R4)            // diag_enc_rec = 0
    LD @R15+, R1
vscf_no_diag:
    LD @R15+, R0
    LD @R15+, RP
    CMP #0x0, R1
    BEQ vscf_store
    LSL #2, R1
    MOV R1, R13
    LDI:32 #tbl_mode_fps_int, R12
    LD @(R13,R12), R0           // 24 fps (Modes 1/2/3)
vscf_store:
    ST R0, @(R14,-0x010)
    LD @(R14,-0x11C), R0
    ST R10, @(R14,-0x004)
    ST R0, @(R14,-0x00C)
    LDI:32 #0x1052B972, R12
    JMP @R12

// Hook @ 0x10628308 (avi_build_hdrl_odml Sound=ON): replaces 10B (040c 8b48 04ca c04d 00c9)
video_avi_hdr_on_hook:
    LD @R0, R12
    MOV R4, R8
    LD @R12, R10
    LDI:8 #0x04, R13
    LD @(R13,R12), R9
    ST RP, @-R15
    ST R0, @-R15
    CALL get_active_vid_mode
    MOV R4, R1
    LD @R15+, R0
    LD @R15+, RP
    CMP #0x0, R1
    BEQ vah_on_done
    LSL #2, R1
    MOV R1, R13
    LDI:32 #tbl_mode_out_w, R12
    LD @(R13,R12), R10
    LDI:32 #tbl_mode_out_h, R12
    LD @(R13,R12), R9
vah_on_done:
    MOV R8, R4                  // restore avi obj for avi_get_fps_enum(R4) @ 0x1062831E
    LDI:8 #0x04, R13
    LDI:32 #0x10628312, R12
    JMP @R12

// Hook @ 0x106289C8 (avi_build_hdrl_odml Sound=OFF): replaces 12B (04c0 c499 3f20 c040 8b0d 00ca)
video_avi_hdr_off_hook:
    LD @R12, R0
    LDI:8 #0x49, R9
    ST R0, @(R14,-0x038)
    LDI:8 #0x04, R0
    MOV R0, R13
    LD @(R13,R12), R10
    ST RP, @-R15
    CALL get_active_vid_mode
    LD @R15+, RP
    CMP #0x0, R4
    BEQ vah_off_done
    LSL #2, R4
    MOV R4, R13
    LDI:32 #tbl_mode_out_w, R12
    LD @(R13,R12), R0
    ST R0, @(R14,-0x038)
    LDI:32 #tbl_mode_out_h, R12
    LD @(R13,R12), R10
vah_off_done:
    MOV R8, R4                  // restore avi obj for avi_get_fps_enum(R4) @ 0x106289DA
    LDI:8 #0x04, R0
    MOV R0, R13
    LDI:32 #0x106289D4, R12
    JMP @R12

// Hook @ 0x10629B6C (avi_get_fps_enum): replaces 1781 c04d 0040 c10d
// Returns 0 (41666 us = 24.00 fps) for Modes 1/2/3,
// and self-heals stale NVRAM Mode 0 FullHD (0x38) 30p (2) -> 25.00 fps (1, 40000 us).
video_avi_fps_enum_hook:
    ST RP, @-R15
    ST R4, @-R15
    CALL get_active_vid_mode
    MOV R4, R1
    LD @R15+, R4
    CMP #0x0, R1
    BEQ vafe_stock
    LSL #2, R1
    MOV R1, R13
    LDI:32 #tbl_mode_avi_fps_enum, R12
    LD @(R13,R12), R4
    LD @R15+, RP
    RET
vafe_stock:
    // Stock body: base = *(*(avi_obj + 0x04) + 0x10) + 0x3B4; fps = 0x1048CD8C(base, 0x0111)
    LDI:8 #0x04, R13
    LD @(R13,R4), R0
    LDI:8 #0x10, R13
    LD @(R13,R0), R4
    LDI:20 #0x003B4, R12
    ADDN R12, R4
    ST R4, @-R15                // save base ptr for 0x010C resolution check
    LDI:20 #0x00111, R5
    LDI:32 #0x1048CD8C, R12
    CALL @R12
    CMP #0x2, R4                // 2 == 30fps; leave 0 (24p) and 1 (25p) untouched
    BNE vafe_pop_ret
    // Self-heal stale NVRAM 1080p30 -> 25p ONLY when --unlock-1080p30 is NOT active
    LDI:32 #0x1040AC34, R12
    LDUH @R12, R12
    LDI:20 #0x0A81C, R0         // stock CMP #1, R12 (vs patched 0xA82C)
    CMP R0, R12
    BNE vafe_pop_ret
    LD @R15, R4                 // reload base ptr
    LDI:20 #0x0010C, R5         // Movie Resolution (0x38 == FullHD 1920x1080)
    LDI:32 #0x1048CD8C, R12
    CALL @R12
    LDI:8 #0x38, R12
    CMP R12, R4
    BNE vafe_ret_2
    LDI:8 #0x01, R4             // FullHD 1080p + stale 30p -> safe 25.00 fps (1)
    BRA vafe_pop_ret
vafe_ret_2:
    LDI:8 #0x02, R4
vafe_pop_ret:
    LD @R15+, R12               // discard saved base ptr
    LD @R15+, RP
    RET

// ============================================================================
// 3-Axis Exposure Lock & Live TAv Auto-ISO Engine (Av / Tv / ISO / AE-L)
// ============================================================================

// Hook @ 0x104FBE8A (cam_param_get(mgr=R4, param_id=R5)):
// 1) Param 0x010F (Movie Aperture Control): returns 1 (Fixed) when exp_mode >= 1.
// 2) Param 0x0111 (Movie Framerate): self-heals stale NVRAM FullHD 1080p30 -> 25p in Mode 0
//    when --unlock-1080p30 is NOT active (leaves 720p30, 1080p24, and explicit 30p builds alone).
// 3) Param 0x0113 (Movie Digital Filter): forced to 0 (OFF) in -MV / S117 when non-Standard
//    gamma (Shadow-Lift / Flat-Log) is active so Digital Filters never corrupt grading log curves.
video_cam_param_get_hook:
    LDI:20 #0x0010F, R12
    CMP R12, R5
    BEQ vcpg_010f
    LDI:20 #0x00111, R12
    CMP R12, R5
    BEQ vcpg_0111
    LDI:20 #0x00113, R12
    CMP R12, R5
    BEQ vcpg_0113
    BRA vcpg_stock

vcpg_0113:
    ST RP, @-R15
    ST R4, @-R15
    ST R5, @-R15
    CALL video_peek_state
    CMP #0x0, R4
    BEQ vcpg_113_pass
    LDI:8 #0x20, R13
    LD @(R13,R4), R0            // gamma_mode (0=Standard, 1=Shadow-Lift, 2=Flat-Log)
    CMP #0x0, R0
    BEQ vcpg_113_pass
    LDI:32 #video_is_s117_ready, R12
    CALL @R12
    CMP #0x0, R4
    BNE vcpg_113_off
    LDI:32 #video_is_movie_mode, R12
    CALL @R12
    CMP #0x1, R4
    BNE vcpg_113_pass
vcpg_113_off:
    LD @R15+, R5
    LD @R15+, R4
    LD @R15+, RP
    LDI:8 #0x00, R4             // Movie Digital Filter OFF while Shadow-Lift / Flat-Log active
    RET
vcpg_113_pass:
    LD @R15+, R5
    LD @R15+, R4
    LD @R15+, RP
    BRA vcpg_stock

vcpg_010f:
    ST RP, @-R15
    ST R4, @-R15
    CALL video_peek_state
    CMP #0x0, R4
    BEQ vcpg_uninit
    LDI:8 #0x08, R13
    LD @(R13,R4), R0            // exp_mode (0=Auto P, 1=Av, 2=TAv, 3=Manual M)
    LD @R15+, R4
    LD @R15+, RP
    CMP #0x0, R0
    BEQ vcpg_stock
    LDI:8 #0x01, R4             // 1 = Fixed Aperture
    RET
vcpg_uninit:
    LD @R15+, R4
    LD @R15+, RP
    BRA vcpg_stock

vcpg_0111:
    ST RP, @-R15
    ST R4, @-R15                // save mgr
    LDI:8 #0x10, R13
    LD @(R13,R4), R4
    LDI:8 #0xFF, R6
    LDI:32 #0x1048E68A, R12
    CALL @R12                   // R4 = raw stored fps (0=24p, 1=25p, 2=30p)
    CMP #0x2, R4
    BNE vcpg_111_pop            // only clamp stale 30p (2)
    CALL get_active_vid_mode
    CMP #0x0, R4
    BNE vcpg_111_ret2           // custom modes 1..3 manage their own fps
    LDI:32 #0x1040AC34, R12
    LDUH @R12, R12
    LDI:20 #0x0A81C, R0         // stock CMP #1, R12 (skip if --unlock-1080p30 active)
    CMP R0, R12
    BNE vcpg_111_ret2
    LD @R15, R4                 // reload mgr
    LDI:8 #0x10, R13
    LD @(R13,R4), R4
    LDI:20 #0x0010C, R5         // raw Movie Resolution
    LDI:8 #0xFF, R6
    LDI:32 #0x1048E68A, R12
    CALL @R12
    LDI:8 #0x38, R12            // 0x38 == FullHD 1920x1080
    CMP R12, R4
    BNE vcpg_111_ret2
    LDI:8 #0x01, R4             // stale NVRAM 1080p30 -> safe 25.00 fps (1)
    BRA vcpg_111_pop
vcpg_111_ret2:
    LDI:8 #0x02, R4
vcpg_111_pop:
    LD @R15+, R12               // discard saved mgr
    LD @R15+, RP
    RET

vcpg_stock:
    ST RP, @-R15
    LDI:8 #0x10, R13
    LD @(R13,R4), R4
    LDI:8 #0xFF, R6
    LDI:32 #0x1048E68A, R12
    CALL @R12
    LD @R15+, RP
    RET

// Hook @ 0x10556CB0 (lv_shutter_integ_calc(lv_obj=R4, ae_svr=R5, ae_shr=R6)):
// Replaces 1781 0f02 8ff0 8b48.
// 1. In -MV mode, computes live ae_exp_us from (ae_svr, ae_shr) using CCisDriver T_VD_us & T_H_ns.
// 2. AE-L takes priority. Otherwise only TAv/M with a nonzero tv_idx override R11.
//    The selected time is capped before the stock conversion at 0x10556D32.
video_shutter_calc_hook:
    ST RP, @-R15
    ENTER #0x008
    STM1 (R8,R9,R10,R11)
    MOV R4, R8                  // R8 = lv_obj
    MOV R5, R9                  // R9 = ae_svr
    MOV R6, R10                 // R10 = ae_shr

    LDI:32 #video_is_movie_mode, R12
    CALL @R12
    CMP #0x1, R4
    BNE vsc_stock_tail          // Still LiveView -> 100% stock!

    // Query CCisDriver*(lv_obj + 0x84): T_VD_us (vtable+0x90) and T_H_ns (vtable+0x98)
    LDI:8 #0x84, R13
    LD @(R13,R8), R4
    CMP #0x0, R4
    BEQ vsc_stock_tail
    LDI:8 #0x04, R13
    LD @(R13,R4), R12
    LDI:8 #0x90, R0
    ADDN R0, R12
    LDUH @R12, R0
    EXTSH R0
    LD @(R13,R12), R12
    ADDN R0, R4
    CALL @R12
    MOV R4, R11                 // R11 = T_VD_us (e.g. 41666 at 24p, 40000 at 25p)

    LDI:8 #0x84, R13
    LD @(R13,R8), R4
    LDI:8 #0x04, R13
    LD @(R13,R4), R12
    LDI:8 #0x98, R0
    ADDN R0, R12
    LDUH @R12, R0
    EXTSH R0
    LD @(R13,R12), R12
    ADDN R0, R4
    CALL @R12
    MOV R4, R3                  // R3 = T_H_ns (e.g. 38518 or 19148)
    CMP #0x0, R3
    BEQ vsc_stock_tail

    // Compute V_lines = (T_VD_us * 1000) / T_H_ns -> R4
    ST R3, @-R15
    LDI:20 #0x003E8, R0
    MOV R11, R4
    MUL R0, R4
    MOV MDL, R4
    MOV R3, R5
    CALL udiv32                 // R4 = V_lines
    LD @R15+, R3

    // Compute ae_exp_us = ae_svr * T_VD_us + ((V_lines - ae_shr) * T_H_ns) / 1000
    MOV R4, R0
    CMP R10, R0
    BHI vsc_sub_shr
    LDI:8 #0x01, R0
    BRA vsc_rem_us
vsc_sub_shr:
    SUBN R10, R0                // R0 = V_lines - ae_shr
vsc_rem_us:
    MUL R3, R0
    MOV MDL, R4
    LDI:20 #0x003E8, R5
    CALL udiv32                 // R4 = sub-frame us
    MOV R9, R0
    MUL R11, R0
    MOV MDL, R0
    ADDN R0, R4                 // R4 = total ae_exp_us
    LDI:8 #0xFA, R12            // min 250 us (1/4000s)
    CMP R12, R4
    BHI vsc_ae_ok
    MOV R12, R4
vsc_ae_ok:
    MOV R4, R2                  // R2 = ae_exp_us
    CALL video_get_state        // R4 = VID_STATE (preserves R2, R11)
    LDI:8 #0x4C, R13
    ST R2, @(R13,R4)            // last_ae_exp_us = ae_exp_us

    // 1) Check AE-L freeze (+0x14)
    LDI:8 #0x14, R13
    LD @(R13,R4), R0
    CMP #0x0, R0
    BEQ vsc_chk_tv
    LDI:8 #0x18, R13
    LD @(R13,R4), R0            // frozen_exp_us
    BRA vsc_commit_us

vsc_chk_tv:
    // 2) Check both exp_mode (+0x08) and tv_idx (+0x0C).
    LDI:8 #0x0C, R13
    LD @(R13,R4), R1            // R1 = tv_idx
    LDI:8 #0x08, R13
    LD @(R13,R4), R0            // R0 = exp_mode
    CMP #0x2, R0                // Cinema TAv (2) or Manual M (3)
    BGE vsc_locked_mode
    // P and Av follow AE even if a previous Tv selection is still in memory.
    LDI:8 #0x50, R13
    ST R2, @(R13,R4)            // last_applied_exp_us = ae_exp_us
    BRA vsc_stock_tail

vsc_locked_mode:
    CMP #0x0, R1
    BEQ vsc_auto_in_m
    CMP #0x1, R1
    BNE vsc_manual_tbl
    // tv_idx == 1: halve the live frame period (24p->1/48, 25p->1/50, 30p->1/60).
    MOV R11, R0
    LSR #1, R0
    BRA vsc_commit_us

vsc_auto_in_m:
    // exp_mode >= 2 with tv_idx == 0 (user explicitly set Tv=AUTO): let AE drive Tv!
    LDI:8 #0x50, R13
    ST R2, @(R13,R4)
    BRA vsc_stock_tail

vsc_manual_tbl:
    LDI:8 #0x13, R12            // max tv_idx = 19
    CMP R12, R1
    BLS vsc_idx_ok
    MOV R12, R1
vsc_idx_ok:
    LSL #2, R1
    MOV R1, R13
    LDI:32 #tbl_shutter_us, R12
    LD @(R13,R12), R0

vsc_commit_us:
    // Leave a 64 us margin within the live frame period (e.g. 25p -> <=39936 us).
    MOV R11, R12
    LDI:8 #0x40, R1
    CMP R1, R12
    BLS vsc_no_cap
    SUBN R1, R12
    CMP R12, R0
    BLS vsc_no_cap
    MOV R12, R0
vsc_no_cap:
    LDI:8 #0x50, R13
    ST R0, @(R13,R4)            // last_applied_exp_us = target_us
    MOV R0, R11                 // R11 = exp_us for stock 0x10556D32 SVR/SHR hardware commit
    LDI:32 #0x10556D32, R12
    JMP @R12

vsc_stock_tail:
    MOV R8, R4                  // restore stock arg registers (lv_obj, ae_svr, ae_shr)
    MOV R9, R5
    MOV R10, R6
    LDI:20 #0x07D00, R11
    LDI:32 #0x10556CC0, R12
    JMP @R12

// Shared helper: video_override_gain_q13(R8 = lv_obj, R9 = ae_g_q13)
// Returns: R9 = final_g_q13, R0 = 1 if overridden (AE-L / manual ISO / TAv), 0 if stock AE.
// Strictly read-only & no-op in Still LiveView! Preserves R1..R8, R10, R11.
video_override_gain_q13:
    ST RP, @-R15
    STM1 (R10,R11)
    ST R1, @-R15
    ST R2, @-R15
    ST R3, @-R15
    ST R4, @-R15
    ST R5, @-R15
    ST R6, @-R15
    ST R7, @-R15

    LDI:32 #video_is_movie_mode, R12
    CALL @R12
    CMP #0x1, R4
    BNE vog_stock               // Still LiveView -> 100% untouched!

    CALL video_get_state
    MOV R4, R10                 // R10 = VID_STATE

    // 1) Check AE-L freeze (+0x14)
    LDI:8 #0x14, R13
    LD @(R13,R10), R0
    CMP #0x0, R0
    BEQ vog_chk_iso
    LDI:8 #0x1C, R13
    LD @(R13,R10), R9           // R9 = frozen_g_q13
    BRA vog_overridden

vog_chk_iso:
    // 2) Check manual ISO (+0x10): strictly immune to LiveViewAeSolver & camera +-EV!
    LDI:8 #0x10, R13
    LD @(R13,R10), R1           // R1 = iso_idx (0=AUTO, 1..15=ISO 100..12800)
    CMP #0x0, R1
    BEQ vog_chk_tav
    LDI:8 #0x0F, R12
    CMP R12, R1
    BLS vog_iso_ok
    MOV R12, R1
vog_iso_ok:
    LSL #2, R1
    MOV R1, R13
    LDI:32 #tbl_iso_q13, R12
    LD @(R13,R12), R9
    BRA vog_overridden

vog_chk_tav:
    // 3) Auto ISO: if Tv is locked (exp_mode >= 2 and tv_idx != 0), compensate ISO for locked Tv!
    LDI:8 #0x08, R13
    LD @(R13,R10), R0           // exp_mode
    CMP #0x2, R0
    BLT vog_record_stock
    LDI:8 #0x0C, R13
    LD @(R13,R10), R0           // tv_idx
    CMP #0x0, R0
    BEQ vog_record_stock

    // Keep the full product until division. At 1/4000 s, dropping six bits
    // from the denominator would turn a 250 us exposure into just 192 us.
    // Keep the incoming AE gain if either timing sample is zero.
    LDI:8 #0x4C, R13
    LD @(R13,R10), R0           // last_ae_exp_us
    CMP #0x0, R0
    BEQ vog_record_stock
    LDI:8 #0x50, R13
    LD @(R13,R10), R5           // last_applied_exp_us
    CMP #0x0, R5
    BEQ vog_record_stock
    .half 0xAB09                // MULU R0, R9 -> MDH:MDL = ae_g_q13 * last_ae_exp_us
    .half 0xB744                // MOV MDH, R4
    LDI:32 #0x00100000, R9      // ceiling ISO 12800
    CMP R5, R4
    BNC vog_overridden          // high word >= divisor: quotient exceeds 32 bits
    .half 0x9755                // DIV0U R5 clears MDH and the division flags
    .half 0xB344                // MOV R4, MDH restores the high word
    CALL udiv32_steps
    CMP R9, R4
    BNC vog_overridden
    LDI:20 #0x02000, R12        // floor ISO 100 (0x2000)
    CMP R12, R4
    BHI vog_tav_ok
    MOV R12, R4
vog_tav_ok:
    MOV R4, R9

vog_overridden:
    // Keep all later hook and table addresses stable by using the end of the cave.
    LDI:32 #video_store_gain, R12
    JMP @R12

vog_record_stock:
    LDI:8 #0x54, R13
    ST R9, @(R13,R10)           // track live AE gain for zero-jump AE-L snapshot
vog_stock:
    LDI:8 #0x00, R0

vog_pop:
    LD @R15+, R7
    LD @R15+, R6
    LD @R15+, R5
    LD @R15+, R4
    LD @R15+, R3
    LD @R15+, R2
    LD @R15+, R1
    LDM1 (R10,R11)
    LD @R15+, RP
    RET

// Hook @ 0x10551A62 (LiveViewService::update_ae standby gate): replaces 12B (a800 e304 9f8c 1055 1b8e 970c)
// When R0 == 0 (Standby LV START) in -MV with an active gain override, request unity
// 0x400 CIS scale and enter the same gain commit hook (0x10551A6E) as recording.
video_standby_ae_gate_hook:
    CMP #0x0, R0
    BNE vsag_commit
    ST RP, @-R15
    ST R4, @-R15
    ST R5, @-R15
    ST R6, @-R15
    ST R7, @-R15
    LDI:32 #video_is_movie_mode, R12
    CALL @R12
    CMP #0x1, R4
    BNE vsag_skip
    CALL video_peek_state
    CMP #0x0, R4
    BEQ vsag_skip
    LDI:8 #0x14, R13
    LD @(R13,R4), R0            // ael_frozen
    CMP #0x0, R0
    BNE vsag_force_wysiwyg
    LDI:8 #0x10, R13
    LD @(R13,R4), R0            // iso_idx
    CMP #0x0, R0
    BNE vsag_force_wysiwyg
    LDI:8 #0x08, R13
    LD @(R13,R4), R0            // exp_mode
    CMP #0x2, R0
    BLT vsag_skip
    LDI:8 #0x0C, R13
    LD @(R13,R4), R0            // tv_idx
    CMP #0x0, R0
    BEQ vsag_skip
vsag_force_wysiwyg:
    // Apply unity 0x0400 timing/display gain scale (matching MOVIE START @ 0x10551C50)
    LDI:8 #0x84, R13
    LD @(R13,R8), R4            // CCisDriver*
    CMP #0x0, R4
    BEQ vsag_go_commit
    LDI:20 #0x00400, R5
    LDI:32 #0x10697B30, R12
    CALL @R12
vsag_go_commit:
    LD @R15+, R7
    LD @R15+, R6
    LD @R15+, R5
    LD @R15+, R4
    LD @R15+, RP
vsag_commit:
    LDI:32 #0x10551A6E, R12
    JMP @R12
vsag_skip:
    LD @R15+, R7
    LD @R15+, R6
    LD @R15+, R5
    LD @R15+, R4
    LD @R15+, RP
    LDI:32 #0x10551B8E, R12
    JMP @R12

// Hook @ 0x10551A6E (LiveViewService::update_ae gain commit): replaces 10B (9b0d 3550 0080 9b0d 42ac)
// Entry: R8 = lv_obj; *(lv_obj + 0x3550) = ae_g_q13.
video_gain_commit_hook:
    ST RP, @-R15
    ST R9, @-R15
    LDI:20 #0x03550, R13
    LD @(R13,R8), R9            // R9 = ae_g_q13
    CALL video_override_gain_q13
    CMP #0x0, R0
    BEQ vgc_done
    LDI:20 #0x03550, R13
    ST R9, @(R13,R8)            // commit overridden g_q13 into LiveViewService
vgc_done:
    LD @R15+, R9
    LD @R15+, RP
    LDI:20 #0x03550, R13
    LD @(R13,R8), R0
    LDI:20 #0x042AC, R13
    LDI:32 #0x10551A78, R12
    JMP @R12

// Hook @ 0x1054755E (per-VSYNC live gain commit loop in 0x105474B8): replaces 8B (018d a280 b42d 0000)
// Each frame starts from an original AE slot. Use the same gain calculation as the
// service hook before stock code splits the result between the four PGAs and ISP.
video_vsync_gain_hook:
    LDUH @(R13,R8), R13
    ADDN R8, R0
    LSL #2, R13
    LD @(R13,R0), R0            // R0 = stock ae_g_q13 from VSYNC ring buffer
    ST RP, @-R15
    ST R9, @-R15
    MOV R0, R9
    CALL video_override_gain_q13
    MOV R9, R0                  // R0 = overridden g_q13 (or untouched ae_g_q13)
    LDI:32 #diag_osd_enable, R12
    LD @R12, R12
    CMP #0x0, R12
    BEQ vvg_done
    ST R0, @-R15
    ST R4, @-R15
    LDI:32 #0x6A017100, R4
    LD @R4, R0
    LDI:32 #0x56494431, R12     // "VID1"
    CMP R12, R0
    BNE vvg_diag_pop
    LDI:8 #0xC0, R13
    LD @(R13,R4), R0            // diag_rec_active
    CMP #0x0, R0
    BEQ vvg_diag_pop
    LDI:8 #0xC4, R13
    LD @(R13,R4), R0            // diag_vsync_rec++
    ADDN #1, R0
    ST R0, @(R13,R4)
vvg_diag_pop:
    LD @R15+, R4
    LD @R15+, R0
vvg_done:
    LD @R15+, R9
    LD @R15+, RP
    LDI:32 #0x10547566, R12
    JMP @R12

// ============================================================================
// Companion Enhancements: Flat-Lift Gamma, WM8978 Manual Mic, Clean HDMI, 4GB Rollover
// ============================================================================

// Helper: is_nonstd_movie_gamma() -> R4 = 1 iff in -MV mode (0x1E) AND gamma_mode != 0.
// Preserves R2, R3, R5..R11.
is_nonstd_movie_gamma:
    ST RP, @-R15
    LDI:32 #video_peek_state, R12
    CALL @R12
    CMP #0x0, R4
    BEQ inmg_no
    LDI:8 #0x20, R13
    LD @(R13,R4), R0            // gamma_mode (0=Standard, 1=Shadow-Lift, 2=Flat-Log)
    CMP #0x0, R0
    BEQ inmg_no
    LDI:32 #video_is_movie_mode, R12
    CALL @R12
    CMP #0x1, R4
    BNE inmg_no
    LDI:8 #0x01, R4
    LD @R15+, RP
    RET
inmg_no:
    LDI:8 #0x00, R4
    LD @R15+, RP
    RET

// Hook @ 0x104EE238 (lv_isp_setup_fn Custom Image / ToneCurve param unpack):
// Replaces 12B (c6fd 02b2 9f8d ffff fc70 10e2). Entry: R11 = temporary per-frame isp_param struct.
// When Shadow-Lift or Flat-Log is active in -MV, neutralizes Custom Image slot->Natural(1),
// Contrast/Key/Sat/Hue/Filter sliders->0 (4), Monochrome/CrossProcess->OFF, and ShadowCorr->OFF
// so Custom Image S-curves / Key shifts (e.g. Key +4) never contaminate the grading log curve!
video_isp_neutral_gamma_hook:
    ST RP, @-R15
    ST R2, @-R15
    ST R4, @-R15
    CALL is_nonstd_movie_gamma
    CMP #0x1, R4
    BNE ving_done
    LDI:8 #0x01, R0             // slot 1 = Natural
    LDI:8 #0x40, R13
    ST R0, @(R13,R11)
    LDI:8 #0x04, R0             // neutral slider center = 4 (0 offset)
    LDI:8 #0x04, R13
    ST R0, @(R13,R11)           // Contrast = 0
    LDI:8 #0x08, R13
    ST R0, @(R13,R11)           // High/Low Key = 0
    LDI:8 #0x0C, R13
    ST R0, @(R13,R11)           // Saturation = 0
    LDI:8 #0x10, R13
    ST R0, @(R13,R11)           // Hue = 0
    LDI:8 #0x18, R13
    ST R0, @(R13,R11)           // Toning/Filter = 0
    LDI:8 #0x00, R0
    LDI:8 #0x67, R13
    STB R0, @(R13,R11)          // Shadow Correction enable = OFF
    LDI:8 #0x68, R13
    ST R0, @(R13,R11)           // Shadow Correction level = 0
    LDI:8 #0x6E, R13
    STB R0, @(R13,R11)          // Monochrome override = OFF
    LDI:20 #0x000C9, R13
    STB R0, @(R13,R11)          // Cross-Processing override = OFF
ving_done:
    LD @R15+, R4
    LD @R15+, R2
    LD @R15+, RP
    LDI:8 #0x6F, R13
    LDUB @(R13,R11), R2
    LDI:32 #0xFFFFFC70, R13
    ST R2, @(R13,R14)
    LDI:32 #0x104EE244, R12
    JMP @R12

// Hook @ 0x104F0402 (custom_image_setup_isp_stage right after custom_image_get_ccm_desc):
// Replaces 8B (c20d 1084 c7bd 0290). Bypasses FilmSim 3x3 CCM / HSV (even in GLOBAL mount mode!)
// back to stock Natural (0xC006CAF8) whenever Shadow-Lift / Flat-Log is active in -MV.
video_isp_ccm_neutral_hook:
    ST RP, @-R15
    ST R4, @-R15
    CALL is_nonstd_movie_gamma
    MOV R4, R0
    LD @R15+, R4
    LD @R15+, RP
    CMP #0x1, R0
    BNE vicn_store
    LDI:32 #0xC006CAF8, R4      // stock Natural CCM/HSV descriptor
vicn_store:
    LDI:8 #0x20, R13
    ST R4, @(R13,R8)
    LDI:8 #0x7B, R13
    LDUB @(R13,R9), R0
    LDI:32 #0x104F040A, R12
    JMP @R12

// Hook @ 0x104EFBF2 (Gamma LUT selector): replaces 8B (9f8d ffff fc70 00e2)
// Scoped to -MV mode (Still LiveView always uses stock Standard gamma!).
video_gamma_lut_hook:
    ST RP, @-R15
    ST R4, @-R15
    LDI:32 #video_peek_state, R12
    CALL @R12
    CMP #0x0, R4
    BEQ vgl_uninit
    LDI:8 #0x20, R13
    LD @(R13,R4), R0            // gamma_mode (0=Std, 1=Shadow-Lift, 2=Flat-Log)
    CMP #0x0, R0
    BEQ vgl_uninit
    ST R0, @-R15
    LDI:32 #video_is_movie_mode, R12
    CALL @R12
    LD @R15+, R0
    CMP #0x1, R4
    BNE vgl_uninit
    LD @R15+, R4
    LD @R15+, RP
    CMP #0x1, R0
    BEQ vgl_lift
    CMP #0x2, R0
    BEQ vgl_flatlog
    BRA vgl_stock
vgl_uninit:
    LD @R15+, R4
    LD @R15+, RP
vgl_stock:
    LDI:32 #0xFFFFFC70, R13
    LD @(R13,R14), R2
    LDI:32 #0x104EFBFA, R12
    JMP @R12
vgl_lift:
    LDI:32 #0x107B4EF2, R1      // stock un-S-curved Shadow-Lift 4 KiB LUT
    MOV R1, R2
    LDI:32 #0x104EFC18, R12
    JMP @R12
vgl_flatlog:
    LDI:32 #0x107D2800, R1      // custom Flat-Log high-DR 4 KiB LUT
    MOV R1, R2
    LDI:32 #0x104EFC18, R12
    JMP @R12

// Hook @ 0x106AA9F8 (wm8978_write_reg(this=R4, reg=R5, val=R6)): replaces 1781 8fc0 9b0c 01ff
video_wm8978_reg_hook:
    ST RP, @-R15
    STM1 (R8,R9)
    ST R4, @-R15
    LDI:32 #video_peek_state, R12
    CALL @R12
    CMP #0x0, R4
    BEQ vwm_uninit
    LDI:8 #0x24, R13
    LD @(R13,R4), R0            // mic_mode (0=Auto AGC, 1..5=Manual 0..+30 dB + 20 dB boost)
    LD @R15+, R4
    CMP #0x0, R0
    BEQ vwm_pass
    BRA vwm_active
vwm_uninit:
    LD @R15+, R4
    BRA vwm_pass
vwm_active:

    // R0x20 (ALC Control 1): force 0x038 (ALCSEL=00 OFF, manual gain, zero AGC pumping)
    LDI:8 #0x20, R12
    CMP R12, R5
    BNE vwm_chk_pga
    LDI:8 #0x38, R6
    BRA vwm_pass

vwm_chk_pga:
    // R0x2D / R0x2E (L/R Input PGA Gain): apply manual gain word with INPPGAU latch bit (0x100)
    LDI:8 #0x2D, R12
    CMP R12, R5
    BEQ vwm_set_pga
    LDI:8 #0x2E, R12
    CMP R12, R5
    BNE vwm_chk_boost
vwm_set_pga:
    CMP #0x5, R0
    BLS vwm_pga_ok
    LDI:8 #0x05, R0
vwm_pga_ok:
    LSL #2, R0
    MOV R0, R13
    LDI:32 #tbl_wm8978_pga, R12
    LD @(R13,R12), R6
    BRA vwm_pass

vwm_chk_boost:
    // R0x2F / R0x30 (L/R Input PGA -> ADC Boost Mixer): MUST remain 0x0100 (PGABOOSTL/R=1)
    // across ALL manual modes 1..5 (matching stock 0x106A9CA6); writing 0x000 disconnects PGA!
    LDI:8 #0x2F, R12
    CMP R12, R5
    BEQ vwm_set_boost
    LDI:8 #0x30, R12
    CMP R12, R5
    BNE vwm_pass
vwm_set_boost:
    LDI:20 #0x00100, R6

vwm_pass:
    LDI:20 #0x001FF, R12
    LDI:32 #0x106AAA00, R0
    JMP @R0

// Hook @ 0x1069F1D4 (hdmi_alpha_enable(dev=R4, enable=R5)): replaces 10B
// 0x400408C0 bit 15 is ACTIVE-LOW (0x0000 = ON, 0x8000 = OFF / Clean HDMI).
video_hdmi_alpha_hook:
    ST RP, @-R15
    ST R4, @-R15
    LDI:32 #video_peek_state, R12
    CALL @R12
    CMP #0x0, R4
    BEQ vha_uninit
    LDI:8 #0x2C, R13
    LD @(R13,R4), R0            // clean_hdmi
    LD @R15+, R4
    LD @R15+, RP
    CMP #0x0, R0
    BEQ vha_stock
    LDI:8 #0x00, R5             // force R5=0 -> 0x8000 (HDMI OSD OFF; rear LCD 0x400400C0 untouched)
    BRA vha_stock
vha_uninit:
    LD @R15+, R4
    LD @R15+, RP
vha_stock:
    CMP #0x0, R5
    BEQ vha_off
    LDI:8 #0x00, R0
    BRA vha_write
vha_off:
    LDI:20 #0x08000, R0
vha_write:
    LDI:32 #0x400408C0, R1
    STH R0, @R1
    RET

// Hook @ 0x10627FE6 (movie_check_4gb_flush): replaces 10B (LDI:32 #0x10629B06,R12; CALL:D @R12; MOV R10,R4)
video_check_4gb_hook:
    MOV R10, R4
    LDI:32 #movie_check_under_4gb, R12
    CALL @R12
    CMP #0x0, R4
    BNE vc4g_done               // still under 0xFCE00000 (4 GiB - 50 MiB)
    ST R4, @-R15
    CALL video_get_state
    LDI:8 #0x28, R13
    LD @(R13,R4), R0            // auto_4gb
    CMP #0x0, R0
    BEQ vc4g_pop
    LDI:8 #0x44, R13
    LD @(R13,R4), R0
    ADDN #1, R0
    ST R0, @(R13,R4)            // seg_count++
    LDI:8 #0x02, R0
    LDI:8 #0x48, R13
    ST R0, @(R13,R4)            // rollover_pending = 2 (closing segment)
vc4g_pop:
    LD @R15+, R4
vc4g_done:
    LDI:32 #0x10627FF0, R12
    JMP @R12

// Hook @ 0x105440A2 (0x030A0002 movie stop-complete callback): replaces 10B
video_stop_done_rollover_hook:
    MOV R8, R4
    LDI:32 #0x1055281A, R12
    CALL @R12
    CALL video_get_state
    LDI:32 #diag_osd_enable, R12
    LD @R12, R12
    CMP #0x0, R12
    BEQ vsdr_chk_roll
    LDI:8 #0x00, R0
    LDI:8 #0xC0, R13
    ST R0, @(R13,R4)            // freeze diag_vsync_rec / diag_enc_rec on stop
vsdr_chk_roll:
    LDI:8 #0x48, R13
    LD @(R13,R4), R0
    CMP #0x2, R0
    BNE vsdr_done
    LDI:8 #0x01, R0
    ST R0, @(R13,R4)            // rollover_pending = 1 -> inject SWR start on next UI poll!
vsdr_done:
    LDI:32 #0x105440AC, R12
    JMP @R12

// ============================================================================
// Shared State & Context Helpers (placed centrally so all CALLs fit disp12)
// ============================================================================

// video_get_state() -> R4 = 0x6A017100 (lazily initialized if magic != "VID1").
// Preserves R2, R3, R5..R11; clobbers R0, R1, R4, R12, R13.
video_get_state:
    LDI:32 #0x6A017100, R4
    LD @R4, R0
    LDI:32 #0x56494431, R1      // "VID1"
    CMP R1, R0
    BEQ vgs_ready

    // Cold-boot initialization (preserve +0x30/+0x34/+0x58..+0x68 if already captured)
    ST R1, @R4                  // +0x00 magic = "VID1"
    LDI:8 #0x00, R0
    LDI:8 #0x04, R13
    ST R0, @(R13,R4)            // +0x04 vid_mode = 0 (Stock Menu)
    LDI:8 #0x08, R13
    ST R0, @(R13,R4)            // +0x08 exp_mode = 0 (Auto P)
    LDI:8 #0x01, R1
    LDI:8 #0x0C, R13
    ST R1, @(R13,R4)            // +0x0C tv_idx = 1 (180d Sync ready)
    LDI:8 #0x10, R13
    ST R0, @(R13,R4)            // +0x10 iso_idx = 0 (AUTO)
    LDI:8 #0x14, R13
    ST R0, @(R13,R4)            // +0x14 ael_frozen = 0
    LDI:20 #0x05161, R1         // 20833 us (1/48s)
    LDI:8 #0x18, R13
    ST R1, @(R13,R4)            // +0x18 frozen_exp_us
    LDI:8 #0x4C, R13
    ST R1, @(R13,R4)            // +0x4C last_ae_exp_us
    LDI:8 #0x50, R13
    ST R1, @(R13,R4)            // +0x50 last_applied_exp_us
    LDI:20 #0x02000, R1         // ISO 100 Q13
    LDI:8 #0x1C, R13
    ST R1, @(R13,R4)            // +0x1C frozen_g_q13
    LDI:8 #0x54, R13
    ST R1, @(R13,R4)            // +0x54 last_applied_g_q13
    LDI:8 #0x20, R13
    ST R0, @(R13,R4)            // +0x20 gamma_mode = 0
    LDI:8 #0x24, R13
    ST R0, @(R13,R4)            // +0x24 mic_mode = 0
    LDI:8 #0x01, R1
    LDI:8 #0x28, R13
    ST R1, @(R13,R4)            // +0x28 auto_4gb = 1 (ON by default)
    LDI:8 #0x2C, R13
    ST R0, @(R13,R4)            // +0x2C clean_hdmi = 0
    LDI:8 #0x38, R13
    ST R0, @(R13,R4)            // +0x38 page2_open = 0
    LDI:8 #0x3C, R13
    ST R0, @(R13,R4)            // +0x3C cursor_row = 0
    LDI:8 #0x40, R13
    ST R0, @(R13,R4)            // +0x40 tune_axis = 0
    LDI:8 #0x44, R13
    ST R0, @(R13,R4)            // +0x44 seg_count = 0
    LDI:8 #0x48, R13
    ST R0, @(R13,R4)            // +0x48 rollover_pending = 0
    LDI:8 #0x6C, R13
    ST R0, @(R13,R4)            // +0x6C in_poll = 0
    LDI:8 #0x70, R13
    ST R0, @(R13,R4)            // +0x70 prev_keys = 0
    LDI:8 #0x74, R13
    ST R0, @(R13,R4)            // +0x74 swallow_mask = 0
    LDI:8 #0x78, R13
    ST R0, @(R13,R4)            // +0x78 swallow_grace = 0
    LDI:8 #0x7C, R13
    ST R0, @(R13,R4)            // +0x7C in_osd = 0
    LDI:8 #0xC0, R13
    ST R0, @(R13,R4)            // +0xC0 diag_rec_active = 0
    LDI:8 #0xC4, R13
    ST R0, @(R13,R4)            // +0xC4 diag_vsync_rec = 0
    LDI:8 #0xC8, R13
    ST R0, @(R13,R4)            // +0xC8 diag_enc_rec = 0
vgs_ready:
    RET

// raw_key_pressed(R4 = key_obj, R5 = key_code) -> R4 = 0/1 bypassing both filmsim & video hooks.
raw_key_pressed:
    ST RP, @-R15
    STM1 (R8,R9)
    MOV R4, R8
    MOV R5, R9
    LDI:8 #0x36, R12
    CMP R12, R9
    BGE rkp_zero
    LDI:8 #0x00, R4
    LDI:32 #0x104B73B2, R12
    JMP @R12
rkp_zero:
    LDI:8 #0x00, R4
    LDM1 (R8,R9)
    LD @R15+, RP
    RET

// video_is_movie_mode() -> R4 = 1 iff camera mode == 0x1E (-MV Movie), else 0.
// Uses canonical firmware mode query 0x104F5C2C(0xC005D9A0) (same as Screen 0x0113 @ 0x10233882
// & Screen 0x0117 @ 0x1040B6D2). Cold-boot safe; preserves R2, R3, R5..R11.
video_is_movie_mode:
    LDI:32 #0xC005DC0C, R12     // CameraParam singleton init flag (0x104F42C6)
    LD @R12, R0
    CMP #0x0, R0
    BEQ vimm_no
    LDI:32 #0xC005D9A0, R4      // CameraParam singleton
    LDI:8 #0x0C, R13
    LD @(R13,R4), R0            // body-state backend pointer
    CMP #0x0, R0
    BEQ vimm_no
    ST RP, @-R15
    ST R2, @-R15
    ST R3, @-R15
    ST R5, @-R15
    ST R6, @-R15
    ST R7, @-R15
    LDI:32 #0x104F5C2C, R12     // cam_mode_get(0xC005D9A0) -> 0x1E strictly in -MV Movie mode
    CALL @R12
    LDI:8 #0x1E, R12
    CMP R12, R4
    BEQ vimm_yes
    LDI:8 #0x00, R4
    BRA vimm_pop
vimm_yes:
    LDI:8 #0x01, R4
vimm_pop:
    LD @R15+, R7
    LD @R15+, R6
    LD @R15+, R5
    LD @R15+, R3
    LD @R15+, R2
    LD @R15+, RP
    RET
vimm_no:
    LDI:8 #0x00, R4
    RET

// video_is_s117_ready() -> R4 = 1 iff inside live shown Screen 0x0117 (vptr == 0x10759280, +0x49 != 0).
// Preserves R2, R3, R5..R11.
video_is_s117_ready:
    LDI:32 #0x6A017100, R1
    LDI:8 #0x30, R13
    LD @(R13,R1), R0
    LDI:32 #0x53313137, R12     // "S117"
    CMP R12, R0
    BNE s117_no
    LDI:8 #0x34, R13
    LD @(R13,R1), R1            // s117_this
    CMP #0x0, R1
    BEQ s117_no
    LD @R1, R0
    LDI:32 #0x10759280, R12     // real Screen 0x0117 primary vptr (0x104083FA)
    CMP R12, R0
    BNE s117_no
    LDI:8 #0x49, R13
    LDUB @(R13,R1), R0          // UiHostClient::m_isShown
    CMP #0x0, R0
    BEQ s117_no
    LDI:8 #0x01, R4
    RET
s117_no:
    LDI:8 #0x00, R4
    RET

// video_is_mv_live() -> R4 = 1 iff in -MV LiveView/Recording home screen (UiController active LV
// + screen is 0 or screen[0x1D] + mode == 0x1E), NOT in Screen 0x0117, FilmSim 0x0113, Playback,
// MENU, INFO Control Panel, or any quick-setting overlay.
// Preserves R2, R3, R5..R11.
video_is_mv_live:
    ST RP, @-R15
    CALL video_is_s117_ready
    CMP #0x0, R4
    BNE mvl_no
    // Respect FilmSim Screen 0x0113 ("CISC" @ 0x6A017070) when filmsim is also enabled
    LDI:32 #0x6A017070, R1
    LD @R1, R0
    LDI:32 #0x43495343, R12     // "CISC"
    CMP R12, R0
    BEQ mvl_no
    // Require UiController (*(u32*)0xC006A8E0):
    //   *(ui_ctrl + 0x3EC) != 0 (LiveViewState active 1..6; 0 in Playback/MENU/OVF)
    //   *(ui_ctrl + 0x9C) == 0 OR *(ui_ctrl + 0x9C) == *(ui_ctrl + 0x114) (screen[0x1D] LV viewfinder)
    LDI:32 #0xC006A8E0, R1
    LD @R1, R1                  // R1 = ui_ctrl
    CMP #0x0, R1
    BEQ mvl_no
    LDI:20 #0x003EC, R13
    LD @(R13,R1), R0
    CMP #0x0, R0
    BEQ mvl_no
    LDI:8 #0x9C, R13
    LD @(R13,R1), R0            // active_screen = *(ui_ctrl + 0x9C)
    CMP #0x0, R0
    BEQ mvl_chk_mode
    LDI:20 #0x00114, R13
    LD @(R13,R1), R12           // screen[0x1D] = *(ui_ctrl + 0x114)
    CMP R12, R0
    BNE mvl_no
mvl_chk_mode:
    CALL video_is_movie_mode
    CMP #0x1, R4
    BNE mvl_no
    LDI:8 #0x01, R4
    LD @R15+, RP
    RET
mvl_no:
    LDI:8 #0x00, R4
    LD @R15+, RP
    RET

// Helper: video_s117_dropdown_open(R4 = s117_this) -> R4 = 1 if a sub-dropdown is active, else 0.
// Calls firmware Screen 0x0117::is_dropdown_open (0x1040C1E4) with R2/R3 preserved.
video_s117_dropdown_open:
    ST RP, @-R15
    ST R2, @-R15
    ST R3, @-R15
    LDI:32 #0x1040C1E4, R12
    CALL @R12
    LD @R15+, R3
    LD @R15+, R2
    LD @R15+, RP
    RET

// ============================================================================
// Disjoint Key Hooks (+0x08 body offsets) & Movie 2/2 / -MV Live Input Poller
// ============================================================================

// video_should_swallow(R4 = key_code) -> R4 = 1 if swallowed by Movie 2/2 or -MV tuning, else 0.
// Preserves R8..R11. Cold-boot & MENU+Power-ON safe: fast-passes non-shortcut keys outside S117.
video_should_swallow:
    ST RP, @-R15
    MOV R4, R2                  // R2 = key_code

    // Context A: Inside ready Screen 0x0117
    CALL video_is_s117_ready
    CMP #0x0, R4
    BEQ vss_not_s117
    CALL video_get_state
    MOV R4, R3                  // R3 = VID_STATE
    BRA vss_in_s117

vss_not_s117:
    // Fast cold-boot / MENU+Power-ON pass-through: outside Screen 0x0117, if VID_STATE is
    // uninitialized OR tune_axis == 0, only ISO(0x21), ERASE(0x26), and AEL(0x15) can ever
    // be swallowed. Return 0 immediately for MENU/OK/4W/SWS/SWR/DOOR with zero firmware calls!
    LDI:32 #video_peek_state, R12
    CALL @R12
    MOV R4, R3                  // R3 = VID_STATE or 0
    CMP #0x0, R3
    BEQ vss_fast_key_chk
    LDI:8 #0x40, R13
    LD @(R13,R3), R0            // tune_axis
    CMP #0x0, R0
    BNE vss_chk_mv
vss_fast_key_chk:
    LDI:8 #0x21, R12            // ISO
    CMP R12, R2
    BEQ vss_chk_mv
    LDI:8 #0x26, R12            // ERASE
    CMP R12, R2
    BEQ vss_chk_mv
    LDI:8 #0x15, R12            // AE-L
    CMP R12, R2
    BEQ vss_chk_mv
    LDI:8 #0x00, R4
    LD @R15+, RP
    RET

vss_in_s117:
    LDI:8 #0x38, R13
    LD @(R13,R3), R0            // page2_open
    CMP #0x0, R0
    BEQ vss_s117_p1

    // Movie 2/2 is open: swallow navigation & value keys (leave SWS/SWR/LV/DISP free!)
    CMP #0x06, R2               // OK
    BEQ vss_p2_yes
    CMP #0x07, R2               // MENU
    BEQ vss_p2_yes
    CMP #0x09, R2               // INFO
    BEQ vss_p2_yes
    LDI:8 #0x11, R12            // 4WU
    CMP R12, R2
    BEQ vss_p2_yes
    LDI:8 #0x12, R12            // 4WD
    CMP R12, R2
    BEQ vss_p2_yes
    LDI:8 #0x13, R12            // 4WR
    CMP R12, R2
    BEQ vss_p2_yes
    LDI:8 #0x14, R12            // 4WL
    CMP R12, R2
    BEQ vss_p2_yes
    LDI:8 #0x16, R12            // GREEN
    CMP R12, R2
    BEQ vss_p2_yes
    LDI:8 #0x26, R12            // ERASE
    CMP R12, R2
    BEQ vss_p2_yes
    LDI:8 #0x2A, R12            // FDL
    CMP R12, R2
    BEQ vss_p2_yes
    LDI:8 #0x2B, R12            // RDL
    CMP R12, R2
    BEQ vss_p2_yes
vss_p2_no:
    LDI:8 #0x00, R4
    LD @R15+, RP
    RET
vss_p2_yes:
    LDI:8 #0x01, R4
    LD @R15+, RP
    RET

vss_s117_p1:
    // On Movie 1/2 (FilmSim-style UX): ONLY swallow ERASE (0x26) when no stock sub-dropdown
    // is open, plus closing grace mask for OK/MENU/ERASE so modal exit never leaks!
    // Stock 4WU/4WD/OK/MENU navigation on Movie 1/2 stays 100% native.
    LDI:8 #0x26, R12
    CMP R12, R2
    BNE vss_chk_grace
    LDI:8 #0x34, R13
    LD @(R13,R3), R4            // s117_this
    CALL video_s117_dropdown_open
    CMP #0x0, R4
    BEQ vss_p2_yes
    BRA vss_p2_no

vss_chk_grace:
    LDI:8 #0x74, R13
    LD @(R13,R3), R0            // swallow_mask
    LDI:8 #0x78, R13
    LD @(R13,R3), R12           // swallow_grace
    OR R12, R0
    CMP #0x0, R0
    BEQ vss_p2_no
    CMP #0x06, R2               // OK
    BEQ vss_p2_yes
    CMP #0x07, R2               // MENU
    BEQ vss_p2_yes
    LDI:8 #0x26, R12            // ERASE
    CMP R12, R2
    BEQ vss_p2_yes
    BRA vss_p2_no

vss_chk_mv:
    // Context B: Live -MV viewfinder / recording home screen (screen 0x1D)
    CALL video_is_mv_live
    CMP #0x0, R4
    BEQ vss_self_heal

    // Always swallow idle -MV shortcut buttons: ISO (0x21), ERASE (0x26), AE-L (0x15)
    LDI:8 #0x21, R12            // ISO button
    CMP R12, R2
    BEQ vss_yes
    LDI:8 #0x26, R12            // ERASE button
    CMP R12, R2
    BEQ vss_yes
    LDI:8 #0x15, R12            // AE-L button
    CMP R12, R2
    BEQ vss_yes

    // When tune_axis != 0 (live ISO or Tv tuning active), swallow L/R/FDL/GREEN/OK ONLY.
    // Rear Dial (0x2B RDL) is NEVER swallowed in -MV so it stays 100% dedicated to Aperture!
    CMP #0x0, R3
    BEQ vss_no
    LDI:8 #0x40, R13
    LD @(R13,R3), R0
    CMP #0x0, R0
    BEQ vss_no
    CMP #0x06, R2               // OK exits tuning
    BEQ vss_yes
    LDI:8 #0x13, R12            // 4WR
    CMP R12, R2
    BEQ vss_yes
    LDI:8 #0x14, R12            // 4WL
    CMP R12, R2
    BEQ vss_yes
    LDI:8 #0x16, R12            // GREEN resets axis
    CMP R12, R2
    BEQ vss_yes
    LDI:8 #0x2A, R12            // FDL (Front Dial only!)
    CMP R12, R2
    BEQ vss_yes
    BRA vss_no

vss_self_heal:
    CMP #0x0, R3
    BEQ vss_no
    LDI:8 #0x00, R0
    LDI:8 #0x38, R13
    ST R0, @(R13,R3)            // page2_open = 0
    LDI:8 #0x40, R13
    ST R0, @(R13,R3)            // tune_axis = 0
    LDI:8 #0x74, R13
    ST R0, @(R13,R3)
    LDI:8 #0x78, R13
    ST R0, @(R13,R3)

vss_no:
    LDI:8 #0x00, R4
    LD @R15+, RP
    RET
vss_yes:
    LDI:8 #0x01, R4
    LD @R15+, RP
    RET

// Poll bit helper: checks raw_key_pressed(R8, R5), sets bit R6 in R10 if pressed.
vpi_bit:
    ST RP, @-R15
    ST R6, @-R15
    MOV R8, R4
    CALL raw_key_pressed
    LD @R15+, R6
    CMP #0x0, R4
    BEQ vpib_out
    LDI:8 #0x01, R0
    CMP #0x0, R6
    BEQ vpib_or
vpib_sh:
    LSL #1, R0
    ADDN2 #-1, R6
    CMP #0x0, R6
    BNE vpib_sh
vpib_or:
    OR R0, R10
vpib_out:
    LD @R15+, RP
    RET

// video_poll_check(R4 = key_obj): runs strictly on UI thread via key_is_rising body.
video_poll_check:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    MOV R4, R8                  // R8 = key_obj
    CALL video_get_state
    MOV R4, R9                  // R9 = VID_STATE

    LDI:8 #0x6C, R13
    LD @(R13,R9), R0
    LDI:32 #0x56504F4C, R1      // "VPOL"
    CMP R1, R0
    BNE vpc_enter_poll
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET
vpc_enter_poll:
    ST R1, @(R13,R9)            // in_poll = "VPOL"

    // Check active context: 1 = Screen 0x0117, 2 = -MV live, 0 = neither
    CALL video_is_s117_ready
    CMP #0x0, R4
    BNE vpc_in_s117
    CALL video_is_mv_live
    CMP #0x0, R4
    BEQ vpc_inactive
    LDI:8 #0x02, R11            // context = 2 (-MV live)
    BRA vpc_scan
vpc_in_s117:
    LDI:8 #0x01, R11            // context = 1 (Screen 0x0117)
    BRA vpc_scan

vpc_inactive:
    LDI:8 #0x00, R0
    LDI:8 #0x70, R13
    ST R0, @(R13,R9)            // clear prev_keys outside active contexts
    LDI:8 #0x74, R13
    ST R0, @(R13,R9)
    LDI:8 #0x78, R13
    ST R0, @(R13,R9)
    LDI:8 #0x6C, R13
    ST R0, @(R13,R9)            // in_poll = 0
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

vpc_scan:
    // Build 12-bit debounced raw key mask in R10:
    //  b0=ERASE(0x26), b1=4WU(0x11), b2=4WD(0x12), b3=4WL(0x14), b4=4WR(0x13),
    //  b5=OK(0x06), b6=MENU(0x07), b7=GREEN(0x16), b8=ISO(0x21), b9=AEL(0x15),
    //  b10=FDL(0x2A), b11=RDL(0x2B)
    LDI:8 #0x00, R10
    LDI:8 #0x26, R5
    LDI:8 #0x00, R6
    CALL vpi_bit
    LDI:8 #0x11, R5
    LDI:8 #0x01, R6
    CALL vpi_bit
    LDI:8 #0x12, R5
    LDI:8 #0x02, R6
    CALL vpi_bit
    LDI:8 #0x14, R5
    LDI:8 #0x03, R6
    CALL vpi_bit
    LDI:8 #0x13, R5
    LDI:8 #0x04, R6
    CALL vpi_bit
    LDI:8 #0x06, R5
    LDI:8 #0x05, R6
    CALL vpi_bit
    LDI:8 #0x07, R5
    LDI:8 #0x06, R6
    CALL vpi_bit
    LDI:8 #0x16, R5
    LDI:8 #0x07, R6
    CALL vpi_bit
    LDI:8 #0x21, R5
    LDI:8 #0x08, R6
    CALL vpi_bit
    LDI:8 #0x15, R5
    LDI:8 #0x09, R6
    CALL vpi_bit

    // Read signed 8-bit Front Dial delta *(int8_t*)(key_obj + 0x0D) (0x10596718..754):
    //   > 0 (Clockwise / Right)        -> b10 (0x0400) = FDL_RIGHT (+1)
    //   < 0 (Counter-Clockwise / Left) -> b11 (0x0800) = FDL_LEFT  (-1)
    LDI:8 #0x0D, R13
    LDUB @(R13,R8), R0
    EXTSB R0
    CMP #0x0, R0
    BEQ vpc_chk_rdl
    BLT vpc_fdl_left
    LDI:20 #0x00400, R0
    OR R0, R10
    BRA vpc_chk_rdl
vpc_fdl_left:
    LDI:20 #0x00800, R0
    OR R0, R10

vpc_chk_rdl:
    // Read signed 8-bit Rear Dial delta *(int8_t*)(key_obj + 0x0E) (used ONLY in Movie 2/2 modal;
    // ignored & unswallowed in -MV so Rear Dial always controls Aperture cleanly!):
    //   > 0 (Clockwise / Right)        -> b12 (0x1000) = RDL_RIGHT (+1)
    //   < 0 (Counter-Clockwise / Left) -> b13 (0x2000) = RDL_LEFT  (-1)
    LDI:8 #0x0E, R13
    LDUB @(R13,R8), R0
    EXTSB R0
    CMP #0x0, R0
    BEQ vpc_grace_upd
    BLT vpc_rdl_left
    LDI:20 #0x01000, R0
    OR R0, R10
    BRA vpc_grace_upd
vpc_rdl_left:
    LDI:20 #0x02000, R0
    OR R0, R10

vpc_grace_upd:

    // Update swallow_grace & swallow_mask
    LDI:8 #0x74, R13
    LD @(R13,R9), R0            // old swallow_mask
    LDI:8 #0x78, R13
    ST R0, @(R13,R9)            // swallow_grace = old swallow_mask
    AND R10, R0                 // keep bits still held
    LDI:8 #0x74, R13
    ST R0, @(R13,R9)

    // rising = R10 & ~prev_keys -> R10; store curr into prev_keys
    LDI:8 #0x70, R13
    LD @(R13,R9), R0
    ST R10, @(R13,R9)
    LDI:32 #0xFFFFFFFF, R1
    EOR R1, R0
    AND R0, R10                 // R10 = rising edge mask
    CMP #0x0, R10
    BEQ vpc_early_done

    CMP #0x1, R11
    BEQ vpc_handle_s117
    LDI:32 #vpc_handle_mv, R12
    JMP @R12

vpc_early_done:
    LDI:8 #0x00, R0
    LDI:8 #0x6C, R13
    ST R0, @(R13,R9)
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// ---- Context 1: Screen 0x0117 (FilmSim-style ERASE modal Movie 2/2) ----
vpc_handle_s117:
    LDI:8 #0x38, R13
    LD @(R13,R9), R0            // page2_open
    CMP #0x0, R0
    BNE vpc_p2_keys

    // Currently on Movie 1/2: single-button ERASE (b0=1) opens Movie 2/2 when no sub-dropdown is open
    LDI:8 #0x01, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vpc_early_done
    LDI:8 #0x34, R13
    LD @(R13,R9), R4            // s117_this
    CALL video_s117_dropdown_open
    CMP #0x0, R4
    BNE vpc_early_done
    LDI:8 #0x00, R0
    LDI:8 #0x3C, R13
    ST R0, @(R13,R9)            // cursor_row = 0
    LDI:8 #0x01, R0
    LDI:8 #0x38, R13
    ST R0, @(R13,R9)            // page2_open = 1
    LDI:32 #video_refresh_live_osd, R12
    CALL @R12
    BRA vpc_s117_done

vpc_p2_keys:
    // Movie 2/2 active: ERASE(b0=0x01), OK(b5=0x20), MENU(b6=0x40) return to Movie 1/2
    LDI:8 #0x61, R12
    AND R10, R12
    CMP #0x0, R12
    BNE vpc_close_p2

    // 4WU (b1=0x02): wrap 0 -> 6 inside modal
    LDI:8 #0x02, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vpc_p2_chk_dn
    LDI:8 #0x3C, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BNE vpc_p2_up_dec
    LDI:8 #0x06, R0
    BRA vpc_p2_up_st
vpc_p2_up_dec:
    ADDN2 #-1, R0
vpc_p2_up_st:
    ST R0, @(R13,R9)
    BRA vpc_p2_redraw

vpc_p2_chk_dn:
    // 4WD (b2=0x04): wrap 6 -> 0 inside modal
    LDI:8 #0x04, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vpc_p2_chk_lr
    LDI:8 #0x3C, R13
    LD @(R13,R9), R0
    CMP #0x6, R0
    BLT vpc_p2_dn_inc
    LDI:8 #0x00, R0
    BRA vpc_p2_dn_st
vpc_p2_dn_inc:
    ADDN #1, R0
vpc_p2_dn_st:
    ST R0, @(R13,R9)
    BRA vpc_p2_redraw

vpc_close_p2:
    LDI:8 #0x00, R0
    LDI:8 #0x38, R13
    ST R0, @(R13,R9)            // page2_open = 0
    LDI:8 #0x61, R0             // swallow grace mask for OK/MENU/ERASE
    LDI:8 #0x74, R13
    ST R0, @(R13,R9)
    LDI:8 #0x78, R13
    ST R0, @(R13,R9)
    // Trigger native Screen 0x0117 full redraw: widget_invalidate_all(*(s117_this+0x64)) + ui_screen_request_redraw
    LDI:8 #0x34, R13
    LD @(R13,R9), R8            // R8 = s117_this
    CMP #0x0, R8
    BEQ vpc_s117_done
    LDI:8 #0x64, R13
    LD @(R13,R8), R4
    CMP #0x0, R4
    BEQ vpc_req_rd
    LDI:32 #widget_invalidate_all, R12
    CALL @R12
vpc_req_rd:
    MOV R8, R4
    LDI:32 #ui_screen_request_redraw, R12
    CALL @R12
    BRA vpc_s117_done

vpc_p2_chk_lr:
    // GREEN (b7=0x80): reset highlighted row to default
    LDI:8 #0x80, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vpc_p2_step
    LDI:8 #0x3C, R13
    LD @(R13,R9), R4
    LDI:8 #0x00, R5             // dir = 0 -> reset
    CALL video_adjust_row
    BRA vpc_p2_redraw

vpc_p2_step:
    // Left / FDL_LEFT / RDL_LEFT: b3(0x08) | b11(0x800) | b13(0x2000) = 0x2808 -> dir = -1
    LDI:20 #0x02808, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vpc_p2_right
    LDI:8 #0x3C, R13
    LD @(R13,R9), R4
    LDI:8 #0xFF, R5
    EXTSB R5                    // dir = -1
    CALL video_adjust_row
    BRA vpc_p2_redraw

vpc_p2_right:
    // Right / FDL_RIGHT / RDL_RIGHT: b4(0x10) | b10(0x400) | b12(0x1000) = 0x1410 -> dir = +1
    LDI:20 #0x01410, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vpc_s117_done
    LDI:8 #0x3C, R13
    LD @(R13,R9), R4
    LDI:8 #0x01, R5             // dir = +1
    CALL video_adjust_row

vpc_p2_redraw:
    LDI:32 #video_refresh_live_osd, R12
    CALL @R12

vpc_s117_done:
    LDI:8 #0x00, R0
    LDI:8 #0x6C, R13
    ST R0, @(R13,R9)
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// ---- Context 2: Live -MV Viewfinder / Recording Shortcuts ----
vpc_handle_mv:
    // 1) AE-L (b9 = 0x200): instant exposure freeze / unfreeze (even mid-recording!)
    LDI:20 #0x00200, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vmv_chk_iso
    LDI:8 #0x14, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BNE vmv_unfreeze
    // Snapshot current applied shutter & gain for zero-jump freeze
    LDI:8 #0x50, R13
    LD @(R13,R9), R1
    LDI:8 #0x18, R13
    ST R1, @(R13,R9)            // frozen_exp_us
    LDI:8 #0x54, R13
    LD @(R13,R9), R1
    LDI:8 #0x1C, R13
    ST R1, @(R13,R9)            // frozen_g_q13
    LDI:8 #0x01, R0
    LDI:8 #0x14, R13
    ST R0, @(R13,R9)            // ael_frozen = 1
    BRA vmv_osd
vmv_unfreeze:
    LDI:8 #0x00, R0
    LDI:8 #0x14, R13
    ST R0, @(R13,R9)            // ael_frozen = 0
    BRA vmv_osd

vmv_chk_iso:
    // 2) ISO button (b8 = 0x100): toggle tune_axis between 1 (ISO) and 0
    LDI:20 #0x00100, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vmv_chk_erase
    LDI:8 #0x40, R13
    LD @(R13,R9), R0
    CMP #0x1, R0
    BEQ vmv_axis_off
    LDI:8 #0x01, R0
    ST R0, @(R13,R9)
    BRA vmv_osd

vmv_chk_erase:
    // 3) ERASE button (b0 = 0x01): toggle tune_axis between 2 (Tv) and 0
    LDI:8 #0x01, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vmv_chk_tune
    LDI:8 #0x40, R13
    LD @(R13,R9), R0
    CMP #0x2, R0
    BEQ vmv_axis_off
    LDI:8 #0x02, R0
    ST R0, @(R13,R9)
    // Auto-promote exp_mode from Auto P (0) / Av (1) -> Cinema TAv (2) when tuning Tv
    LDI:8 #0x08, R13
    LD @(R13,R9), R1
    CMP #0x2, R1
    BGE vmv_osd
    LDI:8 #0x02, R1
    ST R1, @(R13,R9)
    BRA vmv_osd

vmv_axis_off:
    LDI:8 #0x00, R0
    LDI:8 #0x40, R13
    ST R0, @(R13,R9)
    BRA vmv_osd

vmv_chk_tune:
    LDI:8 #0x40, R13
    LD @(R13,R9), R1            // R1 = tune_axis (1=ISO row 3, 2=Tv row 2)
    CMP #0x0, R1
    BEQ vpc_clear_done

    // OK (b5=0x20) exits tuning
    LDI:8 #0x20, R12
    AND R10, R12
    CMP #0x0, R12
    BNE vmv_axis_off

    // Map tune_axis -> Movie 2/2 row index: axis 1 (ISO) -> row 3, axis 2 (Tv) -> row 2
    LDI:8 #0x03, R4
    CMP #0x1, R1
    BEQ vmv_row_mapped
    LDI:8 #0x02, R4
vmv_row_mapped:
    // GREEN (b7=0x80) -> reset axis
    LDI:8 #0x80, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vmv_tune_l
    LDI:8 #0x00, R5
    CALL video_adjust_row
    BRA vmv_osd
vmv_tune_l:
    // Front Dial Left ONLY (+ 4WL): b3(0x08) | b11(0x800) = 0x0808 -> dir = -1
    LDI:20 #0x00808, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vmv_tune_r
    LDI:8 #0xFF, R5
    EXTSB R5
    CALL video_adjust_row
    BRA vmv_osd
vmv_tune_r:
    // Front Dial Right ONLY (+ 4WR): b4(0x10) | b10(0x400) = 0x0410 -> dir = +1
    LDI:20 #0x00410, R12
    AND R10, R12
    CMP #0x0, R12
    BEQ vpc_clear_done
    LDI:8 #0x01, R5
    CALL video_adjust_row

vmv_osd:
    LDI:32 #video_refresh_live_osd, R12
    CALL @R12

vpc_clear_done:
    LDI:8 #0x00, R0
    LDI:8 #0x6C, R13
    ST R0, @(R13,R9)            // in_poll = 0
vpc_exit:
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// video_adjust_row(R4 = row 0..6, R5 = dir (-1 / 0=reset / +1)), R9 = VID_STATE
video_adjust_row:
    ST RP, @-R15
    // Row 0: vid_mode (+0x04, 0..3, default 0)
    CMP #0x0, R4
    BNE var_r1
    LDI:8 #0x04, R13
    LDI:8 #0x03, R6             // max = 3
    LDI:8 #0x00, R7             // def = 0
    BRA var_apply
var_r1:
    // Row 1: exp_mode (+0x08, 0..3, default 0)
    CMP #0x1, R4
    BNE var_r2
    LDI:8 #0x08, R13
    LDI:8 #0x03, R6
    LDI:8 #0x00, R7
    CALL var_cycle
    // When switching to Cinema TAv (2), ensure tv_idx >= 1 (180d) & iso_idx = 0 (AUTO)
    LDI:8 #0x08, R13
    LD @(R13,R9), R0
    CMP #0x2, R0
    BNE var_r1_m
    LDI:8 #0x01, R1
    LDI:8 #0x0C, R13
    ST R1, @(R13,R9)
    LDI:8 #0x00, R1
    LDI:8 #0x10, R13
    ST R1, @(R13,R9)
    LD @R15+, RP
    RET
var_r1_m:
    // When switching to Manual M (3) with ISO AUTO, seed ISO 200 (idx 3)
    CMP #0x3, R0
    BNE var_ret
    LDI:8 #0x10, R13
    LD @(R13,R9), R1
    CMP #0x0, R1
    BNE var_ret
    LDI:8 #0x03, R1
    ST R1, @(R13,R9)
    LD @R15+, RP
    RET
var_r2:
    // Row 2: tv_idx (+0x0C, 0..19, default 1 = 180d)
    CMP #0x2, R4
    BNE var_r3
    LDI:8 #0x0C, R13
    LDI:8 #0x13, R6             // max = 19
    LDI:8 #0x01, R7             // def = 1 (180d)
    BRA var_apply
var_r3:
    // Row 3: iso_idx (+0x10, 0..15, default 0 = AUTO)
    CMP #0x3, R4
    BNE var_r4
    LDI:8 #0x10, R13
    LDI:8 #0x0F, R6             // max = 15
    LDI:8 #0x00, R7             // def = 0
    BRA var_apply
var_r4:
    // Row 4: gamma_mode (+0x20, 0..2, default 0)
    CMP #0x4, R4
    BNE var_r5
    LDI:8 #0x20, R13
    LDI:8 #0x02, R6
    LDI:8 #0x00, R7
    BRA var_apply
var_r5:
    // Row 5: mic_mode (+0x24, 0..5, default 0)
    CMP #0x5, R4
    BNE var_r6
    LDI:8 #0x24, R13
    LDI:8 #0x05, R6
    LDI:8 #0x00, R7
    BRA var_apply
var_r6:
    // Row 6: packed (auto_4gb << 1) | clean_hdmi (0..3, default 2 = 4GB:ON HDMI:OSD)
    LDI:8 #0x28, R13
    LD @(R13,R9), R0
    LSL #1, R0
    LDI:8 #0x2C, R13
    LD @(R13,R9), R1
    OR R1, R0
    CMP #0x0, R5
    BNE var_r6_step
    LDI:8 #0x02, R0             // reset: 4GB=1, CleanHDMI=0
    BRA var_r6_store
var_r6_step:
    ADDN R5, R0
    AND R0, R0
    CMP #0x0, R0
    BGE var_r6_hi
    LDI:8 #0x03, R0
    BRA var_r6_store
var_r6_hi:
    CMP #0x3, R0
    BLE var_r6_store
    LDI:8 #0x00, R0
var_r6_store:
    MOV R0, R1
    LSR #1, R1
    LDI:8 #0x01, R12
    AND R12, R1
    LDI:8 #0x28, R13
    ST R1, @(R13,R9)            // auto_4gb
    AND R12, R0
    LDI:8 #0x2C, R13
    ST R0, @(R13,R9)            // clean_hdmi
var_ret:
    LD @R15+, RP
    RET

var_apply:
    CALL var_cycle
    LD @R15+, RP
    RET

// var_cycle: R13=state field offset, R5=dir, R6=max, R7=default, R9=VID_STATE
var_cycle:
    CMP #0x0, R5
    BNE vc_step
    ST R7, @(R13,R9)
    RET
vc_step:
    LD @(R13,R9), R0
    ADDN R5, R0
    CMP #0x0, R0
    BGE vc_chk_hi
    MOV R6, R0
    ST R0, @(R13,R9)
    RET
vc_chk_hi:
    CMP R6, R0
    BLE vc_ok
    LDI:8 #0x00, R0
vc_ok:
    ST R0, @(R13,R9)
    RET

// ---- The 4 Disjoint Key Body Hooks (+0x08 into key_is_*) ----

// 1) 0x104B73AA (key_is_pressed + 8): stack has (R8, R9, RP), R8=key_obj, R9=key_code
video_key_pressed_body:
    LDI:32 #0x6A01716C, R12
    LD @R12, R0
    LDI:32 #0x56504F4C, R1      // "VPOL" re-entrancy pass-through
    CMP R1, R0
    BEQ vkpb_pass
    MOV R9, R4
    CALL video_should_swallow
    CMP #0x0, R4
    BEQ vkpb_pass
    LDI:8 #0x00, R4
    LDM1 (R8,R9)
    LD @R15+, RP
    RET
vkpb_pass:
    LDI:8 #0x36, R12
    CMP R12, R9
    BGE vkpb_zero
    LDI:8 #0x00, R4
    LDI:32 #0x104B73B2, R12
    JMP @R12
vkpb_zero:
    LDI:8 #0x00, R4
    LDM1 (R8,R9)
    LD @R15+, RP
    RET

// 2) 0x104B7456 (key_is_rising + 8): stack has (R8, RP), R4=key_obj, R5=key_code
video_key_rising_body:
    ST R4, @-R15
    ST R5, @-R15
    CALL video_poll_check

    // Check 4 GiB seamless rollover SWR (0x01) pulse injection
    LD @R15, R5
    CMP #0x1, R5
    BNE vkrb_chk_sw
    LDI:32 #0x6A017148, R12     // &rollover_pending
    LD @R12, R0
    CMP #0x1, R0
    BNE vkrb_chk_sw
    LDI:8 #0x00, R0
    ST R0, @R12                 // consume 1-shot SWR auto-restart pulse
    LD @R15+, R5
    LD @R15+, R4
    LDI:8 #0x01, R4
    LD @R15+, R8
    LD @R15+, RP
    RET

vkrb_chk_sw:
    MOV R5, R4
    CALL video_should_swallow
    CMP #0x0, R4
    BEQ vkrb_pass
    LD @R15+, R5
    LD @R15+, R4
    LDI:8 #0x00, R4
    LD @R15+, R8
    LD @R15+, RP
    RET
vkrb_pass:
    LD @R15+, R5
    LD @R15+, R4
    MOV R4, R8
    LDI:8 #0x36, R12
    CMP R12, R5
    BGE vkrb_zero
    MOV R5, R4
    LDI:32 #key_lookup, R12
    CALL @R12
    LDI:32 #0x104B745E, R12
    JMP @R12
vkrb_zero:
    LDI:8 #0x00, R4
    LD @R15+, R8
    LD @R15+, RP
    RET

// 3) 0x104B7484 (key_is_falling + 8): stack has (R8, RP), R4=key_obj, R5=key_code
video_key_falling_body:
    ST R4, @-R15
    ST R5, @-R15
    MOV R5, R4
    CALL video_should_swallow
    CMP #0x0, R4
    BEQ vkfb_pass
    LD @R15+, R5
    LD @R15+, R4
    LDI:8 #0x00, R4
    LD @R15+, R8
    LD @R15+, RP
    RET
vkfb_pass:
    LD @R15+, R5
    LD @R15+, R4
    MOV R4, R8
    LDI:8 #0x36, R12
    CMP R12, R5
    BGE vkfb_zero
    MOV R5, R4
    LDI:32 #key_lookup, R12
    CALL @R12
    LDI:32 #0x104B748C, R12
    JMP @R12
vkfb_zero:
    LDI:8 #0x00, R4
    LD @R15+, R8
    LD @R15+, RP
    RET

// 4) 0x104B74B2 (key_is_repeat + 8): stack has (R8, RP), R4=key_obj, R5=key_code
video_key_repeat_body:
    ST R4, @-R15
    ST R5, @-R15
    MOV R5, R4
    CALL video_should_swallow
    CMP #0x0, R4
    BEQ vkrp_pass
    LD @R15+, R5
    LD @R15+, R4
    LDI:8 #0x00, R4
    LD @R15+, R8
    LD @R15+, RP
    RET
vkrp_pass:
    LD @R15+, R5
    LD @R15+, R4
    MOV R4, R8
    LDI:8 #0x36, R12
    CMP R12, R5
    BGE vkrp_zero
    MOV R5, R4
    LDI:32 #key_lookup, R12
    CALL @R12
    LDI:32 #0x104B74BA, R12
    JMP @R12
vkrp_zero:
    LDI:8 #0x00, R4
    LD @R15+, R8
    LD @R15+, RP
    RET

// 5) 0x104B74D8 (key_get_value): replaces 8B prologue (1781 8fc0 8b48 8b59)
// Swallows signed dial delta (returns 0) ONLY when video_should_swallow(key_code) == 1
// (e.g. Front Dial 0x2A during -MV tuning or Movie 2/2; Rear Dial 0x2B passes through in -MV!).
video_key_get_value_hook:
    ST RP, @-R15
    STM1 (R8,R9)
    MOV R4, R8
    MOV R5, R9
    LDI:32 #0x6A01716C, R12
    LD @R12, R0
    LDI:32 #0x56504F4C, R1      // "VPOL" re-entrancy pass-through
    CMP R1, R0
    BEQ vkgv_pass
    MOV R9, R4
    CALL video_should_swallow
    CMP #0x0, R4
    BEQ vkgv_pass
    LDI:8 #0x00, R4
    LDM1 (R8,R9)
    LD @R15+, RP
    RET
vkgv_pass:
    LDI:32 #0x104B74E0, R12
    JMP @R12

// ============================================================================
// OSD Renderer: Movie 2/2 Page (Screen 0x0117) & Live -MV Status / 2.39:1 Guides
// ============================================================================

video_update_osd_geom:
    ST RP, @-R15
    STM1 (R8,R9,R10)
    LDI:32 #0x6A017100, R10
    LDI:32 #lcd_dma_get_osd_stride, R12
    CALL @R12
    LDI:20 #0x00280, R12
    CMP R12, R4
    BGE vuog_w_ok
    MOV R12, R4
vuog_w_ok:
    MOV R4, R8
    LDI:32 #lcd_dma_get_osd_height, R12
    CALL @R12
    LDI:20 #0x001E0, R12
    CMP R12, R4
    BGE vuog_h_ok
    MOV R12, R4
vuog_h_ok:
    MOV R4, R9
    LDI:32 #lcd_dma_get_osd_pitch, R12
    CALL @R12
    CMP R8, R4
    BGE vuog_p_ok
    MOV R8, R4
vuog_p_ok:
    LDI:8 #0x64, R13
    ST R4, @(R13,R10)           // live_pitch
    MOV R8, R0
    LSL #15, R0
    LSL #1, R0
    OR R9, R0
    LDI:8 #0x68, R13
    ST R0, @(R13,R10)           // live_wh
    LDM1 (R8,R9,R10)
    LD @R15+, RP
    RET

// video_fill_rows(R4=fb_ptr, R5=y_start, R6=num_rows, R7=fill_word32)
video_fill_rows:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    LDI:32 #0x6A017100, R1
    LDI:8 #0x64, R13
    LD @(R13,R1), R9            // live_pitch
    LDI:8 #0x68, R13
    LD @(R13,R1), R10
    LSR #15, R10
    LSR #1, R10
    LSR #2, R10                 // words per row = live_w / 4
    MOV R4, R8
    CMP #0x0, R5
    BEQ vfr_chk
vfr_skip:
    ADDN R9, R8
    ADDN2 #-1, R5
    CMP #0x0, R5
    BNE vfr_skip
vfr_chk:
    CMP #0x0, R6
    BEQ vfr_done
vfr_row:
    MOV R10, R12
    MOV R8, R11
vfr_col:
    ST R7, @R11
    ADDN #4, R11
    ADDN2 #-1, R12
    CMP #0x0, R12
    BNE vfr_col
    ADDN R9, R8
    ADDN2 #-1, R6
    CMP #0x0, R6
    BNE vfr_row
vfr_done:
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// video_blackout_rows(R4=fb_ptr, R5=y_start, R6=num_rows):
// Replaces transparent pixels (0x7F real hardware chroma-key @ 0x107C09DC+0x7F*6, 0x00)
// AND semi-transparent black grid/box pixels (0x10 @ 0x107C0A3C: Y=0, b4=1) with steady
// 100% opaque pure black (CLUT 0xC1 @ 0x107C0E62: Y=1, Cb=127, Cr=128, b3=0 no-blink,
// b4=0 opaque, b5=0xFF) while preserving native opaque OSD icons, histogram curve & level!
video_blackout_rows:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    LDI:32 #0x6A017100, R1
    LDI:8 #0x64, R13
    LD @(R13,R1), R9            // live_pitch
    LDI:8 #0x68, R13
    LD @(R13,R1), R10
    LSR #15, R10
    LSR #1, R10
    LSR #2, R10                 // words per row = live_w / 4
    LDI:32 #0xC1C1C1C1, R7      // 4x CLUT 0xC1 (steady non-blinking 100% opaque pure black)
    LDI:32 #0x7F7F7F7F, R2      // 4x CLUT 0x7F (100% transparent OSD background)
    LDI:8 #0xC1, R1
    LDI:8 #0x7F, R3
    MOV R4, R8
    CMP #0x0, R5
    BEQ vbr_chk
vbr_skip:
    ADDN R9, R8
    ADDN2 #-1, R5
    CMP #0x0, R5
    BNE vbr_skip
vbr_chk:
    LDI:8 #0x10, R4             // CLUT 0x10 (50% semi-transparent black grid/box)
    LDI:32 #0x10101010, R5      // 4x CLUT 0x10 fast path
    CMP #0x0, R6
    BEQ vbr_done
vbr_row:
    MOV R10, R12
    MOV R8, R11
vbr_col:
    LD @R11, R0
    CMP R2, R0
    BEQ vbr_fill4
    CMP R5, R0
    BEQ vbr_fill4
    CMP #0x0, R0
    BNE vbr_partial
vbr_fill4:
    ST R7, @R11
    BRA vbr_next_w
vbr_partial:
    LDUB @R11, R0
    CMP R3, R0
    BEQ vbr_w0
    CMP R4, R0
    BEQ vbr_w0
    CMP #0x0, R0
    BNE vbr_b1
vbr_w0:
    STB R1, @R11
vbr_b1:
    LDI:8 #0x01, R13
    LDUB @(R13,R11), R0
    CMP R3, R0
    BEQ vbr_w1
    CMP R4, R0
    BEQ vbr_w1
    CMP #0x0, R0
    BNE vbr_b2
vbr_w1:
    STB R1, @(R13,R11)
vbr_b2:
    LDI:8 #0x02, R13
    LDUB @(R13,R11), R0
    CMP R3, R0
    BEQ vbr_w2
    CMP R4, R0
    BEQ vbr_w2
    CMP #0x0, R0
    BNE vbr_b3
vbr_w2:
    STB R1, @(R13,R11)
vbr_b3:
    LDI:8 #0x03, R13
    LDUB @(R13,R11), R0
    CMP R3, R0
    BEQ vbr_w3
    CMP R4, R0
    BEQ vbr_w3
    CMP #0x0, R0
    BNE vbr_next_w
vbr_w3:
    STB R1, @(R13,R11)
vbr_next_w:
    ADDN #4, R11
    ADDN2 #-1, R12
    CMP #0x0, R12
    BNE vbr_col
    ADDN R9, R8
    ADDN2 #-1, R6
    CMP #0x0, R6
    BNE vbr_row
vbr_done:
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// video_draw_str(R8=fb_ptr, R9=VID_STATE, R5=str, R6=x_cell, R7=y_cell, R0=fg, R1=bg)
video_draw_str:
    ST RP, @-R15
    ADDSP #-0x018
    ST R8, @R15
    LDI:8 #0x64, R13
    LD @(R13,R9), R2
    LDI:8 #0x06, R13
    STH R2, @(R13,R15)
    LDI:8 #0x68, R13
    LD @(R13,R9), R2
    LDI:20 #0x0FFFF, R12
    AND R12, R2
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

// Refresh live OSD immediately after key actions
video_refresh_live_osd:
    ST RP, @-R15
    LDI:32 #video_get_state, R12
    CALL @R12
    LDI:8 #0x60, R13
    LD @(R13,R4), R0
    LDI:32 #0x56464231, R12     // "VFB1"
    CMP R12, R0
    BNE vrlo_done
    LDI:8 #0x5C, R13
    LD @(R13,R4), R5            // last_fb_ptr
    LDI:8 #0x58, R13
    LD @(R13,R4), R4            // last_hw_disp
    CMP #0x0, R5
    BEQ vrlo_done
    CALL video_osd_addr_hook
vrlo_done:
    LD @R15+, RP
    RET

// Helper to draw one Movie 2/2 row: R4=row_idx(0..6), R6=label_str, R7=val_str
vp2_draw_row:
    ST RP, @-R15
    MOV R4, R11                 // R11 = row_idx
    LDI:8 #0x3C, R13
    LD @(R13,R9), R0            // cursor_row
    CMP R11, R0
    BEQ vp2_sel
    LDI:8 #0x20, R2             // ' '
    BRA vp2_fmt
vp2_sel:
    LDI:8 #0x3E, R2             // '>'
vp2_fmt:
    ADDSP #-0x008
    ST R7, @R15
    MOV R6, R7
    MOV R2, R6
    LDI:32 #0x6A017180, R4      // line_buf
    LDI:32 #fmt_p2_row, R5
    LDI:32 #sprintf, R12
    CALL @R12
    ADDSP #0x008

    LDI:32 #0x6A017180, R5
    LDI:8 #0x00, R6
    MOV R11, R7
    ADDN #1, R7                 // y_cell = 1 + row_idx (rows 1..7)
    LDI:8 #0x3C, R13
    LD @(R13,R9), R0
    CMP R11, R0
    BEQ vp2_hl
    LDI:8 #0xFF, R0             // white text
    LDI:8 #0x7F, R1             // dark slate bg
    BRA vp2_go
vp2_hl:
    LDI:8 #0x14, R0             // Pentax yellow highlight
    LDI:8 #0x2E, R1             // highlighted bar bg
vp2_go:
    CALL video_draw_str
    LD @R15+, RP
    RET

// Hook @ 0x1069D482 (lcd_dma_set_osd_addr(hw_disp=R4, fb_ptr=R5)): replaces 8B
video_osd_addr_hook:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    ST R4, @-R15
    ST R5, @-R15

    MOV R4, R10
    MOV R5, R8                  // R8 = fb_ptr
    LDI:32 #video_get_state, R12
    CALL @R12
    MOV R4, R9                  // R9 = VID_STATE

    CMP #0x0, R8
    BEQ voa_early_commit

    // Cache OSD framebuffer handles
    LDI:8 #0x58, R13
    ST R10, @(R13,R9)           // last_hw_disp
    LDI:8 #0x5C, R13
    ST R8, @(R13,R9)            // last_fb_ptr
    LDI:32 #0x56464231, R0      // "VFB1"
    LDI:8 #0x60, R13
    ST R0, @(R13,R9)

    // Re-entrancy guard
    LDI:8 #0x7C, R13
    LD @(R13,R9), R0
    CMP #0x0, R0
    BNE voa_early_commit
    LDI:8 #0x01, R0
    ST R0, @(R13,R9)

    CALL video_update_osd_geom

    // Branch 1: Inside Screen 0x0117
    LDI:32 #video_is_s117_ready, R12
    CALL @R12
    CMP #0x0, R4
    BNE voa_in_s117
    LDI:32 #voa_chk_mv, R12
    JMP @R12

voa_early_commit:
    LDI:32 #voa_hw_commit, R12
    JMP @R12

voa_in_s117:

    LDI:8 #0x38, R13
    LD @(R13,R9), R0            // page2_open
    CMP #0x0, R0
    BNE voa_draw_page2

    // On Movie 1/2: stamp subtle top-right page indicator "[2/2:ERS]" or active mode tag
    LDI:8 #0x04, R13
    LD @(R13,R9), R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_mode_short, R12
    LD @(R13,R12), R6
    LDI:32 #0x6A017180, R4
    LDI:32 #fmt_p1_tag, R5
    LDI:32 #sprintf, R12
    CALL @R12
    LDI:32 #0x6A017180, R5
    LDI:8 #0x0D, R6             // x_cell = 13 (fits cleanly inside 640px real LCD)
    LDI:8 #0x00, R7             // y_cell = 0
    LDI:8 #0x14, R0
    LDI:8 #0x2E, R1
    CALL video_draw_str
    LDI:32 #voa_clear_guard, R12
    JMP @R12

voa_draw_page2:
    // Render native-styled full-screen Movie 2/2 page:
    // Header (0..47): 0x2E, Body (48..live_h-49): 0x7F, Footer (live_h-48..live_h-1): 0x2E
    MOV R8, R4
    LDI:8 #0x00, R5
    LDI:8 #0x30, R6
    LDI:32 #0x2E2E2E2E, R7
    CALL video_fill_rows

    LDI:8 #0x68, R13
    LD @(R13,R9), R6
    LDI:20 #0x0FFFF, R12
    AND R12, R6
    LDI:8 #0x60, R12
    SUB R12, R6
    MOV R8, R4
    LDI:8 #0x30, R5
    LDI:32 #0x7F7F7F7F, R7
    CALL video_fill_rows

    LDI:8 #0x68, R13
    LD @(R13,R9), R5
    LDI:20 #0x0FFFF, R12
    AND R12, R5
    LDI:8 #0x30, R12
    SUB R12, R5
    MOV R8, R4
    LDI:8 #0x30, R6
    LDI:32 #0x2E2E2E2E, R7
    CALL video_fill_rows

    // Header row 0
    LDI:32 #str_p2_header, R5
    LDI:8 #0x00, R6
    LDI:8 #0x00, R7
    LDI:8 #0x14, R0
    LDI:8 #0x2E, R1
    CALL video_draw_str

    // Row 0: Video Mode
    LDI:8 #0x04, R13
    LD @(R13,R9), R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_vid_mode, R12
    LD @(R13,R12), R7
    LDI:8 #0x00, R4
    LDI:32 #lbl_r0, R6
    CALL vp2_draw_row

    // Row 1: Exposure Mode
    LDI:8 #0x08, R13
    LD @(R13,R9), R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_exp_mode, R12
    LD @(R13,R12), R7
    LDI:8 #0x01, R4
    LDI:32 #lbl_r1, R6
    CALL vp2_draw_row

    // Row 2: Shutter (Tv)
    LDI:8 #0x0C, R13
    LD @(R13,R9), R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_tv_names, R12
    LD @(R13,R12), R7
    LDI:8 #0x02, R4
    LDI:32 #lbl_r2, R6
    CALL vp2_draw_row

    // Row 3: Sensitivity (ISO)
    LDI:8 #0x10, R13
    LD @(R13,R9), R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_iso_names, R12
    LD @(R13,R12), R7
    LDI:8 #0x03, R4
    LDI:32 #lbl_r3, R6
    CALL vp2_draw_row

    // Row 4: Tone / Gamma
    LDI:8 #0x20, R13
    LD @(R13,R9), R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_gamma_names, R12
    LD @(R13,R12), R7
    LDI:8 #0x04, R4
    LDI:32 #lbl_r4, R6
    CALL vp2_draw_row

    // Row 5: Mic Gain (WM8978)
    LDI:8 #0x24, R13
    LD @(R13,R9), R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_mic_names, R12
    LD @(R13,R12), R7
    LDI:8 #0x05, R4
    LDI:32 #lbl_r5, R6
    CALL vp2_draw_row

    // Row 6: 4GB Auto-Rollover & Clean HDMI
    LDI:8 #0x28, R13
    LD @(R13,R9), R0
    LSL #1, R0
    LDI:8 #0x2C, R13
    LD @(R13,R9), R1
    OR R1, R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_r6_names, R12
    LD @(R13,R12), R7
    LDI:8 #0x06, R4
    LDI:32 #lbl_r6, R6
    CALL vp2_draw_row

    // Row 8: Live shortcut hint
    LDI:32 #str_p2_hint, R5
    LDI:8 #0x00, R6
    LDI:8 #0x08, R7
    LDI:8 #0xFF, R0
    LDI:8 #0x7F, R1
    CALL video_draw_str

    // Row 9: Footer
    LDI:32 #str_p2_footer, R5
    LDI:8 #0x00, R6
    LDI:8 #0x09, R7
    LDI:8 #0x14, R0
    LDI:8 #0x2E, R1
    CALL video_draw_str
    LDI:32 #voa_clear_guard, R12
    JMP @R12

voa_chk_mv:
    // Branch 2: Live -MV viewfinder / recording lightweight status badge & 2.39:1 guide lines
    LDI:32 #video_is_mv_live, R12
    CALL @R12
    CMP #0x0, R4
    BNE voa_mv_active
    LDI:32 #voa_clear_guard, R12
    JMP @R12

voa_mv_active:

    // In 2.39:1 Wide (vid_mode == 3): black out LiveView outside yellow borders (y=0..105 & y=375..H-1)
    // with 100% opaque black (CLUT 0x02) while preserving native OSD icons, plus 1px yellow borders!
    LDI:8 #0x04, R13
    LD @(R13,R9), R0
    CMP #0x3, R0
    BNE voa_mv_badge
    MOV R8, R4
    LDI:8 #0x00, R5             // y = 0..105 (106 rows)
    LDI:8 #0x6A, R6
    CALL video_blackout_rows
    MOV R8, R4
    LDI:8 #0x6A, R5             // y = 106 (1px yellow top border)
    LDI:8 #0x01, R6
    LDI:32 #0x14141414, R7
    CALL video_fill_rows
    MOV R8, R4
    LDI:20 #0x00176, R5         // y = 374 (1px yellow bottom border)
    LDI:8 #0x01, R6
    LDI:32 #0x14141414, R7
    CALL video_fill_rows
    LDI:8 #0x68, R13
    LD @(R13,R9), R6
    LDI:20 #0x0FFFF, R12
    AND R12, R6                 // R6 = live_h
    LDI:20 #0x00177, R5         // y = 375
    CMP R5, R6
    BLE voa_mv_badge
    SUBN R5, R6                 // num_rows = live_h - 375 (105 rows on 480px LCD)
    MOV R8, R4
    CALL video_blackout_rows

voa_mv_badge:
    // Format compact -MV top badge: "[MODE] EXP TV ISO" (with LCK/TUN prefix when active)
    LDI:8 #0x04, R13
    LD @(R13,R9), R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_mode_short, R12
    LD @(R13,R12), R6           // arg1: mode short tag

    LDI:8 #0x14, R13
    LD @(R13,R9), R0            // ael_frozen
    CMP #0x0, R0
    BEQ vmb_exp_norm
    LDI:32 #str_ael_lck, R7     // arg2: "AEL"
    BRA vmb_tv_iso
vmb_exp_norm:
    LDI:8 #0x08, R13
    LD @(R13,R9), R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_exp_short, R12
    LD @(R13,R12), R7           // arg2: P / Av / TAv / M

vmb_tv_iso:
    LDI:8 #0x08, R13
    LD @(R13,R9), R0
    CMP #0x2, R0
    BGE vmb_tv_locked
    LDI:32 #tv_s0, R1           // "AUTO" Tv in P/Av
    BRA vmb_iso
vmb_tv_locked:
    LDI:8 #0x0C, R13
    LD @(R13,R9), R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_tv_names, R12
    LD @(R13,R12), R1           // Tv string

vmb_iso:
    LDI:8 #0x10, R13
    LD @(R13,R9), R0
    LSL #2, R0
    MOV R0, R13
    LDI:32 #ptrs_iso_names, R12
    LD @(R13,R12), R2           // ISO string

    ADDSP #-0x008
    ST R1, @R15
    LDI:8 #0x04, R13
    ST R2, @(R13,R15)
    LDI:32 #0x6A017180, R4
    LDI:8 #0x40, R13
    LD @(R13,R9), R0            // tune_axis
    CMP #0x1, R0
    BEQ vmb_fmt_iso_tune
    CMP #0x2, R0
    BEQ vmb_fmt_tv_tune
    LDI:32 #fmt_mv_badge, R5
    BRA vmb_do_sprintf
vmb_fmt_iso_tune:
    LDI:32 #fmt_mv_tune_iso, R5
    BRA vmb_do_sprintf
vmb_fmt_tv_tune:
    LDI:32 #fmt_mv_tune_tv, R5

vmb_do_sprintf:
    LDI:32 #sprintf, R12
    CALL @R12
    ADDSP #0x008

    LDI:32 #0x6A017180, R5
    LDI:8 #0x00, R6             // x_cell = 0 (fits <=26 chars inside 640px real LCD)
    LDI:8 #0x00, R7             // y_cell = 0
    LDI:8 #0x40, R13
    LD @(R13,R9), R0
    LDI:8 #0x14, R13
    LD @(R13,R9), R1
    OR R1, R0
    CMP #0x0, R0
    BNE vmb_yellow
    LDI:8 #0xFF, R0             // white fg
    BRA vmb_draw
vmb_yellow:
    LDI:8 #0x14, R0             // yellow fg when AE-L locked or actively dial-tuning
vmb_draw:
    LDI:8 #0x04, R13
    LD @(R13,R9), R1
    CMP #0x3, R1
    BEQ vmb_bg_blk
    LDI:8 #0x7F, R1             // translucent dark pill bg in Modes 0..2
    BRA vmb_draw_go
vmb_bg_blk:
    LDI:8 #0xC1, R1             // seamless steady opaque pure black bg (CLUT 0xC1, b3=0) inside 2.39:1 top bar
vmb_draw_go:
    CALL video_draw_str

    // Opt-in diagnostic telemetry line (drawn only when diag_osd_enable != 0)
    LDI:32 #diag_osd_enable, R12
    LD @R12, R12
    CMP #0x0, R12
    BEQ voa_clear_guard
    LDI:32 #0x6A017180, R4      // line_buf
    LDI:32 #fmt_mv_diag, R5
    LDI:8 #0xC4, R13
    LD @(R13,R9), R6            // V (diag_vsync_rec)
    LDI:8 #0xC8, R13
    LD @(R13,R9), R7            // E (diag_enc_rec)
    LDI:32 #sprintf, R12
    CALL @R12
    LDI:32 #0x6A017180, R5
    LDI:8 #0x00, R6             // x_cell = 0
    LDI:8 #0x01, R7             // y_cell = 1 (directly below top badge)
    LDI:8 #0x14, R0             // yellow fg
    LDI:8 #0xC1, R1             // opaque pure black bg
    CALL video_draw_str

voa_clear_guard:
    LDI:8 #0x00, R0
    LDI:8 #0x7C, R13
    ST R0, @(R13,R9)

voa_hw_commit:
    LD @R15+, R5
    LD @R15+, R4
    LDI:32 #0x3FFFFFF0, R12
    AND R5, R12
    LDI:32 #0x400400C8, R0
    ST R12, @R0
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// ============================================================================
// Read-Only Lookup Tables & Compact UI Strings
// ============================================================================

.align 4
// Index 0 = Stock placeholder, 1 = 16:9 24p HQ, 2 = 3x3 Open-Gate, 3 = 2.39:1 Wide
tbl_mode_out_w:
    .word 0, 1920, 1616, 2176
tbl_mode_out_h:
    .word 0, 1080, 1072, 912
tbl_mode_buf_h:
    .word 0, 1088, 1072, 912
tbl_mode_lv_id:
    .word 0, 0x10, 0x02, 0x10
tbl_mode_fps_int:
    .word 0, 24, 24, 24
tbl_mode_avi_fps_enum:
    .word 0, 0, 0, 0
tbl_mode_3star_bytes:
    .word 0, 262144, 421888, 430080

// Shutter integration time lookup (microseconds) for tv_idx 0..19:
// 0=AUTO, 1=180d(dynamic), 2=1/24, 3=1/25, 4=1/30, 5=1/48, 6=1/50, 7=1/60, 8=1/96, 9=1/100,
// 10=1/125, 11=1/180, 12=1/250, 13=1/350, 14=1/500, 15=1/750, 16=1/1000, 17=1/1500, 18=1/2000, 19=1/4000
tbl_shutter_us:
    .word 0, 20833, 41666, 40000, 33333, 20833, 20000, 16667, 10417, 10000
    .word 8000, 5556, 4000, 2857, 2000, 1333, 1000, 667, 500, 250

// Sensitivity Q13 gain lookup (0x2000 = ISO 100) for iso_idx 0..15:
// 0=AUTO, 1=100, 2=140, 3=200, 4=280, 5=400, 6=560, 7=800, 8=1100,
// 9=1600, 10=2200, 11=3200, 12=4500, 13=6400, 14=9000, 15=12800
tbl_iso_q13:
    .word 0, 0x2000, 0x2D41, 0x4000, 0x5A82, 0x8000, 0xB505, 0x10000, 0x16A0A
    .word 0x20000, 0x2D414, 0x40000, 0x5A828, 0x80000, 0xB5050, 0x100000

// WM8978 Input PGA word (0x100 INPPGAU | 0x080 INPPGAZC | code; 0x10=0 dB, 0.75 dB/step, +20 dB boost ON):
// Stock init @ 0x106A9C9C is 0x0198 (+6 dB PGA + 20 dB PGABOOST).
// 1=0dB(0x0190), 2=+6dB(0x0198), 3=+12dB(0x01A0), 4=+20.25dB(0x01AB), 5=+30dB(0x01B8)
tbl_wm8978_pga:
    .word 0x0198, 0x0190, 0x0198, 0x01A0, 0x01AB, 0x01B8

str_p2_header:   .asciz " MOVIE 2/2 [VIDEO MOD]"
str_p2_hint:     .asciz " -MV:ISO/ERS+FDL AEL:LCK"
str_p2_footer:   .asciz " UD:ROW LR:SET OK/ERS:1/2"
fmt_p2_row:      .asciz "%c%-9s %-14s"
fmt_p1_tag:      .asciz "[ERS:%s]"
fmt_mv_badge:    .asciz "[%s] %s %s I:%s"
fmt_mv_tune_iso: .asciz "[%s] %s %s >I%s<"
fmt_mv_tune_tv:  .asciz "[%s] %s >%s< I%s"
str_ael_lck:     .asciz "LCK"

lbl_r0: .asciz "Mode"
lbl_r1: .asciz "Exposure"
lbl_r2: .asciz "Shutter"
lbl_r3: .asciz "ISO"
lbl_r4: .asciz "Gamma"
lbl_r5: .asciz "MicGain"
lbl_r6: .asciz "4GB/HDMI"

vm_0:  .asciz "Stock Menu"
vm_1:  .asciz "16:9 24p HQ"
vm_2:  .asciz "3x3 OpenGate"
vm_3:  .asciz "2.39:1 Wide"

vms_0: .asciz "STOCK"
vms_1: .asciz "24pHQ"
vms_2: .asciz "3x3OG"
vms_3: .asciz "2.39W"

em_0:  .asciz "Auto (P)"
em_1:  .asciz "Fixed Av"
em_2:  .asciz "Cinema TAv"
em_3:  .asciz "Manual (M)"

ems_0: .asciz "P"
ems_1: .asciz "Av"
ems_2: .asciz "TAv"
ems_3: .asciz "M"

tv_s0:  .asciz "AUTO"
tv_s1:  .asciz "180d"
tv_s2:  .asciz "1/24"
tv_s3:  .asciz "1/25"
tv_s4:  .asciz "1/30"
tv_s5:  .asciz "1/48"
tv_s6:  .asciz "1/50"
tv_s7:  .asciz "1/60"
tv_s8:  .asciz "1/96"
tv_s9:  .asciz "1/100"
tv_s10: .asciz "1/125"
tv_s11: .asciz "1/180"
tv_s12: .asciz "1/250"
tv_s13: .asciz "1/350"
tv_s14: .asciz "1/500"
tv_s15: .asciz "1/750"
tv_s16: .asciz "1/1000"
tv_s17: .asciz "1/1500"
tv_s18: .asciz "1/2000"
tv_s19: .asciz "1/4000"

iso_s0:  .asciz "AUTO"
iso_s1:  .asciz "100"
iso_s2:  .asciz "140"
iso_s3:  .asciz "200"
iso_s4:  .asciz "280"
iso_s5:  .asciz "400"
iso_s6:  .asciz "560"
iso_s7:  .asciz "800"
iso_s8:  .asciz "1100"
iso_s9:  .asciz "1600"
iso_s10: .asciz "2200"
iso_s11: .asciz "3200"
iso_s12: .asciz "4500"
iso_s13: .asciz "6400"
iso_s14: .asciz "9000"
iso_s15: .asciz "12800"

gm_0: .asciz "Standard"
gm_1: .asciz "Shadow-Lift"
gm_2: .asciz "Flat-Log"

mc_0: .asciz "Auto AGC"
mc_1: .asciz "Man  0dB"
mc_2: .asciz "Man +6dB"
mc_3: .asciz "Man +12dB"
mc_4: .asciz "Man +20dB"
mc_5: .asciz "Man +30dB"

r6_0: .asciz "4G:OFF HDM:OSD"
r6_1: .asciz "4G:OFF HDM:CLN"
r6_2: .asciz "4G:ON  HDM:OSD"
r6_3: .asciz "4G:ON  HDM:CLN"

.align 4
ptrs_vid_mode:
    .word vm_0, vm_1, vm_2, vm_3
ptrs_mode_short:
    .word vms_0, vms_1, vms_2, vms_3
ptrs_exp_mode:
    .word em_0, em_1, em_2, em_3
ptrs_exp_short:
    .word ems_0, ems_1, ems_2, ems_3
ptrs_tv_names:
    .word tv_s0, tv_s1, tv_s2, tv_s3, tv_s4, tv_s5, tv_s6, tv_s7, tv_s8, tv_s9
    .word tv_s10, tv_s11, tv_s12, tv_s13, tv_s14, tv_s15, tv_s16, tv_s17, tv_s18, tv_s19
ptrs_iso_names:
    .word iso_s0, iso_s1, iso_s2, iso_s3, iso_s4, iso_s5, iso_s6, iso_s7
    .word iso_s8, iso_s9, iso_s10, iso_s11, iso_s12, iso_s13, iso_s14, iso_s15
ptrs_gamma_names:
    .word gm_0, gm_1, gm_2
ptrs_mic_names:
    .word mc_0, mc_1, mc_2, mc_3, mc_4, mc_5
ptrs_r6_names:
    .word r6_0, r6_1, r6_2, r6_3

.align 4
// Patched to 1 by mods/video/module.py ONLY when enable_diag_osd=True (--video-diag).
diag_osd_enable:
    .word 0
fmt_mv_diag:
    .asciz "DIAG V:%u E:%u"

.align 2
// Tail of video_override_gain_q13. R8 = LiveViewService, R9 = gain, R10 = VID_STATE.
video_store_gain:
    // The stock service and VSYNC code split Q13 gain at lv_obj+0x42AC.
    // Above that split the ISP receives floor(gain * 256 / split) in 11 bits.
    // Saturate at 8 * split - 1 before either path can wrap 0x800 to zero.
    LDI:20 #0x042AC, R13
    LD @(R13,R8), R1
    CMP #0x0, R1
    BEQ vog_save                // no split configured yet
    MOV R9, R0
    LSR #3, R0
    CMP R1, R0
    BC vog_save                 // floor(gain / 8) < split
    LSL #3, R1
    ADDN2 #-0x01, R1
    MOV R1, R9
vog_save:
    LDI:8 #0x54, R13
    ST R9, @(R13,R10)           // AE-L snapshots the applied gain
    LDI:8 #0x01, R0
    LDI:32 #vog_pop, R12
    JMP @R12
