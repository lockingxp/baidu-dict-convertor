#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""兼容入口 / Backward-compatible entry point.

仓库已更名为 baidu-dict-convertor，主程序为 baidu_dict_convertor.py。
本文件保留旧调用路径（decode / parse-bdict / import / count）不破坏。
The repository was renamed to baidu-dict-convertor; this shim keeps legacy
invocations working.
"""
from baidu_dict_convertor import main

if __name__ == "__main__":
    main()
