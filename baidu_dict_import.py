#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
baidu_dict_import — 百度输入法 Linux 版词库导入工具

功能：
  decode      解码 Windows 版百度输入法导出的用户词库 .bin
  parse-bdict 解析百度 .bdict 分类词库
  import      将词库批量导入 Linux 版百度输入法（fcitx-baidupinyin）
  count       查看当前用户词库词数

适用：银河麒麟 V10 / Deepin / UOS 等 Linux 版百度输入法（引擎 libbaiduiptcore.so）。

原理（全部经实机逆向验证）：
  1. Windows bin：64 字符魔改 base64 表 + MASK 0x2D382324 异或位旋转（算法源自
     imewlconverter issue #204 社区逆向，本工具在 75947 行上验证 0 失败）。
  2. bdict：0x350 起，py_len(uint32) + 拼音索引对(py_len 对，声母1B+韵母1B)
     + 词(py_len 字 UTF-16LE)，无频度字段。
  3. 引擎导入：ctypes 调用 libbaiduiptcore.so 的
     InputLib::create(PlatformEnv*, NetMan*, sys_dict_dir, user_data_dir)
       → core = *(InputLib + 8)
       → UserDict::userword_import(core+0x8174, path, core)
       → ipt_core_save(core)
     PlatformEnv/NetMan 用 16 槽全 no-op 假 vtable 桩即可（引擎不调用其虚方法）。

风险提示：导入操作直接写引擎词库文件。工具默认先全量备份再导入，
  但仍建议在输入法非使用时段操作。

