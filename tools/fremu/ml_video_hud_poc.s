// Magic Lantern-style Video Assist HUD PoC for PENTAX K-5 IIs 1.07.
// Assembled purely into emulator ROM cave 0x107CD400 by tools/fr80_asm.py.
// NEVER written to firmware on disk.
//
// Calling convention:
//   ml_video_hud_render(R4 = y_plane_ptr, R5 = pcm_ptr, R6 = fb_ptr)
//     y_plane_ptr: 160x120 8-bpp LiveView luma plane (1 byte/pixel; scaled 4x4 -> 640x480)
//     pcm_ptr:     64 stereo int16_t PCM frames (256 bytes: L0, R0, L1, R1, ...)
//     fb_ptr:      640x480 8-bpp indexed OSD framebuffer
//
// Palette indices written to fb_ptr:
//   0 = transparent / bg
//   1 = crisp white HUD text fg
//   2 = dark blue HUD strip bg
//   3 = amber (2.35:1 cinema cropmarks)
//   4 = red-orange (Zebra overexposure >= 235 & hot VU peak)
//   5 = neon green (Focus Peaking edge gradient >= 48)
//   6 = green (VU normal level)
//
// Uses ONLY real firmware functions via notes/k5iis_107_stubs.h:
//   - sprintf (0x106EEA1A)
//   - osd_draw_string (0x1048354A)

.org 0x107CD400

ml_video_hud_render:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    ADDSP #-0x020

    MOV R4, R8              // R8 = y_plane_ptr (160x120)
    MOV R5, R9              // R9 = pcm_ptr (64 stereo i16 frames)
    MOV R6, R10             // R10 = fb_ptr (640x480)

    // ------------------------------------------------------------
    // 1. 2.35:1 Cinema Cropmarks: horizontal lines at y=104 and y=376
    //    y=104 -> 104*640 = 66560 = 0x10400 (2 px thick)
    //    y=376 -> 376*640 = 240640 = 0x3AC00 (2 px thick)
    // ------------------------------------------------------------
    LDI:32 #0x00010400, R0
    ADD R10, R0
    CALL draw_crop_bar

    LDI:32 #0x0003AC00, R0
    ADD R10, R0
    CALL draw_crop_bar

    // ------------------------------------------------------------
    // 2. Zebra (Y >= 235) & Focus Peaking (|Gx|+|Gy| >= 48)
    //    Walk y = 0..118, x = 0..158 on 160x120 luma plane.
    //    Note: keep inner loops compact so disp9 branches fit!
    // ------------------------------------------------------------
    LDI:8 #0x00, R2         // R2 = row index (y = 0..118)
row_loop:
    LDI:8 #0x77, R0         // 119
    CMP R0, R2
    BGE row_done

    LDI:8 #0x00, R3         // R3 = col index (x = 0..158)
col_loop:
    LDI:8 #0x9F, R0         // 159
    CMP R0, R3
    BGE col_next

    // Compute src ptr = R8 + y*160 + x
    MOV R2, R0
    LSL #7, R0              // y*128
    MOV R2, R1
    LSL #5, R1              // y*32
    ADD R1, R0              // y*160
    ADD R3, R0              // y*160 + x
    MOV R8, R13
    LDUB @(R13,R0), R4      // R4 = Y(x, y)

    // Compute dst offset = (y*4)*640 + x*4 = y*2560 + x*4
    MOV R2, R5
    LSL #11, R5             // y*2048
    MOV R2, R6
    LSL #9, R6              // y*512
    ADD R6, R5              // y*2560
    MOV R3, R6
    LSL #2, R6              // x*4
    ADD R6, R5
    ADD R10, R5             // R5 = &fb[y*4][x*4]

    // Check Zebra: Y >= 235 (0xEB)
    LDI:8 #0xEB, R1
    CMP R1, R4
    BC check_peak

    // Diagonal hatch: (x + y) & 1 == 0 -> draw 4-px red-orange stripe
    MOV R2, R1
    ADD R3, R1
    LDI:8 #0x01, R6
    AND R6, R1
    BNE check_peak
    LDI:8 #0x04, R7
    CALL plot_block4
    BRA col_step

check_peak:
    // Focus Peaking: grad = |Y(x+1,y) - Y(x,y)| + |Y(x,y+1) - Y(x,y)|
    ADDN #1, R0
    LDUB @(R13,R0), R6      // Y(x+1, y)
    SUB R4, R6
    BGE gx_pos
    LDI:8 #0x00, R7
    SUB R6, R7
    MOV R7, R6
gx_pos:
    LDI:8 #0x9F, R7         // +159 = +160 - 1 -> Y(x, y+1)
    ADD R7, R0
    LDUB @(R13,R0), R7
    SUB R4, R7
    BGE gy_pos
    LDI:8 #0x00, R1
    SUB R7, R1
    MOV R1, R7
gy_pos:
    ADD R7, R6              // R6 = |Gx| + |Gy|
    LDI:8 #0x30, R7         // threshold = 48
    CMP R7, R6
    BC col_step
    LDI:8 #0x05, R7         // neon green peaking
    CALL plot_block4

col_step:
    ADDN #1, R3
    BRA col_loop

col_next:
    ADDN #1, R2
    BRA row_loop

