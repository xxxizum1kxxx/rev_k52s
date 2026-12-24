// Magic Lantern-style interactive multi-page OSD menu PoC for PENTAX K-5 IIs 1.07.
// Assembled purely into emulator ROM cave 0x107CD000 by tools/fr80_asm.py.
// NEVER written to firmware on disk.
//
// Calling convention:
//   ml_menu_render(R4 = state_ptr, R5 = key_obj_ptr, R6 = fb_ptr)
//     state_ptr+0: uint32_t page   (0 = INFO, 1 = SYSPARAM)
//     state_ptr+4: uint32_t cursor (0 = row 0, 1 = row 1)
//
// Uses ONLY real firmware functions via notes/k5iis_107_stubs.h:
//   - key_is_pressed (0x104B73A2): 4WR = 0x13 toggles page, 4WD = 0x12 toggles cursor
//   - fwhdr_get_model_code (0x1047E176)
//   - sprintf (0x106EEA1A)
//   - osd_draw_string (0x1048354A)

.org 0x107CD000

ml_menu_render:
    ST RP, @-R15
    STM1 (R8,R9,R10,R11)
    ADDSP #-0x018           // stack args for osd_draw_string (0x14 B)

    MOV R4, R8              // R8 = state_ptr
    MOV R5, R9              // R9 = key_obj_ptr
    MOV R6, R10             // R10 = fb_ptr

    // Check 4WR (key 0x13) -> toggle page (0 <-> 1)
    MOV R9, R4
    LDI:8 #0x13, R5
    LDI:32 #key_is_pressed, R12
    CALL @R12
    CMP #0x0, R4
    BEQ check_down
    LD @R8, R0
    LDI:8 #0x01, R1
    EOR R1, R0
    ST R0, @R8

check_down:
    // Check 4WD (key 0x12) -> toggle cursor (0 <-> 1)
    MOV R9, R4
    LDI:8 #0x12, R5
    LDI:32 #key_is_pressed, R12
    CALL @R12
    CMP #0x0, R4
    BEQ draw_setup
    LDI:8 #0x04, R13
    LD @(R13,R8), R0
    LDI:8 #0x01, R1
    EOR R1, R0
    ST R0, @(R13,R8)

draw_setup:
    // Common osd_draw_string stack frame:
    //   +0x00 fb_ptr (u32), +0x06 stride=640 (u16), +0x0A height=480 (u16)
    ST R10, @R15
    LDI:20 #0x00280, R0     // 640 px stride
    LDI:8 #0x06, R13
    STH R0, @(R13,R15)
    LDI:20 #0x01E0, R0      // 480 px height
    LDI:8 #0x0A, R13
    STH R0, @(R13,R15)

    // Choose page 0 vs page 1
    LD @R8, R11             // R11 = page
    CMP #0x0, R11
    BNE page1

// ---------------- PAGE 0: [INFO] ----------------
    // Format dynamic line1: "MODEL:%d FR80"
    LDI:32 #fwhdr_get_model_code, R12
    CALL @R12
    MOV R4, R6              // arg2 = model code (541)
    LDI:32 #line_buf, R4
    LDI:32 #fmt_model, R5
    LDI:32 #sprintf, R12
    CALL @R12

    // Row 0: title bar (bg=2)
    LDI:32 #p0_title, R5
    LDI:8 #0x01, R6
    LDI:8 #0x01, R7
    LDI:8 #0x01, R0
    LDI:8 #0x02, R1
    CALL draw_line

    // Row 1: dynamic model (highlight if cursor==0)
    LDI:32 #line_buf, R5
    LDI:8 #0x01, R6
    LDI:8 #0x02, R7
    CALL draw_cursor_row0

    // Row 2: item 1 (highlight if cursor==1)
    LDI:32 #p0_line2, R5
    LDI:8 #0x01, R6
    LDI:8 #0x03, R7
    CALL draw_cursor_row1

    // Row 3: footer hint
    LDI:32 #footer_hint, R5
    LDI:8 #0x01, R6
    LDI:8 #0x05, R7
    LDI:8 #0x01, R0
    LDI:8 #0x00, R1
    CALL draw_line
    BRA exit_ok

// ---------------- PAGE 1: [SYSPARAM] ----------------
page1:
    LDI:32 #p1_title, R5
    LDI:8 #0x01, R6
    LDI:8 #0x01, R7
    LDI:8 #0x01, R0
    LDI:8 #0x02, R1
    CALL draw_line

    LDI:32 #p1_line1, R5
    LDI:8 #0x01, R6
    LDI:8 #0x02, R7
    CALL draw_cursor_row0

    LDI:32 #p1_line2, R5
    LDI:8 #0x01, R6
    LDI:8 #0x03, R7
    CALL draw_cursor_row1

    LDI:32 #footer_hint, R5
    LDI:8 #0x01, R6
    LDI:8 #0x05, R7
    LDI:8 #0x01, R0
    LDI:8 #0x00, R1
    CALL draw_line

exit_ok:
    LDI:8 #0x00, R4
    ADDSP #0x018
    LDM1 (R8,R9,R10,R11)
    LD @R15+, RP
    RET

// Helper: draw row with cursor highlight if state.cursor == 0
draw_cursor_row0:
    LDI:8 #0x04, R13
    LD @(R13,R8), R0
    CMP #0x0, R0
    BNE row_normal
    LDI:8 #0x01, R0
    LDI:8 #0x03, R1         // highlight bg color 3
    BRA draw_line

// Helper: draw row with cursor highlight if state.cursor == 1
draw_cursor_row1:
    LDI:8 #0x04, R13
    LD @(R13,R8), R0
    CMP #0x1, R0
    BNE row_normal
    LDI:8 #0x01, R0
    LDI:8 #0x03, R1         // highlight bg color 3
    BRA draw_line

row_normal:
    LDI:8 #0x01, R0
    LDI:8 #0x00, R1

// Helper: calls firmware osd_draw_string(ctx=0xC004CF2C, str=R5, x=R6, y=R7)
// Caller passes fg=R0, bg=R1. Uses caller's fb/stride/height from R15+0x00..0x0B.
draw_line:
    ST RP, @-R15
    ADDSP #-0x018
    // Copy fb/stride/height from caller's frame (R15+0x1C..) into our stack frame
    LDI:8 #0x1C, R13
    LD @(R15,0x1C), R2
    ST R2, @R15
    LDI:20 #0x00280, R2
    LDI:8 #0x06, R13
    STH R2, @(R13,R15)
    LDI:20 #0x01E0, R2
    LDI:8 #0x0A, R13
    STH R2, @(R13,R15)
    // fg (R0) at +0x0E, bg (R1) at +0x12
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
p0_title:
    .asciz "ML-K5IIs 1/2 [INFO]"
p0_line2:
    .asciz ">TBR 10001C00 OK"
p1_title:
    .asciz "ML-K5IIs 2/2 [PARAM]"
p1_line1:
    .asciz " LV_DEBUG_SW:  OFF"
p1_line2:
    .asciz ">PHASE_CTL_GUI: ON"
fmt_model:
    .asciz ">MODEL:%d FR80"
footer_hint:
    .asciz "[4WR]PAGE [4WD]CUR"

.align 4
line_buf:
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
    .byte 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
