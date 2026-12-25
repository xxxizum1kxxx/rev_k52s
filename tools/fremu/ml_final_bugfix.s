; PENTAX K-5 IIs (1.07) Final Stock Bugfix ROM Cave (s5-filmsim-final)
; Covers: W3C-B1, W3B-B2, W3B-B1 (4 framing hooks), W3A-B5 (2 helpers), W3A-B6 + W3A-B5d (3 helpers)
; Cave: 0x107D2000..0x107D27FF (all 0xFF in stock fw/fwdc218b_dec.bin)

.org 0x107D2000

; ============================================================================
; W3C-B1: V-Shading threshold omits Highlight Correction -8 (-1 EV) shift.
; Hooked at 0x1050F906 (replaces 8 B: c4 0c aa ca ec 03 c0 10).
; Entry: R8 = isp_ctx, R10 = sv8 (already +8 if sysparam 0x2E was set).
; Calls hl_corr_eval @ 0x1050F9AE(R8) first so *(R8+0x52) is never stale!
; ============================================================================
cave_w3c_b1:
    MOV R8, R4
    LDI:32 #0x1050F9AE, R12
    CALL @R12
    LDI:8 #0x52, R13
    LDUB @(R13, R8), R0
    MOV R10, R4
    CMP #0, R0
    BEQ w3c_b1_cmp
    ADDN2 #-8, R4
w3c_b1_cmp:
    LDI:8 #0x40, R12
    CMP R12, R4
    BLE w3c_b1_skip
    LDI:8 #0x01, R0
    LDI:32 #0x1050F90E, R12
    JMP @R12
w3c_b1_skip:
    LDI:32 #0x1050F912, R12
    JMP @R12

; ============================================================================
; W3B-B2: Movie remaining-time estimator maps 24p (param 0x111 == 0) to 2500.
; Hooked at 0x1035488E (replaces 8 B: a8 24 f3 04 a1 fa 9b 09).
; Entry: R4 = fps_enum (0=24p, 1=25p, 2=30p). Must preserve delay slot ADDN2 #-1, R10!
; Exit:  R9 = fps * 100 (2400 / 2500 / 3000), jump to 0x1035489E.
; ============================================================================
cave_w3b_b2:
    ADDN2 #-1, R10
    CMP #2, R4
    BEQ w3b_b2_30
    CMP #0, R4
    BEQ w3b_b2_24
    LDI:20 #0x009C4, R9
    BRA w3b_b2_ret
w3b_b2_30:
    LDI:20 #0x00BB8, R9
    BRA w3b_b2_ret
w3b_b2_24:
    LDI:20 #0x00960, R9
w3b_b2_ret:
    LDI:32 #0x1035489E, R12
    JMP @R12

; ============================================================================
; W3B-B1: Route LV mode 0x01 (24p movie, CIS 0x09 true 24.00 fps) through
; the 16:9 movie geometry/letterbox branches alongside modes 0x04 and 0x05.
; Leaves Still 3:2 LiveView (modes 0x02 / 0x03) 100% untouched.
; ============================================================================

; Hook A @ 0x10551E1C (replaces 8 B: 00 90 a1 c0 a8 f0 e5 1f). R13=0x3770, R9=lv_obj.
cave_w3b_b1_1e1c:
    LD @(R13, R9), R0
    CMP #1, R0
    BEQ b1_1e30
    ADDN2 #-4, R0
    CMP #0x0F, R0
    BNC b1_1e62
    LDI:32 #0x10551E24, R12
    JMP @R12
b1_1e30:
    LDI:32 #0x10551E30, R12
    JMP @R12
b1_1e62:
    LDI:32 #0x10551E62, R12
    JMP @R12

; Hook B @ 0x1054AF24 (replaces 8 B: 00 4c a8 4c e2 03 00 4c). R13=0x3770, R4=lv_obj.
; Preserves delay slot 1054AF30: LDI:8 #0x5F, R0 before jumping to 0x1054AF8A.
cave_w3b_b1_af24:
    LD @(R13, R4), R12
    CMP #1, R12
    BEQ b1_af30
    CMP #4, R12
    BEQ b1_af30
    CMP #5, R12
    BEQ b1_af30
    LDI:8 #0x5F, R0
    LDI:32 #0x1054AF8A, R12
    JMP @R12
b1_af30:
    LDI:32 #0x1054AF30, R12
    JMP @R12

