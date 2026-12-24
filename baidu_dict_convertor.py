#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
baidu_dict_convertor — 百度输入法词库四格式任意互转工具
Baidu IME dictionary converter: arbitrary conversion among four formats.

四种格式 / Four formats:
  win_user      Windows 版用户词库 (.bin, <cnword> 段，魔改 base64 + MASK 异或位旋转)
                Windows user dictionary export
  win_special   Windows 版专项/分类词库 (.bdict, 0x350 头 + 拼音索引对 + UTF-16LE 词)
                Windows specialized/category dictionary
  linux_user    Linux 版用户词库 (fcitx-baidupinyin 导入/导出文本, UTF-16LE BOM,
                词(拼音|拼音) 频度)
                Linux user dictionary import/export text
  plain         词库明文 (UTF-8, 词<TAB>拼音1 拼音2<TAB>频度; 兼容读入百度 UTF-16LE 明文)
                Plain text dictionary

任何两种格式之间均可通过 `convert -f <src> -t <dst>` 直接互转，内部统一为
Entry(word, pinyin, freq, extra) 中间模型，避免 N*(N-1) 条专用转换代码。

同时保留旧工具 baidu_dict_import.py 的全部子命令：decode / parse-bdict / import / count。

Author: WorkBuddy agent (2026-12-21 ~ 2026-12-24)
License: MIT
"""

import argparse
import ctypes
import glob
import hashlib
import os
import re
import shutil
import struct
import sys
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

# ============================================================
# 常量 / Constants
# ============================================================

BIN_MASK = 0x2D382324
BIN_TABLE = b"qogjOuCRNkfil5p4SQ3LAmxGKZTdesvB6z_YPahMI9t80rJyHW1DEwFbc7nUVX2-"
BIN_DECODE_TABLE = bytes.maketrans(BIN_TABLE, bytes(range(64)))
BIN_ENCODE_TABLE = bytes(range(64)).translate(
    bytes.maketrans(bytes(range(64)), BIN_TABLE)
)

BDICT_HEADER_SIZE = 0x350
BDICT_SM = ["c", "d", "b", "f", "g", "h", "ch", "j", "k", "l", "m", "n", "",
            "p", "q", "r", "s", "t", "sh", "zh", "w", "x", "y", "z"]
BDICT_YM = ["uang", "iang", "iong", "ang", "eng", "ian", "iao", "ing", "ong",
            "uai", "uan", "ai", "an", "ao", "ei", "en", "er", "ua", "ie", "in",
            "iu", "ou", "ia", "ue", "ui", "un", "uo", "a", "e", "i", "o", "u", "v"]
BDICT_SM_INDEX = {s: i for i, s in enumerate(BDICT_SM)}
BDICT_YM_INDEX = {s: i for i, s in enumerate(BDICT_YM)}

FORMAT_ALIASES = {
    "win_user": "win_user", "win-user": "win_user", "winuser": "win_user",
    "bdpybin": "win_user", "win_bin": "win_user", "winbin": "win_user",
    "win_special": "win_special", "win-special": "win_special",
    "winspecial": "win_special", "bdict": "win_special",
    "linux_user": "linux_user", "linux-user": "linux_user",
    "linuxuser": "linux_user", "linux_bin": "linux_user",
    "plain": "plain", "txt": "plain", "plaintext": "plain", "text": "plain",
}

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
USER_DATA_CANDIDATES = [os.path.expanduser("~/.config/BaiduPY.user/data/")]

PAREN_RE = re.compile(r"^(.+?)\(([^()]*)\)\s*(\d+)?(.*)$")


@dataclass
class Entry:
    """统一中间词库条目 / Canonical dictionary entry."""
    word: str
    pinyin: List[str] = field(default_factory=list)
    freq: int = 1
    extra: List[str] = field(default_factory=list)

    @property
    def py_str(self) -> str:
        return "|".join(self.pinyin)

    def baidu_line(self, include_extra: bool = False) -> str:
        """词(拼音|拼音) 频度 [附加字段]"""
        base = f"{self.word}({self.py_str}) {max(1, self.freq)}"
        if include_extra and self.extra:
            return base + " " + " ".join(self.extra)
        return base

    def plain_line(self) -> str:
        return f"{self.word}\t{' '.join(self.pinyin)}\t{max(1, self.freq)}"


def norm_format(name: str) -> str:
    key = name.strip().lower().lstrip(".")
    if key not in FORMAT_ALIASES:
        raise SystemExit(
            f"[!] 未知格式 '{name}'，可选: {', '.join(sorted(set(FORMAT_ALIASES.values())))}"
        )
    return FORMAT_ALIASES[key]


# ============================================================
# 格式 1：Windows 版用户词库 .bin（可逆编解码）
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
        for _ in range(3 - base64_remainder):
            assert transformed.pop() == 0

    result = bytearray()
    i = 0
    for i in range(0, len(transformed) // 4 * 4, 4):
        chunk = BIN_MASK ^ int.from_bytes(transformed[i: i + 4], byteorder="little")
        chunk = (chunk & 0x1FFFFFFF) << 3 | chunk >> 29
        result += chunk.to_bytes(4, byteorder="little")

    if remainder := transformed[i + 4:]:
        chunk = BIN_MASK ^ int.from_bytes(remainder, byteorder="little")
        result += chunk.to_bytes(4, byteorder="little")[: len(remainder)]

    return bytes(result)


def encode_bin_line(raw: bytes) -> bytes:
    """decode_bin_line 的精确逆运算：UTF-16LE 明文行 → 百度 bin 编码行。"""
    assert len(raw) % 2 == 0, f"UTF-16LE 行长度必须为偶数: {len(raw)}"
    transformed = bytearray()
    full = len(raw) // 4 * 4
    for i in range(0, full, 4):
        chunk = int.from_bytes(raw[i: i + 4], byteorder="little")
        t = (((chunk >> 3) | (chunk << 29)) & 0xFFFFFFFF) ^ BIN_MASK
        transformed += t.to_bytes(4, byteorder="little")
    tail = raw[full:]
    if tail:
        t = int.from_bytes(tail, byteorder="little") ^ BIN_MASK
        transformed += t.to_bytes(4, byteorder="little")[: len(tail)]

    remainder = len(raw) % 3
    if remainder:
        transformed += b"\x00" * (3 - remainder)
    assert len(transformed) % 3 == 0

    out = bytearray()
    for i in range(0, len(transformed), 3):
        b0, b1, b2 = transformed[i], transformed[i + 1], transformed[i + 2]
        hb = ((b0 >> 2) & 0x30) | ((b1 >> 4) & 0x0C) | ((b2 >> 6) & 0x03)
        out += bytes((
            BIN_ENCODE_TABLE[b0 & 0x3F],
            BIN_ENCODE_TABLE[b1 & 0x3F],
            BIN_ENCODE_TABLE[b2 & 0x3F],
            BIN_ENCODE_TABLE[hb],
        ))
    out += bytes((65 + remainder, 0))
    assert decode_bin_line(bytes(out)) == raw, "bin 自校验失败"
    return bytes(out)


def _iter_win_user_plaintext_lines(path: str):
    """把 .bin 逐行解码为 UTF-16LE 明文字串。

    真实 Windows 导出布局（issue #204，75947 行实测 0 失败）：
      [1 字节文件头] + 每行 [1 字节行前缀][编码数据(末字节 0x00)][0x0A]
    """
    with open(path, "rb") as _f:
        raw = _f.read()
    body = raw[1:]
    for line in body.split(b"\n"):
        if len(line) < 2:
            continue
        data = line[1:]
        try:
            yield decode_bin_line(data).decode("utf-16-le", errors="replace")
        except AssertionError:
            continue


def read_win_user(path: str) -> List[Entry]:
    entries: List[Entry] = []
    cn_flag = False
    for line in _iter_win_user_plaintext_lines(path):
        line = line.lstrip("\ufeff").rstrip("\r")
        if line == "<cnword>":
            cn_flag = True
            continue
        if cn_flag and line in ("<enword>", "<sysusrword>"):
            break
        if not cn_flag or not line:
            continue
        m = PAREN_RE.match(line)
        if not m:
            continue
        word, py, freq_s, rest = m.groups()
        py_list = [p for p in py.split("|") if p]
        freq = int(freq_s) if freq_s else 1
        extra = rest.split() if rest.strip() else []
        entries.append(Entry(word, py_list, freq, extra))
    return entries


def write_win_user(path: str, entries: List[Entry]) -> int:
    """生成 Windows 百度输入法 .bin（与 issue #204 解码器字节级兼容）。"""
    lines = ["<cnword>"] + [e.baidu_line(include_extra=True) for e in entries]
    with open(path, "wb") as out:
        out.write(b"\x00")  # 1 字节文件头
        for text in lines:
            enc = encode_bin_line(text.encode("utf-16-le"))
            out.write(b"\x00")  # 1 字节行前缀（解码器跳过）
            out.write(enc)
            out.write(b"\n")
    return len(entries)


