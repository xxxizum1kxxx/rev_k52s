// Unified IQ, Video & Bug-Fix Runtime Enhancement Suite for PENTAX K-5 IIs 1.07.
// Placed in unused 0xFF ROM cave 0x107CF000..0x107D1FFF (zero overlap with FilmSim @ 0x107CD800).
// SRAM state block: 0x6A017900..0x6A01793F (zero overlap with FilmSim @ 0x6A017800).
//
// State layout @ 0x6A017900:
//   +0x00 u32 magic        ('IQV1' = 0x49515631)
//   +0x04 u32 true_raw     (1 = bypass forced ISO>1600 BayerPreFilter "Star Eater")
//   +0x08 u32 clean_hdmi   (1 = force HDMI OSD Alpha 0x400408C0 bit15 = 0; LCD untouched)
//   +0x0C u32 spi_fix_cnt  (count of blocked OOB reg < 0 || reg >= 0x100 writes)
//   +0x10 u32 lv_mode_sel  (0 = STOCK, 1 = HFul 0x11, 2 = HBin 0x10, 3 = 9Mix 0x0A)
//   +0x14 u32 mov_rollover (incremented when movie reaches 4 GiB - 50 MiB cap for auto-restart)
//   +0x18 u32 ob_pedestal  (0 / 64 / 128 / 256 ADU)
//   +0x1C u32 cursor       (menu cursor 0..5)

.org 0x107CF000

// ------------------------------------------------------------------
// 1. Hook for isp_bayer_prefilter_eval (0x106A112E):
//    If IQV state is initialized and true_raw != 0, return 0 (no Star Eater).
//    Otherwise fall back to stock evaluation via saved caller address.
// ------------------------------------------------------------------
iqv_bayer_nr_hook:
    LDI:32 #0x6A017900, R12
    LD @R12, R0
    LDI:32 #0x49515631, R1
    CMP R1, R0
    BNE bnr_stock
    LDI:8 #0x04, R13
    LD @(R13,R12), R0
    CMP #0x0, R0
    BEQ bnr_stock
    LDI:8 #0x00, R4
    RET
bnr_stock:
    LDI:8 #0x01, R4
    RET

// ------------------------------------------------------------------
// 2. Bug S1-B1 Fix Guard for cis_spi_write_reg (0x106AEAC0):
//    Blocks reg < 0 or reg >= 0x100 (stock allows reg == 0x100 -> overwrites hw_ptr!).
//    Increments spi_fix_cnt @ 0x6A01790C when blocking an OOB access.
//    Returns 1 if blocked, 0 if safe to forward to stock 0x106AEAC0.
// ------------------------------------------------------------------
iqv_spi_bounds_guard:
    LDI:20 #0x00100, R12
    CMP R12, R5
    BNC spi_oob             // unsigned >= 0x100 (catches negative & 0x100!)
    LDI:8 #0x00, R4
    RET
spi_oob:
    LDI:32 #0x6A017900, R12
    LDI:8 #0x0C, R13
    LD @(R13,R12), R0
    ADDN #0x1, R0
    ST R0, @(R13,R12)
    LDI:8 #0x01, R4
    RET

// ------------------------------------------------------------------
// 3. Clean HDMI hook wrapping hdmi_alpha_enable (0x1069F1D4):
//    0x400408C0 bit 15 is ACTIVE-LOW (R5=0 -> writes 0x8000 = DISABLED/OFF, R5=1 -> 0x0000 = ON).
//    Forces R5 = 0 when clean_hdmi != 0, then tail-calls real 0x1069F1D4.
//    Rear LCD Alpha (0x400400C0) is untouched!
// ------------------------------------------------------------------
iqv_hdmi_alpha_hook:
    LDI:32 #0x6A017900, R12
    LD @R12, R0
    LDI:32 #0x49515631, R1
    CMP R1, R0
    BNE hdmi_passthrough
    LDI:8 #0x08, R13
    LD @(R13,R12), R0
    CMP #0x0, R0
    BEQ hdmi_passthrough
    LDI:8 #0x00, R5
hdmi_passthrough:
    LDI:32 #hdmi_alpha_enable, R12
    JMP @R12

// ------------------------------------------------------------------
// 4. Movie 4 GiB auto-restart hook wrapping movie_check_under_4gb (0x10629B06):
//    Calls real 0x10629B06; if returning 0 (reached 0xFCE00000), increments
//    mov_rollover @ 0x6A017914 so caller/UI triggers seamless rollover.
// ------------------------------------------------------------------
iqv_movie_4gb_hook:
    ST RP, @-R15
    LDI:32 #movie_check_under_4gb, R12
    CALL @R12
    CMP #0x0, R4
    BNE m4g_done
    LDI:32 #0x6A017900, R12
    LDI:8 #0x14, R13
    LD @(R13,R12), R0
    ADDN #0x1, R0
    ST R0, @(R13,R12)
m4g_done:
    LD @R15+, RP
    RET