; Hook C @ 0x1054AFE4 (replaces 8 B: 00 4c 9b 00 01 e0 a8 4c). R13=0x3770, R4=lv_obj.
cave_w3b_b1_afe4:
    LD @(R13, R4), R12
    LDI:20 #0x001E0, R0
    CMP #1, R12
    BEQ b1_aff4
    CMP #4, R12
    BEQ b1_aff4
    CMP #5, R12
    BEQ b1_aff4
    LDI:32 #0x1054AFFA, R12
    JMP @R12
b1_aff4:
    LDI:32 #0x1054AFF4, R12
    JMP @R12

; Hook D @ 0x10555278 (replaces 8 B: 00 8c c0 04 a8 4c e2 03). R13=0x3770, R8=lv_obj.
cave_w3b_b1_5278:
    LD @(R13, R8), R12
    LDI:8 #0x00, R4
    CMP #1, R12
    BEQ b1_5286
    CMP #4, R12
    BEQ b1_5286
    CMP #5, R12
    BEQ b1_5286
    LDI:32 #0x1055528C, R12
    JMP @R12
b1_5286:
    LDI:32 #0x10555286, R12
    JMP @R12

; ============================================================================
; W3A-B5b: Slice Bulb dark-frame ratio (honor ENABLE_DARK_FRAME_TV_RATIO id 0x34
;          at *(sysparam + 0x12E), else exact double 10.0 / 7.0 instead of 1.43).
; Hooked at 0x1052FDD4 (replaces 8 B: 9f 84 3f f6 e1 47 ca 05).
; Entry: (R6, R7) = double pow(2.0, dt_mid / 5.6). R8 = this.
; NOTE:  0x106ED464 is __divdf3(double (R4,R5), double (R6,R7)).
; ============================================================================
cave_w3a_b5_ratio:
    ST R6, @-R15
    ST R7, @-R15
    LDI:32 #0x104A5A40, R12
    CALL @R12
    LDI:8 #0x34, R5
    LDI:32 #0x104A5ACE, R12
    CALL @R12
    CMP #0, R4
    BEQ b5_default_ratio
    LDI:32 #0x104A5A40, R12
    CALL @R12
    LDI:20 #0x0012E, R13
    LDUH @(R13, R4), R4
    CMP #0, R4
    BEQ b5_default_ratio
    LDI:32 #0x106EDAF2, R12   ; __floatunsidf(pct)
    CALL @R12
    MOV R4, R6
    MOV R5, R7
    LDI:32 #0x40590000, R4   ; 100.0 (hi)
    LDI:8 #0x00, R5          ; 100.0 (lo)
    LDI:32 #0x106ED464, R12  ; __divdf3(100.0, pct)
    CALL @R12
    BRA b5_do_div
b5_default_ratio:
    LDI:32 #0x3FF6DB6D, R4   ; 10.0 / 7.0 (hi)
    LDI:32 #0xB6DB6DB7, R5   ; 10.0 / 7.0 (lo)
b5_do_div:
    LD @R15+, R7
    LD @R15+, R6
    LDI:32 #0x106ED464, R12  ; __divdf3(ratio_d, pow_d)
    CALL @R12
    LDI:32 #0x1052FDE6, R12  ; __truncdfsf2 -> R10
    JMP @R12

; ============================================================================
; W3A-B5c: Always store K_q12 (fix K < 1.0f skip bug at 0x1052FEE4), clamp K
;          to [1/4096, 65535/4096], round +0.5f before __fixsfsi, clamp [1, 65535].
; Hooked at 0x1052FED6 (replaces 8 B: 8b a4 cf e5 9f 8c 10 6e).
; Entry: R8 = this, R10 = float K.
; ============================================================================
cave_w3a_b5_store:
    ; Lower clamp: K >= 0x39800000 (1.0f / 4096.0f)
    MOV R10, R4
    LDI:32 #0x39800000, R5
    LDI:32 #0x106ED3F6, R12  ; __ltsf2(K, 1/4096)
    CALL @R12
    BNC b5_lo_ok
    LDI:32 #0x39800000, R10
b5_lo_ok:
    ; Upper clamp: K <= 0x417FFF00 (65535.0f / 4096.0f)
    LDI:32 #0x417FFF00, R4
    MOV R10, R5
    LDI:32 #0x106ED3F6, R12  ; __ltsf2(65535/4096, K)
    CALL @R12
    BNC b5_hi_ok
    LDI:32 #0x417FFF00, R10
b5_hi_ok:
    MOV R10, R4
    LDI:32 #0x45800000, R5   ; 4096.0f
    LDI:32 #0x106EDA08, R12  ; __mulsf3
    CALL @R12
    LDI:32 #0x3F000000, R5   ; 0.5f rounding
    LDI:32 #0x106ED2D4, R12  ; __addsf3
    CALL @R12
    LDI:32 #0x106ED84A, R12  ; __fixsfsi
    CALL @R12
    CMP #1, R4
    BGE b5_int_lo_ok
    LDI:8 #1, R4