# ============================================================
# 格式 2：Windows 版专项/分类词库 .bdict（可逆）
# ============================================================

def split_syllable(syl: str) -> Optional[Tuple[int, int]]:
    """把拼音音节拆成 (声母索引, 韵母索引)，遵循百度自定义表。"""
    s = syl.strip().lower().replace("ü", "v")
    for sm in BDICT_SM:
        if sm and s.startswith(sm):
            ym = s[len(sm):]
            if ym in BDICT_YM_INDEX:
                return BDICT_SM_INDEX[sm], BDICT_YM_INDEX[ym]
    # 零声母：BDICT_SM 中 "" 位于索引 12
    if s in BDICT_YM_INDEX:
        return BDICT_SM_INDEX[""], BDICT_YM_INDEX[s]
    return None


def read_win_special(path: str) -> List[Entry]:
    with open(path, "rb") as _f:
        data = _f.read()
    pos = BDICT_HEADER_SIZE
    words: List[Entry] = []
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
        words.append(Entry(word, pinyin, 1))
    return words


def write_win_special(path: str, entries: List[Entry],
                      header: Optional[bytes] = None) -> Tuple[int, int]:
    """生成 .bdict。返回 (写入条数, 跳过条数)。"""
    hdr = header if header is not None else bytes(BDICT_HEADER_SIZE)
    hdr = hdr.ljust(BDICT_HEADER_SIZE, b"\x00")[:BDICT_HEADER_SIZE]
    out = bytearray(hdr)
    written = skipped = 0
    for e in entries:
        if not (1 <= len(e.pinyin) <= 20) or len(e.pinyin) != len(e.word):
            skipped += 1
            continue
        pairs = []
        for syl in e.pinyin:
            idx = split_syllable(syl)
            if idx is None:
                pairs = []
                break
            pairs.append(idx)
        if not pairs:
            skipped += 1
            continue
        out += struct.pack("<I", len(pairs))
        for s, y in pairs:
            out += bytes((s, y))
        out += e.word.encode("utf-16-le")
        written += 1
    with open(path, "wb") as f:
        f.write(out)
    return written, skipped


