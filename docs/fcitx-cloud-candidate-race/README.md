```
 ____   _____     _     ____   __  __   _____
|  _ \ | ____|   / \   |  _ \ |  \/  || ____|
| |_) ||  _|    / _ \  | | | || |\/| ||  _|
|  _ < | |___  / ___ \ | |_| || |  | || |___
|_| \_\|_____|/_/   \_\|____/ |_|  |_||_____|
```

# fcitx 百度输入法云候选竞态导致数字选词错位 — 完整排查记录

> **合并说明 / Merge note**：原独立仓库 `lockingxp/fcitx-cloud-candidate-race` 已并入
> [`lockingxp/baidu-dict-convertor`](../../README.md)。本文件保留原始排查记录；
> 完整双语复盘（本机输入法折腾全过程、踩坑、教训、最终选择与各责任方吐槽）见
> [`POSTMORTEM.md`](POSTMORTEM.md) 及根 README 的 `fcitx-cloud-candidate-race` 节。
> / The former standalone repo is now merged into `baidu-dict-convertor`.
> See `POSTMORTEM.md` for the full bilingual retrospective and critique.

> 环境：麒麟系 Linux（x86_64）+ fcitx 4.2.9.8（4.2.9.8-3kylin5k1.6）+ 百度输入法引擎（闭源 addon）
> 受影响应用：WorkBuddy（Electron 22 / Chromium 108）及其他 GTK/Chromium 应用
> 日期：2026-12-22 ~ 12-23
> 结论：**关闭云候选**（`DoesShowCloudResult=false`）后选词 100% 正确

---

## 一、现象

在 WorkBuddy 对话框里连续输入 `woxianshiyige`（拼音 `wo'xian'shi'yi'ge`），
用数字键选词，期望上屏"**我先试一个**"，实际上屏"**我先十四格**"。

- 上屏内容**不在按键时刻的候选窗口显示位置上**（用户原话："输出不在候选中"）
- **经常遇到**，换词、换输入节奏依旧
- 空格选第 1 候选正常，数字键选第 2+ 候选时高发
- 切换到搜狗引擎偶有类似报告（后验证搜狗无此问题，见下文）

## 二、走过的弯路（诚实记录）

### 弯路 1：在错误的应用上测试

最初在 **Microsoft Edge** 里做 A/B 测试（补丁版 vs 原版 immodule，百度/搜狗
两引擎，配对捕获法 60+ 轮），结果 100% 正确，一度得出"候选动态调频导致误判"
的错误结论。

**错在哪**：用户的问题在 **WorkBuddy**（Electron 22），而测试全在 Edge——
场景错配。且测试用固定高频词 `tiao`，云候选返回内容与本地一致，竞态不表现。

### 弯路 2：immodule 层 defer 补丁

基于"commit 信号晚于 D-Bus reply"的假设，给 GTK3 immodule 打了 defer 补丁
（无修饰键数字键延迟 50ms 重注入，参考 xterm.js PR #6037）。机制验证通过
（数字键精确延迟、成功轮不触发），但**与本 bug 无关**——问题在引擎层云候选，
不在 immodule 层 commit 时序。补丁作为防御性修复保留（搜狗异步 commit 路径
真实存在，openKylin #118655 崩溃即该路径）。

**教训**：用户亲历的现象优先于自己的测试结论；测试场景必须与用户实际场景匹配。

## 三、抓现场

1. `fcitx --debug -d` 后台重启（无 root，不影响用户正常使用）
2. 用户正常打字，遇到问题时回报时间点和现象
3. **关键发现**：fcitx 框架层的 debug 日志不覆盖按键/commit 路径，但
   **百度闭源 addon 自己输出完整过程日志**（eim.cpp / wrapper.cpp / kimpanel.c）——
   引擎侧日志才是金矿

## 四、日志铁证（bug 时刻逐帧还原）

### 候选窗口演变（输入 `shi'yi'ge` 过程中）

```
打到 shi'yi'g 时:
  内部列表: idx 0=十一哥, 1=☁(云箭头), 2=试一个, 3=是一个, 4=十一个...
  窗口显示: 1.十一哥  2.☁十一宫  3.十一高  4.是一个  5.十一个
  云候选返回: 市一高、适应、试一个、十一宫（改写窗口 2/3 号位）

打完 e 后:
  内部列表: idx 0=十一哥, 1=☁, 2=试一个, 3=是一个, 4=十一个...
  窗口显示: 1.十一哥  2.☁  3.试一个  4.是一个  5.十一个

云候选又返回: 十亿个、十一格、使一个、失忆哥
  窗口显示: 1.十一哥  2.☁失忆哥  3.试一个  4.是一个  5.十一个
```

### 关键按键序列（完整日志见 `evidence-bug-moment.log`）

