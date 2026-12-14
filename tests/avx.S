# Minimal BIOS guest. Enable OSXSAVE + XMM/YMM, then run the reported opcode.
.code16
cli
lgdt descriptor
mov %cr0,%eax
and $0xfffffffb,%eax
or $3,%eax
mov %eax,%cr0
ljmp $8,$protected
.code32
protected:
mov $16,%ax
mov %ax,%ds
mov %ax,%ss
mov %cr4,%eax
or $0x40600,%eax
mov %eax,%cr4
xor %ecx,%ecx
xor %edx,%edx
mov $7,%eax
xsetbv
.byte 0xc5,0xf8,0x57,0xc0
vmovups %ymm0,0x8000
mov $0x10,%eax
outl %eax,$0xf4
hlt
.balign 8
gdt:
.quad 0,0x00cf9a000000ffff,0x00cf92000000ffff
descriptor:
.word 23
.long gdt
.org 510
.word 0xaa55
