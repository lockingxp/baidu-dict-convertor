# fcitx-cloud-candidate-race — 完整复盘与吐槽 / Full Postmortem & Critique

> 环境 / Environment：麒麟系 Linux x86_64（Kylin V10 SP1）+ fcitx 4.2.9.8（4.2.9.8-3kylin5k1.6）
> + 百度输入法闭源 addon / Baidu IME closed-source addon（`fcitx-baidupinyin` / `libbaiduiptcore.so`）
> 受影响应用 / Affected apps：WorkBuddy（Electron 22 / Chromium 108）及其他 GTK/Chromium 应用
> 日期 / Dates：2026-12-21 ~ 2026-12-24
> 原始证据 / Raw evidence：本目录 `evidence-bug-moment.log`、`evidence-candidate-evolution.log`、
> `fcitximcontext.diff`、`imtest.c`、`rig_start.sh`、`rig_test.sh`

---

## 0. 目录 / Contents

1. [核心结论 / Bottom Line](#1-核心结论--bottom-line)
2. [时间线 / Timeline](#2-时间线--timeline)
3. [问题清单 / Problem Inventory](#3-问题清单--problem-inventory)
4. [逐帧证据与根因 / Frame-by-Frame Evidence & Root Cause](#4-逐帧证据与根因--frame-by-frame-evidence--root-cause)
5. [尝试过的方法与弯路 / Attempts & Detours](#5-尝试过的方法与弯路--attempts--detours)
6. [踩过的坑 / Pitfalls](#6-踩过的坑--pitfalls)
7. [解决办法与最终选择 / Solutions & Final Choice](#7-解决办法与最终选择--solutions--final-choice)
8. [教训 / Lessons](#8-教训--lessons)
9. [吐槽各责任方 / Critique of Responsible Parties](#9-吐槽各责任方--critique-of-responsible-parties)

---

## 1. 核心结论 / Bottom Line

**中文**：这一轮输入法折腾并非单一 bug，而是「闭源商业引擎缺陷 + 发行版打包缺陷 + 上游框架可观测性不足
+ 私有词库格式壁垒」叠加的结果。核心故障是百度云候选异步竞态；围绕它尝试过 immodule defer 补丁、
盲 hook 云候选、迁移 fcitx5、用户态 Google 拼音等多条路线，最终落到 **系统级 fcitx4 + Google 拼音**，
并把两份百度词库（75,947 + 25,052 行）合并编译进 Google 词典，用 `dpkg-divert` 防止 apt 覆盖。

**English**: This was not a single bug but a stack of failures: closed-source commercial engine defects,
distribution packaging defects, insufficient observability in the upstream framework, and proprietary
dictionary-format lock-in. The core fault was the Baidu cloud-candidate async race. Attempts included
an immodule defer patch, blind hooking of cloud candidates, migrating to fcitx5, and a user-space Google
Pinyin setup. The final landing point is **system-level fcitx4 + Google Pinyin**, with both Baidu
dictionaries (75,947 + 25,052 lines) merged into the Google dictionary and guarded by `dpkg-divert`.

---

## 2. 时间线 / Timeline

| 日期 / Date | 事件（中文） | Event (English) |
|---|---|---|
| 12-21 | 逆向 `libbaiduiptcore.so`，成功把 Windows 用户词库 75,947 行 + bdict 25,029 条导入 Linux 百度输入法，最终 95,307 条 | Reverse-engineered `libbaiduiptcore.so`; imported 75,947 Windows user rows + 25,029 bdict entries into Linux Baidu IME (95,307 final) |
| 12-22 | 在 WorkBuddy 输入发现数字选词错位；Edge A/B 测试 60+ 轮全对，误判为「候选动态调频」 | Wrong number-key selection in WorkBuddy; 60+ Edge A/B rounds all passed, leading to a misdiagnosis of "dynamic frequency adjustment" |
| 12-22 | 打 GTK3 immodule 数字键 50ms defer 补丁，机制验证通过但与 bug 无关 | Built GTK3 immodule 50ms digit defer patch; mechanism verified but unrelated to the bug |
| 12-23 | `fcitx --debug -d` + 用户实战抓现场，锁定百度闭源 addon 引擎日志中的 `CANDFLAG_CLOUD` 竞态铁证 | `fcitx --debug -d` + live capture pinned the `CANDFLAG_CLOUD` race in the closed-source addon logs |
| 12-23 | 设 `DoesShowCloudResult=false`，百度选词 100% 正确；发布 `fcitx-cloud-candidate-race` 仓库 | `DoesShowCloudResult=false` gave 100% correct selection; published `fcitx-cloud-candidate-race` repo |
| 12-23 | 尝试盲 hook 百度云候选（4 版 `fix.so`），出现未命中、NULL 崩溃、trampoline GOT 写错、`☁` 上屏、缺字、错位，停止 | 4 blind hook attempts failed (no hit, NULL crash, bad GOT trampoline, `☁` committed, missing chars, misalignment); abandoned |
| 12-23 | 评估并迁移 fcitx5 + 开源云拼音，转换 95,244 条；用户反馈「非常不好用」，放弃 | Evaluated/migrated to fcitx5 + open cloud pinyin, converted 95,244 entries; user judged it "very unpleasant", abandoned |
| 12-23 | 升级后出现频繁黑屏，F7 后回锁屏；按要求只清 `Xvfb :99`，未整机重启 | Post-upgrade black screens, F7 returning to lock screen; killed only `Xvfb :99` as requested, no full reboot |
| 12-23 | 进入真实桌面验证；用户要求「只留下搜狗和谷歌」→ purge 百度及残留 | Real-desktop verification; user asked "keep only Sogou and Google" → purged Baidu and leftovers |
| 12-24 | 提供 root，系统级安装 fcitx4 + Google 拼音；`DictBuilder` 合并两份百度词库（137,061 lemma），`dpkg-divert` 保护；真实桌面验证通过 | Root provided; system-level fcitx4 + Google Pinyin; `DictBuilder` merged both Baidu dicts (137,061 lemmas), `dpkg-divert` guard; real-desktop verification passed |
| 12-24 | 合并 `fcitx-cloud-candidate-race` 与 `baidu-dict-import` → `baidu-dict-convertor`，扩展四格式任意互转，记录本复盘 | Merged both repos into `baidu-dict-convertor`, added four-format arbitrary conversion, wrote this postmortem |

---

## 3. 问题清单 / Problem Inventory

**中文**

1. **数字选词错位**：在 WorkBuddy 输入 `woxianshiyige`，期望「我先试一个」，实际上屏「我先十四格」；上屏内容不在按键时刻的候选窗口显示位置上，用数字键选第 2+ 候选时高发。
2. **吞字与 `☁` 上屏**：输入过程中拼音对应的字未上屏、云箭头 `☁` 被当作候选上屏；百度引擎偶发崩溃。
3. **词库迁移壁垒**：Linux 百度输入法设置界面只能清空词库、不能导入，无账号同步，用户词库是私有二进制格式。
4. **黑屏 / 锁屏**：升级后频繁纯黑屏，按 F7 组合键屏幕亮起但回到锁屏登录界面；09:57 Xorg 因 Qt `BadWindow` 在 `FreeCursor ← ChangeWindowAttributes` 处 signal 6 abort。
5. **替代引擎水土不服**：fcitx5 + libime 云拼音候选乱码、体验差；用户态 Google 拼音因 `FCITXDIR` 触发麒麟打包 bug，去 `libdir/sunpinyin/data` 找字典导致候选乱码。
6. **词库容量与格式限制**：Google 用户词典初始仅 40 字节空头；Google 词典最长 4 字，百度 5 字以上长句无法整条收录。

**English**

1. **Wrong number-key selection**: typing `woxianshiyige` in WorkBuddy with the intent "我先试一个" committed "我先十四格"; the committed text was not at the displayed candidate position, predominantly when selecting the 2nd+ candidate with number keys.
2. **Swallowed characters & `☁` committed**: pinyin characters failed to commit, the cloud arrow `☁` got committed as text, and the Baidu engine occasionally crashed.
3. **Dictionary migration barrier**: the Linux Baidu settings UI can only *clear* the user dictionary, never import it; no account sync; private binary format.
4. **Black screen / lock screen**: frequent pure black screens after upgrades; F7 restored the display but returned to the lock-screen login; at 09:57 Xorg aborted with signal 6 on a Qt `BadWindow` in `FreeCursor ← ChangeWindowAttributes`.
5. **Alternative engines misfit**: fcitx5 + libime cloud pinyin produced garbled candidates and poor UX; user-space Google Pinyin hit a Kylin `FCITXDIR` packaging bug that looked up dictionaries in `libdir/sunpinyin/data`, also garbling candidates.
6. **Dictionary capacity & format limits**: Google's user dictionary started as an empty 40-byte header; the Google dictionary caps entries at 4 characters, so Baidu sentences of 5+ characters cannot be imported whole.

---

## 4. 逐帧证据与根因 / Frame-by-Frame Evidence & Root Cause

**中文**

`fcitx --debug` 只覆盖框架层（addon 加载 / IM 切换），但 **百度闭源 addon 自己输出完整引擎日志**
（`eim.cpp:172 DoInput`、`573 act_candclick`、`587/597 Select`、`502 UpdateCand append`、
`wrapper.cpp:750 CANDFLAG_CLOUD`、`kimpanel.c:589`），这才是定位根因的金矿。

候选窗口演变（输入 `shi'yi'ge` 过程，详见 `evidence-candidate-evolution.log`）：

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

关键按键序列（完整日志见 `evidence-bug-moment.log`）：

```
[按 '4']  act_candclick 3 → FcitxBaiduPinyinSelect 3     ← 选"我先"，映射一致 ✓
          IRV_DISPLAY_CANDWORDS（继续显示后续候选）
[云候选"十四格"异步返回]  wrapper.cpp:750 on_duty_info CANDFLAG_CLOUD : 十四格
          ← 恰落在 '4' 按下与释放之间！候选列表结构被改写
[按 '3']  act_candclick 2 → FcitxBaiduPinyinSelect 1     ← 显示索引 2，引擎却选 1！
          ACTTYPE_INSERT 我先十四格                       ← 上屏"十四格"（云候选）
```

**根因**：百度引擎云候选异步竞态。① 云候选 `CANDFLAG_CLOUD` 由云端异步返回，时机不可控；
② 返回后引擎改写候选列表结构（插入/重排），窗口显示序号与引擎内部索引的映射在刷新瞬间失同步；
③ 数字键落在刷新窗口内 → 显示索引 N 被引擎翻译成内部索引 M（M≠N-1）→ 选中错误候选；
④ 高频词云返回快（与本地一致，无错位），低频/历史词返回慢（落在按键窗口内就错位）——
解释了「经常遇到」但每次词不同的现象。

**English**

`fcitx --debug` only covers the framework layer (addon loading / IM switching), but **the closed-source
Baidu addon prints its own full engine trace** (`eim.cpp:172 DoInput`, `573 act_candclick`, `587/597 Select`,
`502 UpdateCand append`, `wrapper.cpp:750 CANDFLAG_CLOUD`, `kimpanel.c:589`) — the real goldmine.

Candidate window evolution (see `evidence-candidate-evolution.log`) and the decisive key sequence
(see `evidence-bug-moment.log`) show that between pressing '4' and '3', an async cloud candidate
"十四格" arrived and rewrote the candidate list; pressing '3' (display index 2) was translated by
the engine into `FcitxBaiduPinyinSelect 1`, committing "我先十四格".

**Root cause**: async cloud-candidate race in Baidu's engine. (1) `CANDFLAG_CLOUD` arrives asynchronously
at an uncontrollable moment; (2) the engine rewrites/inserts/reorders the candidate list, desynchronizing
display indices from internal indices during the refresh window; (3) a number key landing in that window
maps display index N to an unrelated internal index M; (4) high-frequency terms return fast (matching local
candidates, no misalignment) while low-frequency/historical terms return slowly (landing inside the key
window) — explaining why the bug was frequent yet produced different words each time.

---

## 5. 尝试过的方法与弯路 / Attempts & Detours

**中文**

1. **Edge A/B 测试 60+ 轮（弯路）**：最初在 Microsoft Edge 做补丁版 vs 原版 immodule、百度/搜狗两引擎配对捕获测试，结果 100% 正确，一度误判「候选动态调频导致误判」。错在场景错配——用户问题在 WorkBuddy（Electron 22），且测试用固定高频词 `tiao`，云候选与本地一致，竞态不表现。
2. **GTK3 immodule defer 补丁**：基于「commit 信号晚于 D-Bus reply」假设，对无修饰键数字键延迟 50ms 重注入（参考 xterm.js PR #6037、Orca PR #7634）。机制验证通过，但**与本 bug 无关**（问题在引擎层云候选，不在 immodule commit 时序）；作为防御性修复保留，针对搜狗异步 commit 路径。产物见 `fcitximcontext.diff`、`fcitximcontext.c.patched`、`im-fcitx-fixed.so`。
3. **盲 hook 百度云候选（弯路）**：试图用 `LD_PRELOAD` + inline hook 修复闭源引擎的云候选返回逻辑，4 版 `fix.so` 依次出现未命中、0x225a7 NULL 崩溃、trampoline GOT 写错、`☁` 上屏、缺字、错位。结论：显示层与 engine 候选层不一致，停止盲 hook，关闭云候选。
4. **关闭云候选（有效）**：`~/.config/fcitx/baidupy/bdconf` 设 `DoesShowCloudResult=false`，百度选词 100% 正确，代价是丧失云联想。
5. **逆向引擎批量导入**：`ctypes` 调用 `libbaiduiptcore.so` 的 `InputLib::create` → `userword_import` → `ipt_core_save`，把 75,947 行用户词库 + 25,029 条 bdict 成功导入，最终 95,307 条。
6. **fcitx5 + 开源云拼音（放弃）**：转换 95,244 条至 libime 格式，但 `pkill -f` 误杀自身 shell、dbus 自动激活反复拉起 fcitx4、profile 被旧实例退出覆盖；用户直接反馈「非常不好用」，放弃。
7. **用户态 Google 拼音（过渡）**：`FCITXDIR` 触发麒麟打包 bug，改用 `LD_PRELOAD` 重定向 `/tmp/redirect_gp.so`（`fcitx-googlepinyin.so` 与 `dict_pinyin.dat`）。获得 root 后系统级安装，彻底消除该层复杂度。
8. **系统级 fcitx4 + Google 拼音（最终）**：purge 百度及其他输入法，仅留搜狗与谷歌，默认谷歌；用 `DictBuilder` 合并两份百度明文编译进 Google 词典，`dpkg-divert` 保护。

**English**

1. **Edge A/B testing, 60+ rounds (detour)**: initially tested in Microsoft Edge (patched vs stock immodule, Baidu vs Sogou), 100% correct, leading to a false "dynamic frequency adjustment" conclusion. The flaw was scene mismatch — the user's problem was in WorkBuddy (Electron 22), and fixed high-frequency `tiao` produced cloud candidates identical to local ones, hiding the race.
2. **GTK3 immodule defer patch**: delayed unmodified digit-key re-injection by 50ms (xterm.js PR #6037, Orca PR #7634) under a "commit after D-Bus reply" hypothesis. Mechanism verified but **unrelated to this bug** (engine-layer cloud race, not immodule commit timing); retained as a defensive fix for Sogou's async commit path.
3. **Blind hooking of Baidu cloud candidates (detour)**: 4 `LD_PRELOAD` + inline-hook `fix.so` builds hit no symbol, NULL-crashed at 0x225a7, wrote a bad GOT trampoline, and caused `☁` commit, missing chars, misalignment. Conclusion: display layer and engine candidate layer disagree; stop blind hooking and disable cloud candidates.
4. **Disable cloud candidates (effective)**: `DoesShowCloudResult=false` in `~/.config/fcitx/baidupy/bdconf` → 100% correct selection, at the cost of cloud suggestions.
5. **Reverse-engineered batch import**: `ctypes` calls into `libbaiduiptcore.so` imported 75,947 user rows + 25,029 bdict entries (95,307 final).
6. **fcitx5 + open cloud pinyin (abandoned)**: converted 95,244 entries to libime, but hit `pkill -f` self-kill, dbus auto-activation resurrecting fcitx4, and profile overwrite by stale instances; the user judged it "very unpleasant" and it was dropped.
7. **User-space Google Pinyin (transitional)**: `FCITXDIR` triggered a Kylin lookup bug; worked around via `LD_PRELOAD` redirection (`/tmp/redirect_gp.so`). Root access enabled a clean system install, removing this whole layer.
8. **System-level fcitx4 + Google Pinyin (final)**: purged Baidu and other IMEs, kept only Sogou + Google (default Google), merged both Baidu plaintexts into the Google dictionary via `DictBuilder`, guarded by `dpkg-divert`.

---

## 6. 踩过的坑 / Pitfalls

**中文**

- `fcitx --debug` 不覆盖按键/commit 路径；真正的信息源是闭源 addon 自己的引擎日志。
- `pkill -f` 宽泛匹配会误杀自身 shell；隔离测试台应用 PID 文件（`rig_start.sh`）。
- `pkill sogouImeService` 会连带 fcitx 退出，输入法全失效；恢复先 `fcitx -d`；启动搜狗服务需带 `DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus DISPLAY=:0`。
- dbus 自动激活反复拉起 fcitx4，导致 fcitx5 切换不成、profile 被旧实例退出覆盖。
- `FCITXDIR` 触发麒麟打包 bug，去 `libdir/sunpinyin/data` 找字典导致候选乱码。
- `InputLib::create` 第 4 参数（用户数据目录）不能为 NULL（否则 `strlen` 崩溃）；第 3、4 参数不能传反（否则引擎把用户词库当系统词库「迁移」走）；`PlatformEnv`/`NetMan` 用 16 槽全 no-op 假 vtable 桩即可；导入行 `词(拼音|拼音) 频度` UTF-16LE，**频度为 0 的行被引擎静默跳过**。
- 黑屏根因：整机未重启 + UKUI 空闲 300 秒锁屏 + VT switch；09:57 Xorg 因 Qt `BadWindow` 在 `FreeCursor ← ChangeWindowAttributes` signal 6 abort；按要求只杀 `Xvfb :99`，未改锁屏设置、未整机重启。
- Google 用户词典初始仅 40 字节空头，需 `DictBuilder` 合并编译；Google 词典最长 4 字，5 字以上长句无法整条收录。
- 修改系统自带 `/usr/lib/x86_64-linux-gnu/googlepinyin/data/dict_pinyin.dat` 必须用 `dpkg-divert` 转移原文件，防止 apt 覆盖；回退 `sudo dpkg-divert --remove --rename`。

**English**

- `fcitx --debug` does not instrument key/commit paths; the closed-source addon's own logs are the real source.
- Broad `pkill -f` can kill your own shell; the isolated rig uses PID files (`rig_start.sh`).
- `pkill sogouImeService` takes fcitx down with it; recover with `fcitx -d`; launch Sogou service with `DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus DISPLAY=:0`.
- dbus auto-activation repeatedly resurrects fcitx4 and stale instances overwrite `profile`.
- `FCITXDIR` triggers a Kylin packaging bug that looks up dictionaries in `libdir/sunpinyin/data`, garbling candidates.
- `InputLib::create`: 4th arg (user data dir) must not be NULL (`strlen` crash); 3rd/4th args must not be swapped (engine "relocates" the user dict); a 16-slot all-noop fake vtable works for `PlatformEnv`/`NetMan`; import rows `word(pin|pin) freq` in UTF-16LE, **freq 0 rows silently skipped**.
- Black screen: no full reboot + UKUI 300s idle lock + VT switch; at 09:57 Xorg aborted with signal 6 on Qt `BadWindow` in `FreeCursor ← ChangeWindowAttributes`; killed only `Xvfb :99` as requested, no lock-screen changes, no full reboot.
- Google's user dictionary started as an empty 40-byte header and needed `DictBuilder` merge/compile; 4-character cap prevents importing 5+ character sentences whole.
- Modifying the system `/usr/lib/x86_64-linux-gnu/googlepinyin/data/dict_pinyin.dat` requires `dpkg-divert` to prevent apt overwrite; roll back via `sudo dpkg-divert --remove --rename`.

---

## 7. 解决办法与最终选择 / Solutions & Final Choice

**中文**

- **百度稳定态**：`DoesShowCloudResult=false` 后选词 100% 正确（代价：无云联想）。
- **最终架构**：系统原生 fcitx4 单实例，无 `LD_PRELOAD` / `FCITXDIR`；仅搜狗与谷歌（`~/.config/fcitx/profile` 仅 `sogouimebs:True`、`googlepinyin:True`），默认 `IMName=googlepinyin`，XIM `@server=fcitx`。
- **词库**：两份百度明文（75,947 + 25,052 行）经 `DictBuilder` 合并编译进 Google 词典，得 2,605,414 字节、137,061 lemma；原系统词典由 `dpkg-divert` 转移为 `dict_pinyin.dat.distrib`；备份与脚本在 `~/.local/share/googlepinyin-dict-backup/`。
- **基础库**：未升级，glibc 保持原版；Xorg 自 09:57 起稳定。
- **真实桌面验证**：`aihuazhen+1→矮化砧`、`naihanzuowu+1→耐旱作物`、`woxianlaiyige+1→我先来一个`。

**English**

- **Baidu stable state**: `DoesShowCloudResult=false` → 100% correct selection (cost: no cloud suggestions).
- **Final architecture**: native system fcitx4 single instance, no `LD_PRELOAD` / `FCITXDIR`; only Sogou and Google (`~/.config/fcitx/profile`: `sogouimebs:True`, `googlepinyin:True`), default `IMName=googlepinyin`, XIM `@server=fcitx`.
- **Dictionary**: both Baidu plaintexts (75,947 + 25,052 lines) merged/compiled into the Google dictionary via `DictBuilder` → 2,605,414 bytes, 137,061 lemmas; original system dict diverted to `dict_pinyin.dat.distrib`; backups and scripts in `~/.local/share/googlepinyin-dict-backup/`.
- **Base libraries**: not upgraded, glibc untouched; Xorg stable since 09:57.
- **Real-desktop verification**: `aihuazhen+1→矮化砧`, `naihanzuowu+1→耐旱作物`, `woxianlaiyige+1→我先来一个`.

---

## 8. 教训 / Lessons

**中文**

1. **用户亲历现象优先于自己的测试结论**：Edge 60+ 轮全对不能推翻 WorkBuddy 里真实发生的错位。
2. **测试场景必须与用户实际场景匹配**：同一拼音、同一引擎，换应用/换词频，竞态表现完全不同。
3. **引擎侧日志是金矿**：`fcitx --debug` 只覆盖框架层；闭源 addon 的 `act_candclick` / `Select` / `ACTTYPE_INSERT` / `CANDFLAG_CLOUD` 比任何模拟测试都快。
4. **竞态无法用「期望词 vs 实际词」统计测出**：必须同拍捕获候选窗口 + 提交内容，最好直接看引擎日志。
5. **无 root 现场抓取**：`fcitx --debug -d` 后台跑 + 用户正常使用 + 回报时间点，零侵入。
6. **不要盲 hook 闭源二进制**：显示层与引擎层数据结构不一致时，patch 只会制造新的崩溃与缺字。
7. **避免宽泛 `pkill` 与整机重启**：用 PID 文件精确管理；先查清黑屏/锁屏的真正成因再动手。
8. **修改系统文件用 `dpkg-divert`**：保证 apt 升级不覆盖自定义词库，且可一键回退。

**English**

1. **User-observed symptoms outrank synthetic conclusions**: 60+ passing Edge rounds cannot disprove a real misalignment in WorkBuddy.
2. **Match the real scene**: same pinyin and engine, different app/word frequency → completely different race behavior.
3. **Engine-side logs are gold**: `fcitx --debug` covers only the framework; the closed-source addon's `act_candclick` / `Select` / `ACTTYPE_INSERT` / `CANDFLAG_CLOUD` beat any simulation.
4. **Races are invisible to expected-vs-actual statistics**: capture the candidate window and commit simultaneously, or read engine logs directly.
5. **Root-free live capture**: `fcitx --debug -d` in the background + normal user typing + timestamped reports = zero intrusion.
6. **Do not blindly hook closed-source binaries**: when display and engine layers disagree on data structures, patches only breed new crashes and missing characters.
7. **Avoid broad `pkill` and full reboots**: manage processes with PID files; diagnose black/lock screens before acting.
8. **Use `dpkg-divert` for system files**: protects custom dictionaries from apt upgrades and enables one-command rollback.

---

## 9. 吐槽各责任方 / Critique of Responsible Parties

### 9.1 百度 / Baidu

**中文**：云候选异步返回会改写候选列表结构，却不同步维护显示序号与引擎内部索引的映射——一个可稳定复现的数据竞争，放在闭源 addon 里多年不修。用户付出大量时间逆向日志、写补丁、最后得到的「官方解法」竟然是**关掉云候选**。更荒唐的是，Linux 版设置界面只能清空词库、不能导入，也没有账号同步；用户多年积累的个人词库被锁在私有二进制格式里，必须逆向 `libbaiduiptcore.so` 调用内部 C++ 符号才能把自己的数据搬出来。Windows 导出的 `.bin` 和 Linux 版之间，连一条官方互通通道都没有。修一个竞态只要维护好索引映射，却把工程成本全部转嫁给用户。

**English**: Async cloud-candidate responses rewrite the candidate list without keeping display indices and internal engine indices in sync — a reliably reproducible data race sitting inside a closed-source addon, unfixed for years. After hours of log reverse-engineering and patching, the "solution" users arrive at is to **turn cloud candidates off**. More absurdly, the Linux settings UI can only *clear* the user dictionary, never import it, with no account sync; years of personal vocabulary are locked in a private binary format, requiring reverse-engineering of `libbaiduiptcore.so` and calls to internal C++ symbols just to migrate one's own data. There is not even an official path from the Windows `.bin` export into the Linux build. Maintaining index consistency is a modest fix; instead the entire engineering cost is dumped on users.

### 9.2 麒麟 / UKUI 打包方 / Kylin / UKUI Packagers

**中文**：定制 `FCITXDIR` 触发字典路径 bug，跑到 `libdir/sunpinyin/data` 找词典，直接导致候选乱码；定制的 fcitx 4.2.9.8 与上游行为不一致，排查时处处是暗坑。空闲 300 秒锁屏叠加 VT switch，使输入框架异常在用户眼里变成「纯黑屏、按 F7 回到锁屏登录界面」，完全没有可诊断的错误提示；Xorg 因一个 Qt `BadWindow` 就在 `FreeCursor ← ChangeWindowAttributes` 处 signal 6 abort，而不是优雅恢复。基础体验被这些打包与集成缺陷反复打断，却很难从系统层面拿到一句有用的错误信息。

**English**: The customized `FCITXDIR` triggers a dictionary lookup bug into `libdir/sunpinyin/data`, directly garbling candidates; the patched fcitx 4.2.9.8 diverges from upstream, littering the investigation with hidden traps. A 300-second idle lock plus VT switch turns an input-framework fault into a "pure black screen → F7 → lock-screen login" dead end with zero diagnostics; Xorg aborts with signal 6 on a single Qt `BadWindow` (`FreeCursor ← ChangeWindowAttributes`) instead of recovering gracefully. Basic usability is repeatedly disrupted by packaging/integration defects, with not a single useful error message from the system.

### 9.3 fcitx 上游 / GTK3 immodule / fcitx Upstream / GTK3 immodule

**中文**：`fcitx --debug` 不覆盖按键与 commit 路径，排查者只能依赖闭源 addon 自己打印的引擎日志——框架层可观测性明显不足。immodule 对异步 commit 缺少时序保护，迫使用户自己打 50ms defer 补丁兜底（搜狗异步 commit 路径确实存在此类崩溃）。fcitx5 迁移既没有平滑的词库通路，体验又被用户直接判定「非常不好用」，也没有清晰的回退引导。框架做得再灵活，若调试信息与迁移路径缺位，最终代价仍由用户承担。

**English**: `fcitx --debug` does not instrument key/commit paths, leaving investigators dependent on whatever the closed-source addon chooses to print — a clear observability gap in the framework. immodule lacks timing guards for async commits, forcing users to write their own 50ms defer patch (Sogou's async commit path genuinely exhibits such crashes). The fcitx5 migration offers neither a smooth dictionary path nor acceptable UX (bluntly judged "very unpleasant" by the user), nor clear rollback guidance. However flexible the framework, missing diagnostics and migration paths push the cost back onto users.

### 9.4 搜狗 Linux 版 / Sogou Linux

**中文**：新版细胞词库格式改为只认纯汉字、不带拼音，社区转换器导入后提示「成功」却词条数为 0；服务进程与 fcitx 生命周期耦合，`pkill sogouImeService` 会连带 fcitx 退出，输入法整体失效。格式变更既不兼容旧数据，也不给出清晰校验反馈。

**English**: The newer cell-dictionary format accepts bare Hanzi only, without pinyin, so community converters report "success" while importing 0 entries; its service lifecycle is coupled to fcitx, so `pkill sogouImeService` takes down the entire IME stack. Format changes break old data without clear validation feedback.

### 9.5 行业共性 / Industry-Wide

**中文**：输入法是中国用户每天高频使用的基础设施，却长期停留在「闭源 + 私有格式 + 无导入导出 + 无同步 + 无有效缺陷反馈闭环」的状态。用户词库是多年积累的个人资产，却被厂商格式绑架；一个可复现的候选竞态，最终不是修 bug，而是「关掉功能」乃至「换引擎、重装词库」。当最理性的选择是放弃厂商引擎、靠社区逆向工具搬运自己的数据时，这本身就是对整个行业交付质量的一致评价。愿这份记录能少让后来者重走一遍同样的弯路。

**English**: The IME is daily-use infrastructure for Chinese users, yet remains closed-source, proprietary-format, import/export-hostile, sync-less, and devoid of an effective bug-feedback loop. A user dictionary is years of personal data held hostage by vendor formats. A reproducible candidate race was resolved not by fixing the bug, but by disabling the feature — or abandoning the engine and rebuilding the dictionary. When the most rational choice is to abandon the vendor engine and rely on community reverse-engineering tools just to carry one's own data across, that is itself a consistent verdict on the industry's delivery quality. May this record spare others from repeating the same detours.
