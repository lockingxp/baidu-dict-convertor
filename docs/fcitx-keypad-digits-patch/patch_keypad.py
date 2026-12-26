#!/usr/bin/env python3
"""生成 fcitx4 小键盘数字不参与选词的补丁副本。

从原版 libfcitx-config.so.4.1 出发，仅把 FcitxHotkeyPadToMain 跳转表中
KP_0..KP_9 的 10 个表项改为 default（返回原 sym），共 20 字节变化。

用法（在已用 dpkg-divert 保护、并把原库备份为 orig 之后）:
    python3 patch_keypad.py /path/to/libfcitx-config.so.4.1.orig /path/to/output.patched

目标版本: Debian bullseye libfcitx-config4 (97792 字节, 跳转表 vaddr 0x126e0)。
其他版本需先用 objdump 重新定位 FcitxHotkeyPadToMain 的跳转表。
"""

import struct
import sys

TABLE_VADDR = 0x126E0          # FcitxHotkeyPadToMain 跳转表虚拟地址
DEFAULT_REL = -15376           # -> 0xead0: mov %edi,%eax; retq (返回原 sym)
KP_INDICES = range(0x30, 0x3A)  # KP_0(0xffb0) .. KP_9(0xffb9), 索引 = sym - 0xff80
EXPECTED_SIZE = 97792


def file_offset_for_vaddr(data: bytes, vaddr: int) -> int:
    e_shoff = struct.unpack_from("<Q", data, 0x28)[0]
    e_shentsize = struct.unpack_from("<H", data, 0x3A)[0]
    e_shnum = struct.unpack_from("<H", data, 0x3C)[0]
    for i in range(e_shnum):
        o = e_shoff + i * e_shentsize
        _name, sh_type, _flags, sh_addr, sh_offset, sh_size = struct.unpack_from(
            "<IIQQQQ", data, o
        )
        if sh_type != 8 and sh_addr <= vaddr < sh_addr + sh_size:  # 8 = SHT_NOBITS
            return sh_offset + (vaddr - sh_addr)
    raise RuntimeError(f"无法定位 vaddr 0x{vaddr:x} 对应的文件偏移")


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    src, dst = sys.argv[1], sys.argv[2]
    orig = open(src, "rb").read()
    if len(orig) != EXPECTED_SIZE:
        raise SystemExit(
            f"[!] 文件大小 {len(orig)} != 预期 {EXPECTED_SIZE}，请先重新定位跳转表"
        )
    table_off = file_offset_for_vaddr(orig, TABLE_VADDR)
    assert table_off == TABLE_VADDR, (table_off, TABLE_VADDR)

    patched = bytearray(orig)
    for idx in KP_INDICES:
        off = table_off + idx * 4
        expect = -15216 - 16 * (idx - 0x30)
        old = struct.unpack_from("<i", patched, off)[0]
        assert old == expect, (hex(idx), old, expect)
        struct.pack_into("<i", patched, off, DEFAULT_REL)

    with open(dst, "wb") as f:
        f.write(patched)
    changed = sum(a != b for a, b in zip(orig, patched))
    print(f"[OK] 已修改 10 个跳转表项，实际差异 {changed} 字节 -> {dst}")
    assert changed == 20, changed


if __name__ == "__main__":
    main()
