#!/bin/sh
set -eu
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
as --32 tests/avx.S -o "$tmp/a.o"
ld -m elf_i386 -Ttext 0x7c00 --oformat binary -e 0x7c00 "$tmp/a.o" -o "$tmp/a.img"
truncate -s 4M "$tmp/a.img"
q=${QEMU_SHARE:-/usr/share}
rc=0
timeout 10 qemu-system-x86_64 -L "$q/qemu" -bios "$q/seabios/bios-256k.bin" -machine q35 -accel tcg -cpu max -m 128 -vga none -display none -nic none -no-reboot -device isa-debug-exit,iobase=0xf4,iosize=4 -drive file="$tmp/a.img",format=raw,if=virtio,snapshot=on || rc=$?
test "$rc" = 33
echo 'TCG AVX PASS'