# ============================================================
# 格式 3：Linux 版用户词库（引擎导入/导出文本）
# ============================================================

def _read_text_auto(path: str) -> str:
    with open(path, "rb") as _f:
        raw = _f.read()
    if raw[:2] == b"\xff\xfe":
        return raw.decode("utf-16-le", errors="replace").lstrip("\ufeff")
    if raw[:2] == b"\xfe\xff":
        return raw.decode("utf-16-be", errors="replace").lstrip("\ufeff")
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_baidu_text_line(line: str) -> Optional[Entry]:
    """解析 `词(pin|pin) 频度 [附加...]`。"""
    m = PAREN_RE.match(line.strip())
    if not m:
        return None
    word, py, freq_s, rest = m.groups()
    py_list = [p for p in py.split("|") if p]
    freq = int(freq_s) if freq_s else 1
    extra = rest.split() if rest.strip() else []
    return Entry(word, py_list, freq, extra)


def read_linux_user(path: str) -> List[Entry]:
    entries: List[Entry] = []
    for line in _read_text_auto(path).splitlines():
        line = line.lstrip("\ufeff").strip()
        if not line:
            continue
        e = parse_baidu_text_line(line)
        if e:
            entries.append(e)
    return entries


def write_linux_user(path: str, entries: List[Entry]) -> int:
    """UTF-16LE BOM + `词(pin|pin) 频度`，与引擎 userword_import / export 对齐。"""
    with open(path, "wb") as out:
        out.write(b"\xff\xfe")
        for e in entries:
            out.write(e.baidu_line().encode("utf-16-le"))
            out.write(b"\n\x00")
    return len(entries)


