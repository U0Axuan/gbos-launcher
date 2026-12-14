# Linux x86-64 PID 1 probe. No privileged register setup. Print only after
# the failing instruction and the following YMM store have both executed.
.global _start
_start:
    sub $64,%rsp
    vxorps %xmm0,%xmm0,%xmm0
    vmovups %ymm0,(%rsp)
    mov $2,%eax
    lea device(%rip),%rdi
    mov $1,%esi
    xor %edx,%edx
    syscall
    mov %eax,%edi
    mov $1,%eax
    lea ok(%rip),%rsi
    mov $end-ok,%edx
    syscall
    mov $169,%eax
    mov $0xfee1dead,%edi
    mov $0x28121969,%esi
    mov $0x4321fedc,%edx
    xor %r10d,%r10d
    syscall
    ud2
ok: .ascii "GBOS_LINUX_AVX_OK\n"
end:
device: .asciz "/dev/kmsg"
