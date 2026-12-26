#!/usr/bin/env bash
# 回退 fcitx4 小键盘数字补丁：移除 dpkg-divert，恢复原版库并重载 fcitx
set -e
SO=/usr/lib/x86_64-linux-gnu/libfcitx-config.so.4.1
DIV=/usr/lib/x86_64-linux-gnu/libfcitx-config.so.4.1.distrib

sudo dpkg-divert --remove --rename --divert "$DIV" "$SO"
pkill -x fcitx 2>/dev/null || true
fcitx -r 2>/dev/null || true
echo "已恢复原版 libfcitx-config.so.4.1 并重载 fcitx"