# ============================================================
# 格式 4：词库明文（UTF-8 通用文本）
# ============================================================

def read_plain(path: str) -> List[Entry]:
    entries: List[Entry] = []
    for line in _read_text_auto(path).splitlines():
        line = line.lstrip("\ufeff").strip()
        if not line or line.startswith(("#", "<cnword>", "<enword>", "<sysusrword>", "=====")):
            continue
        # 优先尝试百度括号格式
        e = parse_baidu_text_line(line)
        if e:
            entries.append(e)
            continue
        # 通用 TAB 分隔：词<TAB>拼音<TAB>频度
        parts = line.split("\t")
        if len(parts) >= 2:
            word = parts[0].strip()
            py = [p for p in re.split(r"[| ,]+", parts[1].strip()) if p]
            freq = 1
            if len(parts) >= 3 and parts[2].strip().isdigit():
                freq = int(parts[2].strip())
            if word:
                entries.append(Entry(word, py, freq))
            continue
        # 空格分隔：词 拼音1 拼音2 ... 频度（末列为数字时视为频度）
        sp = line.split()
        if len(sp) >= 2:
            freq = 1
            if sp[-1].isdigit():
                freq = int(sp[-1])
                sp = sp[:-1]
            word, py = sp[0], sp[1:]
            entries.append(Entry(word, py, freq))
    return entries


def write_plain(path: str, entries: List[Entry], style: str = "tsv") -> int:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for e in entries:
            line = e.plain_line() if style == "tsv" else e.baidu_line()
            f.write(line + "\n")
    return len(entries)


# ============================================================
# 格式分派与自动探测
# ============================================================

READERS = {
    "win_user": read_win_user,
    "win_special": read_win_special,
    "linux_user": read_linux_user,
    "plain": read_plain,
}


def detect_format(path: str) -> str:
    with open(path, "rb") as _f:
        raw = _f.read()
    if raw[:2] == b"\xff\xfe":
        # Linux 用户词库：UTF-16LE BOM + 明文 `词(pin|pin) 频度`
        body = raw[2:].decode("utf-16-le", errors="replace")
        for line in body.splitlines()[:5]:
            if PAREN_RE.match(line.lstrip("\ufeff").strip()):
                return "linux_user"
        return "linux_user"
    if raw[:2] == b"\xfe\xff" or raw[:3] == b"\xef\xbb\xbf":
        return "plain"
    # 优先尝试 Windows .bin：首行解码后应为 <cnword> 或 词(pin|pin)
    first_line = raw[1:].split(b"\n", 1)[0]
    if len(first_line) >= 2:
        try:
            decoded = decode_bin_line(first_line[1:]).decode("utf-16-le")
            if decoded.lstrip("\ufeff") == "<cnword>" or PAREN_RE.match(decoded):
                return "win_user"
        except (UnicodeDecodeError, AssertionError):
            pass
    # 检查 .bdict 结构（0x350 处 py_len 合法且后续 UTF-16LE 可读）
    if len(raw) > BDICT_HEADER_SIZE + 8:
        py_len = struct.unpack_from("<I", raw, BDICT_HEADER_SIZE)[0]
        if 1 <= py_len <= 20 and BDICT_HEADER_SIZE + 4 + py_len * 4 <= len(raw):
            word = raw[BDICT_HEADER_SIZE + 4 + py_len * 2:
                       BDICT_HEADER_SIZE + 4 + py_len * 4].decode("utf-16-le", errors="strict")
            if word and all("\u4e00" <= c <= "\u9fff" or c.isalnum() for c in word):
                return "win_special"
    # 可打印 UTF-8 文本
    try:
        text = raw.decode("utf-8")
        sample = text[:8192]
        if sample and all(c.isprintable() or c in "\r\n\t" for c in sample):
            return "plain"
    except UnicodeDecodeError:
        pass
    raise SystemExit(f"[!] 无法自动识别格式，请显式指定 -f: {path}")