```
[按 '4']  act_candclick 3 → FcitxBaiduPinyinSelect 3     ← 选"我先"，映射一致 ✓
          IRV_DISPLAY_CANDWORDS（继续显示后续候选）
[云候选"十四格"异步返回]  wrapper.cpp:750 on_duty_info CANDFLAG_CLOUD : 十四格
          ← 恰落在 '4' 按下与释放之间！候选列表结构被改写
[按 '3']  act_candclick 2 → FcitxBaiduPinyinSelect 1     ← 显示索引 2，引擎却选 1！
          ACTTYPE_INSERT 我先十四格                       ← 上屏"十四格"（云候选）
```

用户按 '3' 想选显示在 3 号位的"试一个"，引擎内部却选中了刚插进来的
云候选"十四格"——**上屏内容自然"不在候选中"**。

## 五、根因确定

**百度引擎云候选异步竞态**：

1. 云候选（`CANDFLAG_CLOUD`）由云端异步返回，返回时机不可控
2. 返回后引擎**改写候选列表结构**（插入/重排），窗口显示序号与引擎内部
   索引的映射在刷新瞬间**失去同步**
3. 用户的数字键落在刷新窗口内 → 显示索引 N 被引擎翻译为内部索引 M（M≠N-1）
   → 选中错误候选
4. 高频词云返回快（与本地一致，无错位）；低频/历史词返回慢（落在按键
   窗口内就错位）——这解释了"经常遇到"但每次词不同的现象

## 六、解决办法

关闭云候选（用户级配置，无需 root）：

```bash
# 方式一：百度输入法设置 GUI（推荐）
# 设置界面里的"云候选/云联想"开关 = 同一个配置项
# （BDIMSettings 二进制 strings 确认读写 ~/.config/fcitx/baidupy/bdconf）

# 方式二：直接改配置文件
sed -i 's/DoesShowCloudResult=true/DoesShowCloudResult=false/' \
    ~/.config/fcitx/baidupy/bdconf
# 重启 fcitx 生效（GUI 方式即时生效，无需重启）
```

**代价**：失去云联想（本地候选已足够）。**收益**：候选列表稳定，
数字键永远命中显示的候选。

## 七、验证

| 引擎 | 云候选状态 | 测试 | 结果 |
|------|-----------|------|------|
| 百度 | 关闭（修复后） | `woxianshiyige` 数字选词 ×3 | `我先试一个` 全部正确 ✓ |
| 搜狗 | 本就关闭（`EnableCloudRequest=0`） | `woxianshiyige` 数字选词 | `我先试一个` 正确 ✓ |
| 百度 | 开启（修复前） | 同样输入 | `我先十四格` 错位 ✗ |

修复后用户确认："已经正常：我先试一个"。

## 八、方法论教训

1. **场景匹配**：用户问题在 WorkBuddy 就必须在 WorkBuddy 复现，
   Edge 测试 60+ 轮全对不能外推
2. **引擎侧日志是金矿**：fcitx --debug 只覆盖框架层（addon 加载/IM 切换），
   但闭源 addon 自己输出 `act_candclick` / `Select` / `ACTTYPE_INSERT` /
   `CANDFLAG_CLOUD` 全过程——比任何模拟测试都快
3. **OCR 统计法的盲区**：这类竞态用"期望词 vs 实际词"统计测不出来，
   必须同拍捕获候选窗口 + 提交内容，最好直接看引擎日志
4. **无 root 现场抓取**：`fcitx --debug -d` 后台跑 + 用户正常使用 +
   回报时间点，零侵入

## 九、文件说明

- `evidence-bug-moment.log` — bug 时刻完整日志（按键→云返回→错选→提交）
- `evidence-candidate-evolution.log` — 候选列表被云候选逐步改写的过程
- `fcitximcontext.diff` / `fcitximcontext.c.patched` — immodule 层 defer 补丁
  （防御性保留，与本 bug 无关，针对搜狗异步 commit 路径）
- `im-fcitx-fixed.so` — defer 补丁构建产物（GTK3 immodule）
- `im-fcitx-debug-log.so` — 带时序日志版 immodule
- `imtest.c` — GTK3 测试程序（文本内容直读，替代 OCR）
- `rig_start.sh` / `rig_test.sh` — Xvfb 隔离测试台脚本

## 十、附：defer 补丁说明（防御性修复）

`src/frontend/gtk3/fcitximcontext.c` 两处透传点
（`_fcitx_im_context_process_key_cb` / `_fcitx_im_context_forward_key_cb`）
对"无修饰键的数字键"（XK_0..XK_9，无 Ctrl/Alt/Super/Shift）延迟 50ms
再 `gdk_event_put`：

- 50ms 参考 xterm.js PR #6037；Orca PR #7634 用 250ms suppress
- 其余按键零影响；ret>0（已消费）不触发
- 延迟窗口内 commit 信号（约 1-14ms 到达）先落地，消除异步 commit 错位
- 本 bug（云候选竞态）不经过此路径，补丁为其余异步 commit 场景兜底
