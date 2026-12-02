/* ARM926EJ-S bare-metal startup for QEMU VersatilePB (-M versatilepb) */
    .section .vectors, "ax"
    .global _start
    .arm

_start:
    /* Disable IRQ and FIQ, stay in SVC mode */
    mrs     r0, cpsr
    orr     r0, r0, #0xC0
    msr     cpsr_c, r0

    /* Initialize SVC stack pointer */
    ldr     sp, =_stack_top

    /* Zero-initialize .bss section */
    ldr     r0, =__bss_start
    ldr     r1, =__bss_end
    mov     r2, #0
1:
    cmp     r0, r1
    bge     2f
    str     r2, [r0], #4
    b       1b
2:
    /* Jump to C entry point */
    bl      main

    /* Halt safely if main ever returns */
3:
    b       3b

    .section .text.critical, "ax"
    .global Std_EnterCritical
    .global Std_ExitCritical
    .arm

Std_EnterCritical:
    mrs     r0, cpsr
    orr     r1, r0, #0xC0
    msr     cpsr_c, r1
    bx      lr

Std_ExitCritical:
    msr     cpsr_c, r0
    bx      lr