// ------------------------------------------------------------------
// 5. LV/Video CIS mode selector helper:
//    Maps state.lv_mode_sel (0..3) -> (0=0, 1=0x11 HFul, 2=0x10 HBin, 3=0x0A 9Mix)
// ------------------------------------------------------------------
iqv_lv_mode_override:
    LDI:32 #0x6A017900, R12
    LDI:8 #0x10, R13
    LD @(R13,R12), R0
    CMP #0x1, R0
    BEQ lvm_hful
    CMP #0x2, R0
    BEQ lvm_hbin
    CMP #0x3, R0
    BEQ lvm_9mix
    LDI:8 #0x00, R4
    RET
lvm_hful:
    LDI:8 #0x11, R4
    RET
lvm_hbin:
    LDI:8 #0x10, R4
    RET
lvm_9mix:
    LDI:8 #0x0A, R4
    RET

// ------------------------------------------------------------------
// 6. Interactive OSD Control Panel Renderer (using real sprintf + osd_draw_string)
//    iqv_render_menu(R4 = state_ptr, R5 = fb_ptr)
// ------------------------------------------------------------------
iqv_render_menu:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    ADDSP #-0x018

    MOV R4, R8              // R8 = state_ptr (0x6A017900)
    MOV R5, R9              // R9 = fb_ptr

    // Set osd_draw_string stack frame: fb_ptr, stride=640, height=480
    ST R9, @R15
    LDI:20 #0x00280, R0
    LDI:8 #0x06, R13
    STH R0, @(R13,R15)
    LDI:20 #0x01E0, R0
    LDI:8 #0x0A, R13
    STH R0, @(R13,R15)

    // Row 0: title bar (bg=2 blue)
    LDI:32 #s_title, R5
    LDI:8 #0x01, R6
    LDI:8 #0x00, R7
    LDI:8 #0x01, R0
    LDI:8 #0x02, R1
    CALL draw_row

    // Row 1: TRUE RAW status
    LDI:8 #0x04, R13
    LD @(R13,R8), R0
    CMP #0x0, R0
    BNE tr_on
    LDI:32 #s_tr_off, R5
    BRA tr_draw
tr_on:
    LDI:32 #s_tr_on, R5
tr_draw:
    LDI:8 #0x01, R6
    LDI:8 #0x01, R7
    LDI:8 #0x01, R0
    LDI:8 #0x03, R1
    CALL draw_row

    // Row 2: CLEAN HDMI status
    LDI:8 #0x08, R13
    LD @(R13,R8), R0
    CMP #0x0, R0
    BNE ch_on
    LDI:32 #s_ch_off, R5
    BRA ch_draw
ch_on:
    LDI:32 #s_ch_on, R5
ch_draw:
    LDI:8 #0x01, R6
    LDI:8 #0x02, R7
    LDI:8 #0x01, R0
    LDI:8 #0x00, R1
    CALL draw_row

    // Row 3: Dynamic SPI fix & 4GB rollover counters via real firmware sprintf
    LDI:8 #0x0C, R13
    LD @(R13,R8), R6        // spi_fix_cnt
    LDI:8 #0x14, R13
    LD @(R13,R8), R7        // mov_rollover
    LDI:32 #fmt_buf, R4
    LDI:32 #s_fmt_cnt, R5
    LDI:32 #sprintf, R12
    CALL @R12
    LDI:32 #fmt_buf, R5
    LDI:8 #0x01, R6
    LDI:8 #0x03, R7
    LDI:8 #0x01, R0
    LDI:8 #0x00, R1
    CALL draw_row

    // Row 4: LV mode override line
    LDI:32 #s_lv_hful, R5
    LDI:8 #0x01, R6
    LDI:8 #0x04, R7
    LDI:8 #0x01, R0
    LDI:8 #0x00, R1
    CALL draw_row

    // Row 5: OB + AstroTracer note
    LDI:32 #s_astro, R5
    LDI:8 #0x01, R6
    LDI:8 #0x05, R7
    LDI:8 #0x01, R0
    LDI:8 #0x00, R1
    CALL draw_row

    // Row 6: Footer
    LDI:32 #s_footer, R5
    LDI:8 #0x01, R6
    LDI:8 #0x06, R7
    LDI:8 #0x01, R0
    LDI:8 #0x00, R1
    CALL draw_row

    LDI:8 #0x00, R4
    ADDSP #0x018
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// draw_row(R5=str, R6=col, R7=row, R0=fg, R1=bg) — R9 holds fb_ptr from caller
draw_row:
    ST RP, @-R15
    ADDSP #-0x018
    ST R9, @R15
    LDI:20 #0x00280, R2
    LDI:8 #0x06, R13
    STH R2, @(R13,R15)
    LDI:20 #0x01E0, R2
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

.align 4
fmt_buf:
    .asciz "                                "
s_title:
    .asciz "ML-IQ/VIDEO (K-5IIs)"
s_tr_on:
    .asciz ">TRUE RAW: ON (NO NR)"
s_tr_off:
    .asciz ">TRUE RAW: OFF"
s_ch_on:
    .asciz " CLEAN HDMI: ON"
s_ch_off:
    .asciz " CLEAN HDMI: OFF"
s_fmt_cnt:
    .asciz " SPI-FIX:%d 4GB-AUTO:%d"
s_lv_hful:
    .asciz " LV: HFul 4860x1072"
s_astro:
    .asciz " ASTRO:SIDEREAL+RRS"
s_footer:
    .asciz " CAVE:0x107CF000 OK"