row_done:
    // ------------------------------------------------------------
    // 3. HUD Text using real firmware sprintf + osd_draw_string
    // ------------------------------------------------------------
    // Format dynamic peaking/zebra line
    LDI:32 #hud_dyn_buf, R4
    LDI:32 #fmt_hud, R5
    LDI:8 #0xEB, R6         // Zebra threshold 235
    LDI:8 #0x30, R7         // Peaking threshold 48
    LDI:32 #sprintf, R12
    CALL @R12

    // Row 0: Recording status banner
    LDI:32 #str_rec, R5
    LDI:8 #0x01, R6
    LDI:8 #0x00, R7
    LDI:8 #0x01, R0
    LDI:8 #0x02, R1
    CALL draw_hud_str

    // Row 1: Dynamic Zebra / Peaking info
    LDI:32 #hud_dyn_buf, R5
    LDI:8 #0x01, R6
    LDI:8 #0x01, R7
    LDI:8 #0x01, R0
    LDI:8 #0x02, R1
    CALL draw_hud_str

    // Row 8 (y=384..431): Audio / HDMI label above VU bars
    LDI:32 #str_audio, R5
    LDI:8 #0x01, R6
    LDI:8 #0x08, R7
    LDI:8 #0x01, R0
    LDI:8 #0x00, R1
    CALL draw_hud_str

    // ------------------------------------------------------------
    // 4. Audio VU Meters (drawn after text row so cells never erase bars)
    //    Scan 64 stereo int16_t frames at R9 (pcm_ptr)
    // ------------------------------------------------------------
    LDI:8 #0x00, R6         // peakL
    LDI:8 #0x00, R7         // peakR
    LDI:8 #0x40, R3         // 64 frames
    MOV R9, R2              // cursor

vu_scan:
    CMP #0x0, R3
    BEQ vu_draw
    // Left channel (big-endian int16_t)
    LDUH @R2, R0
    EXTSH R0
    CMP #0x0, R0
    BGE vu_l_pos
    LDI:8 #0x00, R1
    SUB R0, R1
    MOV R1, R0
vu_l_pos:
    CMP R6, R0
    BLS vu_r_read
    MOV R0, R6
vu_r_read:
    ADDN #2, R2
    LDUH @R2, R0
    EXTSH R0
    CMP #0x0, R0
    BGE vu_r_pos
    LDI:8 #0x00, R1
    SUB R0, R1
    MOV R1, R0
vu_r_pos:
    CMP R7, R0
    BLS vu_next
    MOV R0, R7
vu_next:
    ADDN #2, R2
    ADDN2 #-1, R3
    BRA vu_scan

vu_draw:
    // Map peak (0..32767) -> width in pixels (0..255) via >> 7
    LSR #7, R6
    LSR #7, R7

    // Save peakR in R11
    MOV R7, R11

    // Draw Left VU bar at y=436 (0x44200), x=120
    LDI:32 #0x00044278, R0
    ADD R10, R0
    MOV R6, R1
    CALL draw_vu_bar

    // Draw Right VU bar at y=456 (0x47400), x=120
    LDI:32 #0x00047478, R0
    ADD R10, R0
    MOV R11, R1
    CALL draw_vu_bar

    LDI:8 #0x00, R4
    ADDSP #0x020
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// Helper: draw 640x2 amber horizontal cropmark bar starting at R0
draw_crop_bar:
    LDI:20 #0x00500, R1     // 1280 bytes (2 rows * 640)
    LDI:8 #0x03, R2         // amber
crop_loop:
    STB R2, @R0
    ADDN #1, R0
    ADDN2 #-1, R1
    CMP #0x0, R1
    BNE crop_loop
    RET

// Helper: draw 2x2-px accent inside 4x4 cell at R5 with color R7
plot_block4:
    STB R7, @R5
    LDI:8 #0x01, R13
    STB R7, @(R13,R5)
    LDI:20 #0x00280, R13
    STB R7, @(R13,R5)
    LDI:20 #0x00281, R13
    STB R7, @(R13,R5)
    RET

// Helper: draw VU bar at R0 (width R1 pixels, 12 px tall, max 256 px)
// Colors: normal green (6) for x < 192, peak red (4) for x >= 192
draw_vu_bar:
    ST RP, @-R15
    STM1 (R8,R9)
    MOV R0, R8              // row start ptr
    MOV R1, R9              // active width
    LDI:8 #0x0C, R2         // 12 rows tall
vu_row_lp:
    MOV R8, R3
    LDI:8 #0x00, R4         // x = 0..255
vu_px_lp:
    LDI:20 #0x00100, R5
    CMP R5, R4
    BGE vu_px_done
    CMP R9, R4
    BC vu_px_on
    LDI:8 #0x02, R5         // dim slate track bg
    BRA vu_px_st
vu_px_on:
    LDI:8 #0xC0, R5         // 192 threshold
    CMP R5, R4
    BC vu_px_green
    LDI:8 #0x04, R5         // hot red
    BRA vu_px_st
vu_px_green:
    LDI:8 #0x06, R5         // green
vu_px_st:
    STB R5, @R3
    ADDN #1, R3
    ADDN #1, R4
    BRA vu_px_lp
vu_px_done:
    LDI:20 #0x00280, R5
    ADD R5, R8
    ADDN2 #-1, R2
    CMP #0x0, R2
    BNE vu_row_lp
    LDM1 (R8,R9)
    LD @R15+, RP
    RET

// Helper: call real firmware osd_draw_string(0xC004CF2C, str=R5, x=R6, y=R7)
// Caller passes fg=R0, bg=R1. Uses R10 = fb_ptr.
draw_hud_str:
    ST RP, @-R15
    ADDSP #-0x018
    ST R10, @R15
    LDI:20 #0x00280, R2     // stride = 640
    LDI:8 #0x06, R13
    STH R2, @(R13,R15)
    LDI:20 #0x01E0, R2      // height = 480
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
str_rec:
    .asciz "REC 1080p25 MJPG 2.35"
fmt_hud:
    .asciz "ZEB:%d PEAK:%d VU:LR"
str_audio:
    .asciz "AUDIO:L/R  HDMI:DMA"

.align 4
hud_dyn_buf:
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
