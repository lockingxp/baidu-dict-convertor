#!/bin/bash
# fcitx 数字选词 bug 隔离测试台（Xvfb :99，不碰用户桌面）
# 用法: rig_start.sh [so路径]  默认 /tmp/fcitx-build/deploy/im-fcitx.so
set -e
SO_PATH="${1:-/tmp/fcitx-build/deploy/im-fcitx.so}"
RIG=/tmp/fcitx-test
export DISPLAY=:99

# 0. 清理旧实例（用 PID 文件，避免 pkill 误伤）
[ -f $RIG/xvfb.pid ] && kill $(cat $RIG/xvfb.pid) 2>/dev/null || true
[ -f $RIG/imtest.pid ] && kill $(cat $RIG/imtest.pid) 2>/dev/null || true
[ -f $RIG/fcitx.pid ] && kill $(cat $RIG/fcitx.pid) 2>/dev/null || true
[ -f $RIG/dbus.pid ] && kill $(cat $RIG/dbus.pid) 2>/dev/null || true
sleep 1

# 1. 隔离配置（首次从用户配置复制，改用 baidu 引擎，去用户级 libpinyin）
if [ ! -d $RIG/config/fcitx ]; then
    mkdir -p $RIG/config $RIG/cache
    cp -r ~/.config/fcitx $RIG/config/fcitx
    rm -f $RIG/config/fcitx/addon/fcitx-libpinyin.so
    # 不启用kimpanel面板（classic ui 兜底显示候选）
fi
mkdir -p $RIG/config $RIG/cache $RIG/logs

# 2. Xvfb
Xvfb :99 -screen 0 1280x800x24 >/dev/null 2>&1 &
XVFB_PID=$!
echo $XVFB_PID > $RIG/xvfb.pid
sleep 1.5

# 3. 独立 session dbus
DBUS_ADDR=$(dbus-daemon --session --fork --print-address 2>/dev/null)
echo "$DBUS_ADDR" > $RIG/dbus_addr
# 记录该实例 PID（用唯一 guid 匹配）
DBUS_GUID=$(echo "$DBUS_ADDR" | grep -oE "guid=[a-z0-9]+" | cut -d= -f2)
pgrep -f "$DBUS_GUID" | head -1 > $RIG/dbus.pid
export DBUS_SESSION_BUS_ADDRESS="$DBUS_ADDR"

# 4. fcitx（独立 XDG 配置）
export XDG_CONFIG_HOME=$RIG/config
export XDG_CACHE_HOME=$RIG/cache
/usr/bin/fcitx -d >/dev/null 2>&1 &
FCITX_PID=$!
echo $FCITX_PID > $RIG/fcitx.pid
sleep 2.5

# 5. 部署 immodule 缓存（指向测试 .so）
mkdir -p $RIG/deploy
cp "$SO_PATH" $RIG/deploy/im-fcitx.so
cat > $RIG/deploy/immodules.cache <<EOF
# GTK+ Input Method Modules file
#
"$RIG/deploy/im-fcitx.so"
"fcitx" "Fcitx (Flexible Input Method Framework)" "fcitx" "/usr/share/locale" "ja:ko:zh:*"
EOF

# 6. 测试应用
export GTK_IM_MODULE=fcitx
export GTK_IM_MODULE_FILE=$RIG/deploy/immodules.cache
rm -f /tmp/fcitx-immodule.log
/tmp/fcitx-build/imtest --chrome > $RIG/logs/imtest.out 2>&1 &
IMTEST_PID=$!
echo $IMTEST_PID > $RIG/imtest.pid
sleep 2

# 7. 状态确认
echo "== rig status =="
echo "XVFB_PID=$XVFB_PID DBUS=$DBUS_ADDR"
echo "FCITX_PID=$(pgrep -P 0 -x fcitx | head -1) (target $FCITX_PID)"
fcitx-remote > /dev/null 2>&1 && echo "fcitx-remote: OK (active)" || echo "fcitx-remote: FAIL"
if grep -q "deploy/im-fcitx" /proc/$IMTEST_PID/maps 2>/dev/null; then
    echo "imtest: our module LOADED"
else
    echo "imtest: WARNING - our module NOT loaded"
fi
