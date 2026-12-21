.syntax unified
.thumb
.section .text
.global _start
.thumb_func
.type _start, %function
_start:
    ldr r4, =STATUS_ADDR
    ldr r0, =0x4d445354
    str r0, [r4]
    movs r0, #1
    str r0, [r4, #4]
    movs r0, #1
    str r0, [r4, #8]

    ldr r0, =REAL_DTB_DST
    ldr r1, =REAL_DTB_SRC
    ldr r2, =REAL_DTB_SIZE
    ldr r3, =0x4c444fb4
    blx r3

    ldr r3, =0x4c4662cc
    orr r3, r3, #1
    blx r3

    ldr r0, [r4, #8]
    orr r0, r0, #2
    str r0, [r4, #8]

    ldr r0, =0x4c4d6ec0
    ldr r0, [r0]
    str r0, [r4, #16]
    cmp r0, #0
    bne handoff

    ldr r0, =0x10001f0c
    ldr r1, [r0]
    bic r1, r1, #0xff
    orr r1, r1, #0x21
    str r1, [r0]

    ldr r0, [r4, #8]
    orr r0, r0, #4
    str r0, [r4, #8]

    ldr r0, =0x10001088
    ldr r1, =0x04800000
    str r1, [r0]
    ldr r0, [r4, #8]
    orr r0, r0, #0x20
    str r0, [r4, #8]

    ldr r0, =0x10001150
    movs r1, #0x80
    orr r1, r1, #0x100
    str r1, [r0]
    ldr r0, =0x10001154
    str r1, [r0]
    ldr r0, [r4, #8]
    orr r0, r0, #0x40
    str r0, [r4, #8]

    ldr r0, =0x10209100
    movs r6, #0
    ldr r3, =128
1:
    str r6, [r0], #4
    subs r3, r3, #1
    bne 1b
    ldr r0, [r4, #8]
    orr r0, r0, #0x80
    str r0, [r4, #8]

    ldr r0, =0x10000000
    ldr r1, [r0]
    ldr r2, =0xfffffcff
    and r1, r1, r2
    str r1, [r0]
    ldr r0, [r4, #8]
    orr r0, r0, #0x100
    str r0, [r4, #8]

    ldr r0, =0x10006000
    ldr r1, =0x0b160001
    str r1, [r0]
    ldr r0, =0x10006008
    ldr r1, [r0]
    ldr r2, =0x00200000
    orr r1, r1, r2
    str r1, [r0]
    ldr r0, [r4, #8]
    orr r0, r0, #0x200
    str r0, [r4, #8]

    movs r0, #1
    ldr r3, =0x4c41c158
    orr r3, r3, #1
    blx r3

    ldr r0, [r4, #8]
    orr r0, r0, #8
    str r0, [r4, #8]

#ifdef SKIP_RELEASE
    b handoff
#endif

    movw r0, #0x040b
    movt r0, #0x8200
    movs r1, #6
    movs r2, #1
    movs r3, #0
    push {r3}
    push {r3}
    push {r3}
    push {r3}
    ldr r12, =0x4c43e0dc
    orr r12, r12, #1
    blx r12
    add sp, sp, #16
    str r0, [r4, #12]
    ldr r1, [r4, #8]
    orr r1, r1, #16
    str r1, [r4, #8]

handoff:
    ldr r0, =KERNEL_ADDR
    ldr r1, =DTB_DST
    movs r2, #0
    movs r3, #1
    ldr r12, =0x4c43e0fc
    orr r12, r12, #1
    blx r12
1:
    b 1b
.ltorg