b5_int_lo_ok:
    LDI:20 #0x0FFFF, R12
    CMP R12, R4
    BLE b5_int_hi_ok
    LDI:20 #0x0FFFF, R4
b5_int_hi_ok:
    LDI:32 #0x1052FEFC, R12  ; store R4 -> R8+0xCCC..0xCD8 & uint16(R10*100)
    JMP @R12

; ============================================================================
; W3A-B5d + W3A-B6: Per-channel K_q12[R, Gr, Gb, B] + half-LSB (+0x800)
; rounding before every ASR #12. Preserves >= 0 floor for unsigned BLS packers!
; Frame slots: K_R = -0x40, K_B = -0x3C, K_Gr = -0x38, K_Gb = -0x34.
; ============================================================================

; Helper 1 @ 0x105303FA (replaces 8 B: 2f 8c 2f 4b af ca b7 5c).
; Computes offset[ch] = ((dark_ob[ch] * K[ch] + 0x800) >> 12) - light_ob[ch] - ped
; Preserves R11 (light_ob_Gr), R7 (light_ob_B), R6 (light_ob_Gb), R0 (flag).
cave_w3a_b6_ob_offsets:
    ST R4, @(R14, -0x44)     ; preserve stock store of ret_0e46
    LD @(R14, -0x48), R0     ; ret_0d04
    ADDN R0, R4              ; R4 = ped = ret_0d04 + ret_0e46
    LDI:20 #0x00800, R1      ; +0.5 LSB rounding constant

    ; Top-left (Gr): dark=-0x20, light=-0x30, K_Gr=-0x38 -> out=-0x10
    LD @(R14, -0x20), R12
    LD @(R14, -0x38), R10
    LD @(R14, -0x30), R11
    MUL R10, R12
    MOV MDL, R12
    ADDN R1, R12
    ASR #12, R12
    SUBN R11, R12
    SUBN R4, R12
    ST R12, @(R14, -0x10)

    ; Top-right (B): dark=-0x1C, light=-0x2C, K_B=-0x3C -> out=-0x0C
    LD @(R14, -0x1C), R12
    LD @(R14, -0x3C), R10
    LD @(R14, -0x2C), R7
    MUL R10, R12
    MOV MDL, R12
    ADDN R1, R12
    ASR #12, R12
    SUBN R7, R12
    SUBN R4, R12
    ST R12, @(R14, -0x0C)

    ; Bottom-left (Gb): dark=-0x18, light=-0x28, K_Gb=-0x34 -> out=-0x08
    LD @(R14, -0x18), R12
    LD @(R14, -0x34), R10
    LD @(R14, -0x28), R6
    MUL R10, R12
    MOV MDL, R12
    ADDN R1, R12
    ASR #12, R12
    SUBN R6, R12
    SUBN R4, R12
    ST R12, @(R14, -0x08)

    ; Bottom-right (R): dark=-0x6C, light=-0x4C, K_R=-0x40 -> out=-0x68, -0x04
    LD @(R14, -0x6C), R12
    LD @(R14, -0x40), R10
    LD @(R14, -0x4C), R0
    MUL R10, R12
    MOV MDL, R12
    ADDN R1, R12
    ASR #12, R12
    SUBN R0, R12
    SUBN R4, R12
    ST R12, @(R14, -0x68)
    ST R12, @(R14, -0x04)

    LDUB @(R14, 0x0F), R0
    LDI:32 #0x10530444, R12
    JMP @R12

; Helper 2 @ 0x105304EA (replaces 8 B: 04 9c 04 80 af ac b7 5c).
; Preserves R2, R4, R5, R6, R7, R8, R9, R11; jumps to 0x10530558.
cave_w3a_b6_bayer_loop:
    LDI:20 #0x00800, R1      ; +0.5 LSB rounding constant

    ; Top-left (Gr): @R8, @R9, off=R7, K_Gr=-0x38
    LD @R9, R12
    LD @(R14, -0x38), R10
    MUL R10, R12
    MOV MDL, R12
    ADDN R1, R12
    ASR #12, R12
    LD @R8, R0
    ADDN R7, R0
    SUBN R12, R0
    CMP #0, R0
    BGT b6_tl_ok
    LDI:8 #0, R0