def load_entries(path: str, fmt: Optional[str] = None) -> Tuple[str, List[Entry]]:
    fmt = norm_format(fmt) if fmt else detect_format(path)
    return fmt, READERS[fmt](path)


def save_entries(path: str, fmt: str, entries: List[Entry], **kwargs) -> int:
    fmt = norm_format(fmt)
    if fmt == "win_user":
        return write_win_user(path, entries)
    if fmt == "win_special":
        n, skipped = write_win_special(path, entries, kwargs.get("header"))
        if skipped:
            print(f"[!] 跳过 {skipped} 条（.bdict 要求音节数=字数且 ≤20，拼音须在百度音节表内）")
        return n
    if fmt == "linux_user":
        return write_linux_user(path, entries)
    return write_plain(path, entries, kwargs.get("style", "tsv"))


# ============================================================
# 旧工具命令兼容：引擎调用（decode / parse-bdict / import / count）
# ============================================================

def find_engine():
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


class BaiduEngine:
    NOOP = ctypes.CFUNCTYPE(ctypes.c_int64)

    def __init__(self):
        so, sys_dir, user_dir = find_engine()
        self.user_dir = user_dir
        self.lib = ctypes.CDLL(so)
        vtable = (self.NOOP * 16)(*[self.NOOP(lambda *a: 0) for _ in range(16)])
        buf = (ctypes.c_char * 72)()
        ptr = ctypes.cast(buf, ctypes.c_void_p)
        ctypes.memmove(ptr, ctypes.addressof(vtable), 8)
        fake_obj = ctypes.cast(ptr, ctypes.c_void_p)
        create = self.lib._ZN7iptcore8InputLib6createEPNS_11PlatformEnvEPNS_6NetManEPKcS6_
        create.restype = ctypes.c_void_p
        create.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
        self.inputlib = create(fake_obj, fake_obj, sys_dir.encode(), user_dir.encode())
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
    parent = os.path.dirname(user_dir.rstrip("/"))
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dest = f"{parent}/BaiduPY.user.backup-{stamp}"
    shutil.copytree(user_dir, dest)
    return dest


# ============================================================
# CLI
# ============================================================

def cmd_convert(args):
    src_fmt, entries = load_entries(args.input, args.src)
    dst_fmt = norm_format(args.dst)
    save_entries(args.output, dst_fmt, entries)
    print(f"[convert] {src_fmt} ({len(entries)} 条) → {dst_fmt}: {args.output}")


def cmd_info(args):
    fmt, entries = load_entries(args.input, args.fmt)
    print(f"[info] 格式: {fmt}  条目: {len(entries)}")
    print(f"[info] 大小: {os.path.getsize(args.input)} bytes")
    freqs = [e.freq for e in entries]
    if freqs:
        print(f"[info] 频度: min={min(freqs)} max={max(freqs)}")
    for e in entries[:8]:
        print(f"       {e.word}  [{e.py_str}]  {e.freq}")


def cmd_merge(args):
    seen = {}
    for path in args.inputs:
        fmt, entries = load_entries(path, args.fmt)
        print(f"[merge] {os.path.basename(path)} ({fmt}): {len(entries)} 条")
        for e in entries:
            key = (e.word, e.py_str)
            if key in seen:
                seen[key].freq = max(seen[key].freq, e.freq)
            else:
                seen[key] = Entry(e.word, list(e.pinyin), e.freq, list(e.extra))
    merged = list(seen.values())
    dst = norm_format(args.dst)
    save_entries(args.output, dst, merged)
    print(f"[merge] 合计去重 {len(merged)} 条 → {dst}: {args.output}")


def cmd_decode(args):
    """旧命令：Windows .bin → UTF-16LE 明文（保留 <cnword> 结构）。"""
    raw = open(args.input, "rb").read()
    ok = fail = 0
    with open(args.output, "wb") as out:
        out.write(b"\xff\xfe")
        for line in raw[1:].split(b"\n"):
            if len(line) >= 2:
                try:
                    out.write(decode_bin_line(line[1:]))
                    out.write(b"\n\0")
                    ok += 1
                except AssertionError:
                    fail += 1
    print(f"[decode] 成功 {ok} 行, 失败 {fail} 行 → {args.output}")