Author: WorkBuddy agent (逆向与实机验证 2026-12-21)
License: MIT
"""

import argparse
import ctypes
import glob
import hashlib
import os
import shutil
import struct
import sys
import time

# ============================================================
# 常量
# ============================================================

# Windows bin 解码
BIN_MASK = 0x2D382324
BIN_TABLE = b"qogjOuCRNkfil5p4SQ3LAmxGKZTdesvB6z_YPahMI9t80rJyHW1DEwFbc7nUVX2-"
BIN_DECODE_TABLE = bytes.maketrans(BIN_TABLE, bytes(range(64)))

# bdict 拼音表（百度自定义顺序）
BDICT_SM = ["c", "d", "b", "f", "g", "h", "ch", "j", "k", "l", "m", "n", "",
            "p", "q", "r", "s", "t", "sh", "zh", "w", "x", "y", "z"]
BDICT_YM = ["uang", "iang", "iong", "ang", "eng", "ian", "iao", "ing", "ong",
            "uai", "uan", "ai", "an", "ao", "ei", "en", "er", "ua", "ie", "in",
            "iu", "ou", "ia", "ue", "ui", "un", "uo", "a", "e", "i", "o", "u", "v"]

# Linux 版百度输入法引擎路径（自动探测）
ENGINE_CANDIDATES = [
    "/opt/apps/com.baidu.fcitx-baidupinyin/files/lib/libbaiduiptcore.so",
    "/opt/baidupinyin/files/lib/libbaiduiptcore.so",
    "/usr/lib/baidupinyin/libbaiduiptcore.so",
]
SYS_DICT_CANDIDATES = [
    "/opt/apps/com.baidu.fcitx-baidupinyin/files/share/data/",
    "/opt/baidupinyin/files/share/data/",
    "/usr/share/baidupinyin/data/",
]
USER_DATA_CANDIDATES = [
    os.path.expanduser("~/.config/BaiduPY.user/data/"),
]


def find_engine():
    """探测引擎与词库目录。"""
    so = next((p for p in ENGINE_CANDIDATES if os.path.exists(p)), None)
    sys_dir = next((p for p in SYS_DICT_CANDIDATES if os.path.isdir(p)), None)
    user_dir = next((p for p in USER_DATA_CANDIDATES if os.path.isdir(p)), None)
    if not (so and sys_dir and user_dir):
        missing = []
        if not so:
            missing.append("libbaiduiptcore.so（未找到百度输入法安装目录）")
        if not sys_dir:
            missing.append("系统词库目录")
        if not user_dir:
            missing.append("~/.config/BaiduPY.user/data/（请先运行一次百度输入法）")
        raise SystemExit("[!] 未找到百度输入法组件：\n    " + "\n    ".join(missing))
    return so, sys_dir, user_dir


# ============================================================
# Windows bin 解码
# ============================================================

def decode_bin_line(data: bytes) -> bytes:
    """解码单行百度 bin 词库（imewlconverter issue #204 算法）。"""
    assert len(data) % 4 == 2, f"长度异常: {len(data)}"
    base64_remainder = data[-2] - 65
    assert base64_remainder in {0, 1, 2} and data[-1] == 0, f"尾部异常: {data[-2:]}"

    data = data.translate(BIN_DECODE_TABLE)
    transformed = bytearray()

    for i in range(0, len(data) - 2, 4):
        high_bits = data[i + 3]
        transformed += bytes((
            data[i] | (high_bits & 0b110000) << 2,
            data[i + 1] | (high_bits & 0b1100) << 4,
            data[i + 2] | (high_bits & 0b11) << 6,
        ))

    if base64_remainder:
        for i in range(3 - base64_remainder):
            assert transformed.pop() == 0

    result = bytearray()
    for i in range(0, len(transformed) // 4 * 4, 4):
        chunk = BIN_MASK ^ int.from_bytes(transformed[i: i + 4], byteorder="little")
        chunk = (chunk & 0x1FFFFFFF) << 3 | chunk >> 29
        result += chunk.to_bytes(4, byteorder="little")

    if remainder := transformed[i + 4:]:
        chunk = BIN_MASK ^ int.from_bytes(remainder, byteorder="little")
        result += chunk.to_bytes(4, byteorder="little")[: len(remainder)]

    return result


def decode_bin(input_path: str, output_path: str) -> int:
    """解码 Windows 导出 bin → 明文 UTF-16LE 文本。返回成功行数。"""
    ok = fail = 0
    with open(input_path, "rb") as f, open(output_path, "wb") as out:
        out.write(b"\xff\xfe")  # UTF-16LE BOM
        f.seek(1)  # 跳过 bin 首字节
        for line in f:
            if data := line[1:-1]:
                try:
                    out.write(decode_bin_line(data))
                    out.write(b"\n\0")
                    ok += 1
                except AssertionError:
                    fail += 1
    print(f"[decode] 成功 {ok} 行, 失败 {fail} 行 → {output_path}")
    return ok


# ============================================================
# bdict 解析
# ============================================================

def parse_bdict(path: str):
    """解析 bdict → [(词, 拼音|拼音), ...]。"""
    data = open(path, "rb").read()
    pos = 0x350
    words = []
    while pos + 4 <= len(data):
        py_len = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        if py_len == 0 or py_len > 20:
            break
        if pos + py_len * 4 > len(data):
            break
        py_bytes = data[pos: pos + py_len * 2]
        pos += py_len * 2
        word = data[pos: pos + py_len * 2].decode("utf-16-le", errors="replace")
        pos += py_len * 2
        pinyin = []
        ok = True
        for i in range(py_len):
            s, y = py_bytes[i * 2], py_bytes[i * 2 + 1]
            if s >= len(BDICT_SM) or y >= len(BDICT_YM):
                ok = False
                break
            pinyin.append(BDICT_SM[s] + BDICT_YM[y])
        if not ok or not word:
            continue
        words.append((word, "|".join(pinyin)))
    return words


def cmd_parse_bdict(args):
    lines = []
    total = 0
    for path in sorted(glob.glob(args.inputs) if len(args.inputs) == 1 and
                       any(c in args.inputs for c in "*?[") else args.inputs):
        words = parse_bdict(path)
        total += len(words)
        print(f"[bdict] {os.path.basename(path)}: {len(words)} 条")
        for w, p in words:
            lines.append(f"{w}({p}) 1")
    if args.output:
        with open(args.output, "wb") as f:
            for l in lines:
                f.write(l.encode("utf-16-le") + b"\n\0")
        print(f"[bdict] 合计 {total} 条 → {args.output}")
    else:
        print("\n".join(lines[:20]))
        print(f"... 共 {total} 条（用 -o 保存）")


# ============================================================
# 引擎 ctypes 调用链
# ============================================================

class BaiduEngine:
    """Linux 版百度输入法引擎封装（ctypes）。"""

    NOOP = ctypes.CFUNCTYPE(ctypes.c_int64)

    def __init__(self):
        so, sys_dir, user_dir = find_engine()
        self.user_dir = user_dir
        self.lib = ctypes.CDLL(so)

        # 16 槽全 no-op 假 vtable 桩（引擎不调用 PlatformEnv/NetMan 虚方法）
        vtable = (self.NOOP * 16)(*[self.NOOP(lambda *a: 0) for _ in range(16)])
        buf = (ctypes.c_char * 72)()
        ptr = ctypes.cast(buf, ctypes.c_void_p)
        ctypes.memmove(ptr, ctypes.addressof(vtable), 8)
        fake_obj = ctypes.cast(ptr, ctypes.c_void_p)

        create = self.lib._ZN7iptcore8InputLib6createEPNS_11PlatformEnvEPNS_6NetManEPKcS6_
        create.restype = ctypes.c_void_p
        create.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
        # 参数 3 = 系统词库目录，参数 4 = 用户数据目录（传反会导致词库被"迁移"！）
        self.inputlib = create(fake_obj, fake_obj,
                               sys_dir.encode(), user_dir.encode())
        if not self.inputlib:
            raise SystemExit("[!] 引擎创建失败")
        self.core = ctypes.c_void_p.from_address(self.inputlib + 8).value
        if not self.core:
            raise SystemExit("[!] 引擎核心为空")

    def count(self) -> int:
        fn = self.lib.ipt_usword_get_cnword_count
        fn.restype = ctypes.c_uint
        fn.argtypes = [ctypes.c_void_p]
        return fn(self.core)

    def import_file(self, path: str) -> int:
        """批量导入 UTF-16LE 文本（格式：词(拼音|拼音) 频度）。返回导入条数。"""
        fn = self.lib._ZN4usr38UserDict15userword_importEPKcP9s_iptcore
        fn.restype = ctypes.c_int
        fn.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
        return fn(self.core + 0x8174, path.encode(), self.core)

    def export(self, path: str) -> int:
        fn = self.lib.ipt_export_cnword
        fn.restype = ctypes.c_int
        fn.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        return fn(self.core, path.encode())

    def save(self) -> int:
        fn = self.lib.ipt_core_save
        fn.restype = ctypes.c_int
        fn.argtypes = [ctypes.c_void_p]
        return fn(self.core)


def backup_user_data(user_dir: str) -> str:
    """全量备份用户词库目录。"""
    parent = os.path.dirname(user_dir.rstrip("/"))
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dest = f"{parent}/BaiduPY.user.backup-{stamp}"
    shutil.copytree(user_dir, dest)
    return dest


def cmd_count(args):
    eng = BaiduEngine()
    print(f"[count] 当前用户词库中文词数: {eng.count()}")


def cmd_import(args):
    src = args.input
    if not os.path.exists(src):
        raise SystemExit(f"[!] 输入文件不存在: {src}")

    # 1. 备份
    if not args.no_backup:
        _, _, user_dir = find_engine()
        dest = backup_user_data(user_dir)
        print(f"[import] 已备份词库 → {dest}")

    # 2. 创建引擎（从磁盘加载当前词库）
    eng = BaiduEngine()
    before = eng.count()
    print(f"[import] 导入前词数: {before}")

    # 3. 导入
    t0 = time.time()
    n = eng.import_file(src)
    dt = time.time() - t0
    after = eng.count()
    print(f"[import] 导入返回: {n} 条 (耗时 {dt:.2f}s)，词数 {before} → {after}")

    # 4. 保存落盘
    r = eng.save()
    print(f"[import] save 返回: {r}")

    # 5. 重新加载验证
    eng2 = BaiduEngine()
    final = eng2.count()
    print(f"[import] 重新加载词数: {final}")
    if final >= after:
        print(f"[import] ✅ 导入完成并已持久化")
    else:
        print(f"[import] ⚠ 重新加载词数少于导入后（{final} < {after}），"
              f"部分词条可能被引擎去重或拒绝")

    print("\n[import] 提示：请重启百度输入法/面板以加载新词库：")
    print("    pkill -x baidu-qimpanel; sleep 2")
    print("    /opt/apps/com.baidu.fcitx-baidupinyin/files/bin/baidu-qimpanel &")


# ============================================================
# 入口
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description="百度输入法 Linux 版词库导入工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("decode", help="解码 Windows 版导出的 .bin 词库")
    p.add_argument("input", help="Windows 导出的 .bin 文件")
    p.add_argument("-o", "--output", required=True, help="输出明文文件（UTF-16LE）")
    p.set_defaults(func=lambda a: decode_bin(a.input, a.output))

    p = sub.add_parser("parse-bdict", help="解析 .bdict 分类词库")
    p.add_argument("inputs", nargs="+", help=".bdict 文件（支持通配符）")
    p.add_argument("-o", "--output", help="输出文件（UTF-16LE，可导入格式）")
    p.set_defaults(func=cmd_parse_bdict)

    p = sub.add_parser("import", help="导入词库到 Linux 版百度输入法")
    p.add_argument("input", help="词库文件（UTF-16LE，格式：词(拼音|拼音) 频度）")
    p.add_argument("--no-backup", action="store_true", help="跳过备份（不建议）")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("count", help="查看当前用户词库词数")
    p.set_defaults(func=cmd_count)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
