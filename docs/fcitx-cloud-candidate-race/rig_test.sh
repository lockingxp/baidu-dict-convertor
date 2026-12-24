#!/bin/bash
# fcitx 数字选词自动化测试：N 轮 tiao+2，统计正确率
# 用法: rig_test.sh [轮数] [轮间隔秒]
export DISPLAY=:99
DBUS_SESSION_BUS_ADDRESS=$(cat /tmp/fcitx-test/dbus_addr)
export DBUS_SESSION_BUS_ADDRESS
# 找 700x120 的主窗口（排除 10x10 的 leader）
WID=""
for w in $(xdotool search --name "IMTEST"); do
    W=$(xwininfo -id $w 2>/dev/null | grep "Width" | awk '{print $2}')
    H=$(xwininfo -id $w 2>/dev/null | grep "Height" | awk '{print $2}')
    if [ "$W" = "700" ] && [ "$H" = "120" ]; then WID=$w; fi
done
echo "WID=$WID"
[ -z "$WID" ] && echo "ERROR: window not found" && exit 1
ROUNDS="${1:-15}"
INTERVAL="${2:-1.0}"
OUTFILE=/tmp/fcitx-test/results.txt
: > $OUTFILE

fcitx-remote -o >/dev/null 2>&1
sleep 0.3

# 记录起始字节偏移（imtest stdout 不能截断，否则产生 NULL 空洞）
IMTEST_OUT=/tmp/fcitx-test/logs/imtest.out
START_OFF=$(stat -c %s $IMTEST_OUT 2>/dev/null || echo 0)

for i in $(seq 1 $ROUNDS); do
    xdotool windowfocus $WID
    xdotool key ctrl+a
    xdotool key BackSpace
    sleep 0.15
    xdotool type --delay 130 "tiao"
    sleep 0.9
    xdotool key "2"
    sleep 1.2
    # 从 imtest stdout 起始偏移之后抓最后一行 CONTENT
    LAST=$(tail -c +$((START_OFF+1)) $IMTEST_OUT 2>/dev/null | grep -a CONTENT | tail -1)
    echo "round $i: $LAST" >> $OUTFILE
    sleep $INTERVAL
done

echo "=== RESULTS ==="
cat $OUTFILE
echo "=== 统计 ==="
OK=$(grep -c "CONTENT: \[跳\]" $OUTFILE)
TOTAL=$(wc -l < $OUTFILE)
echo "正确(跳): $OK / $TOTAL"