b6_tl_ok:
    ST R0, @R8

    ; Top-right (B): @(4,R8), @(4,R9), off=R11, K_B=-0x3C
    LDI:8 #4, R13
    LD @(R13, R9), R12
    LD @(R14, -0x3C), R10
    MUL R10, R12
    MOV MDL, R12
    ADDN R1, R12
    ASR #12, R12
    LD @(R13, R8), R0
    ADDN R11, R0
    SUBN R12, R0
    CMP #0, R0
    BGT b6_tr_ok
    LDI:8 #0, R0
b6_tr_ok:
    ST R0, @(R13, R8)

    ; Bottom-left (Gb): @(R2,R8), @(R2,R9), off=R5, K_Gb=-0x34
    MOV R2, R13
    LD @(R13, R9), R12
    LD @(R14, -0x34), R10
    MUL R10, R12
    MOV MDL, R12
    ADDN R1, R12
    ASR #12, R12
    LD @(R13, R8), R0
    ADDN R5, R0
    SUBN R12, R0
    CMP #0, R0
    BGT b6_bl_ok
    LDI:8 #0, R0
b6_bl_ok:
    ST R0, @(R13, R8)

    ; Bottom-right (R): @(R2+4,R8), @(R2+4,R9), off=@(R14,-0x68), K_R=-0x40
    MOV R2, R13
    ADDN #4, R13
    LD @(R13, R9), R12
    LD @(R14, -0x40), R10
    MUL R10, R12
    MOV MDL, R12
    ADDN R1, R12
    ASR #12, R12
    LD @(R13, R8), R0
    LD @(R14, -0x68), R3
    ADDN R3, R0
    SUBN R12, R0
    CMP #0, R0
    BGT b6_br_ok
    LDI:8 #0, R0
b6_br_ok:
    ST R0, @(R13, R8)

    LDI:32 #0x10530558, R12
    JMP @R12

; Helper 3 @ 0x105309C0 (replaces 8 B: 2f 06 2f 8c 2f 49 af c6).
; Preserves R0 (light_B), R1, R2, R3 (dark_B), R4; sets R9, R11, R10, R6.
cave_w3a_b6_block_stats:
    LDI:20 #0x00800, R5      ; +0.5 LSB rounding constant

    ; R: dark=-0x20, light=-0x30 (R9), K_R=-0x40 -> out=-0x10
    LD @(R14, -0x20), R12
    LD @(R14, -0x40), R7
    LD @(R14, -0x30), R9
    MUL R7, R12
    MOV MDL, R12
    ADDN R5, R12
    ASR #12, R12
    SUBN R9, R12
    ST R12, @(R14, -0x10)

    ; Gr: dark=-0x1C, light=-0x2C (R11), K_Gr=-0x38 -> out=-0x0C
    LD @(R14, -0x1C), R12
    LD @(R14, -0x38), R7
    LD @(R14, -0x2C), R11
    MUL R7, R12
    MOV MDL, R12
    ADDN R5, R12
    ASR #12, R12
    SUBN R11, R12
    ST R12, @(R14, -0x0C)

    ; Gb: dark=-0x18, light=-0x28 (R10), K_Gb=-0x34 -> out=-0x08
    LD @(R14, -0x18), R12
    LD @(R14, -0x34), R7
    LD @(R14, -0x28), R10
    MUL R7, R12
    MOV MDL, R12
    ADDN R5, R12
    ASR #12, R12
    SUBN R10, R12
    ST R12, @(R14, -0x08)

    ; B: dark=R3, light=R0, K_B=-0x3C -> out=-0x04
    LD @(R14, -0x3C), R7
    MOV R3, R12
    MUL R7, R12
    MOV MDL, R12
    ADDN R5, R12
    ASR #12, R12
    SUBN R0, R12
    ST R12, @(R14, -0x04)

    ; BT.601 luma-weighted K_q12 in R6 = (77*K_R + 75*(K_Gr+K_Gb) + 29*K_B + 128) >> 8
    LD @(R14, -0x40), R12
    LDI:8 #0x4D, R8          ; 77
    MUL R8, R12
    MOV MDL, R6

    LD @(R14, -0x38), R12
    LD @(R14, -0x34), R8
    ADDN R8, R12
    LDI:8 #0x4B, R8          ; 75
    MUL R8, R12
    MOV MDL, R12
    ADDN R12, R6

    LD @(R14, -0x3C), R12
    LDI:8 #0x1D, R8          ; 29
    MUL R8, R12
    MOV MDL, R12
    ADDN R12, R6

    LDI:8 #0x80, R12         ; 128 rounding
    ADDN R12, R6
    ASR #8, R6

    LDI:32 #0x105309F6, R12
    JMP @R12
