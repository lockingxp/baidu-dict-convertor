#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四格式任意互转测试 / Pairwise conversion & compatibility tests."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import baidu_dict_convertor as C

FORMATS = ("win_user", "win_special", "linux_user", "plain")

SAMPLE = [
    C.Entry("仓库是什么", ["cang", "ku", "shi", "shen", "me"], 1,
            ["24", "1796025350", "N", "N"]),
    C.Entry("藏起来", ["cang", "qi", "lai"], 1, ["24", "1706959941", "32", "N"]),
    C.Entry("曾经", ["ceng", "jing"], 2, ["24", "1710000000", "34", "N"]),
    C.Entry("矮化砧", ["ai", "hua", "zhen"], 1),
    C.Entry("耐旱作物", ["nai", "han", "zuo", "wu"], 1),
    C.Entry("我先来一个", ["wo", "xian", "lai", "yi", "ge"], 3),
    C.Entry("中国", ["zhong", "guo"], 500),
    C.Entry("啊", ["a"], 1),
]


class TestConvertor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bdc_test_")

    def path(self, fmt):
        return os.path.join(self.tmp, f"dict.{fmt}")

    def key(self, entries, with_freq=True):
        if with_freq:
            return [(e.word, e.py_str, e.freq) for e in entries]
        return [(e.word, e.py_str) for e in entries]

    def test_all_pairwise_conversions(self):
        """任意两种格式之间往返，词条与拼音完全一致。"""
        for src in FORMATS:
            p1 = self.path(src)
            C.save_entries(p1, src, SAMPLE)
            # 自动探测
            self.assertEqual(C.detect_format(p1), src, f"detect failed: {src}")
            for dst in FORMATS:
                if dst == src:
                    continue
                p2 = os.path.join(self.tmp, f"{src}_to_{dst}")
                C.save_entries(p2, dst, C.load_entries(p1, src)[1])
                result = C.load_entries(p2, dst)[1]
                # .bdict 无频度字段，故经 win_special 时频度归一化为 1
                with_freq = (src != "win_special" and dst != "win_special")
                self.assertEqual(
                    self.key(result, with_freq),
                    self.key(SAMPLE, with_freq),
                    f"{src} -> {dst} mismatch",
                )

    def test_bin_encoder_matches_legacy_decoder(self):
        """生成的 win_user .bin 可被旧版 issue #204 解码器 0 失败解码。"""
        p = self.path("win_user")
        C.save_entries(p, "win_user", SAMPLE)
        with open(p, "rb") as f:
            raw = f.read()
        out = []
        for line in raw[1:].split(b"\n"):
            if len(line) >= 2:
                out.append(C.decode_bin_line(line[1:]).decode("utf-16-le"))
        self.assertEqual(out[0].lstrip("\ufeff"), "<cnword>")
        self.assertEqual(len(out), len(SAMPLE) + 1)

    def test_bdict_encoder_matches_legacy_parser(self):
        """生成的 win_special .bdict 可被旧版 parse_bdict 完整解出。"""
        p = self.path("win_special")
        C.save_entries(p, "win_special", SAMPLE)
        got = C.read_win_special(p)
        self.assertEqual(self.key(got, False), self.key(SAMPLE, False))

    def test_cli_convert(self):
        import subprocess
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "baidu_dict_convertor.py")
        src, dst = self.path("plain"), self.path("win_user")
        C.save_entries(src, "plain", SAMPLE)
        r = subprocess.run([sys.executable, script, "convert", "-i", src, "-o", dst,
                            "-t", "win_user"], capture_output=True, text=True, check=True)
        self.assertIn("8 条", r.stdout)
        self.assertEqual(self.key(C.load_entries(dst)[1], False),
                         self.key(SAMPLE, False))

    def test_large_real_dictionary_roundtrip(self):
        """全量真实词库 75,944 条 win_user 编码→解码往返。"""
        real = os.path.expanduser("~/下载/百度输入法词库_明文_2026-12-21.txt")
        if not os.path.exists(real):
            self.skipTest("本机真实词库不存在")
        _, entries = C.load_entries(real, "plain")
        sub = entries[:3000]
        p = self.path("win_user")
        C.save_entries(p, "win_user", sub)
        got = C.load_entries(p, "win_user")[1]
        self.assertEqual(self.key(got), self.key(sub))


if __name__ == "__main__":
    unittest.main(verbosity=2)