def cmd_parse_bdict(args):
    lines = []
    total = 0
    inputs = (sorted(glob.glob(args.inputs[0]))
              if len(args.inputs) == 1 and any(c in args.inputs[0] for c in "*?[")
              else args.inputs)
    for path in inputs:
        words = read_win_special(path)
        total += len(words)
        print(f"[bdict] {os.path.basename(path)}: {len(words)} 条")
        for e in words:
            lines.append(e.baidu_line())
    if args.output:
        with open(args.output, "wb") as f:
            for line in lines:
                f.write(line.encode("utf-16-le") + b"\n\0")
        print(f"[bdict] 合计 {total} 条 → {args.output}")
    else:
        print("\n".join(lines[:20]))
        print(f"... 共 {total} 条（用 -o 保存）")


def cmd_count(args):
    print(f"[count] 当前用户词库中文词数: {BaiduEngine().count()}")


def cmd_import(args):
    src = args.input
    if not os.path.exists(src):
        raise SystemExit(f"[!] 输入文件不存在: {src}")
    if not args.no_backup:
        _, _, user_dir = find_engine()
        print(f"[import] 已备份词库 → {backup_user_data(user_dir)}")
    eng = BaiduEngine()
    before = eng.count()
    t0 = time.time()
    n = eng.import_file(src)
    dt = time.time() - t0
    after = eng.count()
    print(f"[import] 导入返回: {n} 条 (耗时 {dt:.2f}s)，词数 {before} → {after}")
    print(f"[import] save 返回: {eng.save()}")
    final = BaiduEngine().count()
    print(f"[import] 重新加载词数: {final}")
    if final >= after:
        print("[import] 导入完成并已持久化")
    else:
        print(f"[import] 重新加载词数少于导入后（{final} < {after}），引擎可能去重或拒绝部分词条")
    print("[import] 提示：请重启百度输入法/面板以加载新词库")


def main():
    parser = argparse.ArgumentParser(
        description="百度输入法词库四格式任意互转工具 / Baidu IME dictionary converter",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("convert", help="四类词库任意互转 / Convert between any two formats")
    p.add_argument("-i", "--input", required=True, help="输入文件 / Input file")
    p.add_argument("-o", "--output", required=True, help="输出文件 / Output file")
    p.add_argument("-f", "--from", dest="src", help="输入格式（省略则自动探测）")
    p.add_argument("-t", "--to", dest="dst", required=True,
                   help="输出格式: win_user / win_special / linux_user / plain")
    p.set_defaults(func=cmd_convert)

    p = sub.add_parser("info", help="探测格式并查看统计 / Inspect dictionary")
    p.add_argument("-i", "--input", required=True)
    p.add_argument("-f", "--fmt", help="强制指定输入格式")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("merge", help="合并多份词库并去重 / Merge dictionaries")
    p.add_argument("-i", "--inputs", nargs="+", required=True)
    p.add_argument("-o", "--output", required=True)
    p.add_argument("-f", "--fmt", help="统一输入格式（省略则逐个探测）")
    p.add_argument("-t", "--to", dest="dst", default="plain")
    p.set_defaults(func=cmd_merge)

    p = sub.add_parser("decode", help="[兼容] 解码 Windows .bin → UTF-16LE 明文")
    p.add_argument("input")
    p.add_argument("-o", "--output", required=True)
    p.set_defaults(func=cmd_decode)

    p = sub.add_parser("parse-bdict", help="[兼容] 解析 .bdict 分类词库")
    p.add_argument("inputs", nargs="+")
    p.add_argument("-o", "--output")
    p.set_defaults(func=cmd_parse_bdict)

    p = sub.add_parser("import", help="[兼容] 批量导入 Linux 版百度输入法")
    p.add_argument("input")
    p.add_argument("--no-backup", action="store_true")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("count", help="[兼容] 查看当前用户词库词数")
    p.set_defaults(func=cmd_count)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
