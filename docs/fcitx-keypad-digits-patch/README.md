# fcitx4 小键盘数字不参与选词补丁 / fcitx4 Keypad Digits Bypass Patch

> 归档本次在真实桌面上对 fcitx4 核心库施加的最小二进制补丁：让中文输入态下
> **小键盘数字直接上屏、仅主键盘数字参与候选选词**。
> Archive of the minimal binary patch applied to the fcitx4 core library on the live desktop:
> **numpad digits commit directly while only main-row digits select candidates** in Chinese mode.
>
> 相关复盘见 [`../fcitx-cloud-candidate-race/POSTMORTEM.md`](../fcitx-cloud-candidate-race/POSTMORTEM.md)。
> See also [`../fcitx-cloud-candidate-race/POSTMORTEM.md`](../fcitx-cloud-candidate-race/POSTMORTEM.md).

---

## 1. 原因 / Motivation

**中文**：用户从 Win10 百度输入法迁移到 Linux 系统级 fcitx4 + Google 拼音后，遇到一个体验差异：
在 Win10 百度里输入 `win10` 只需打 `win` 再按小键盘 `10` 回车即整串上屏；而在 Google 拼音下，
`win` 不是合法拼音音节（`w` 后只能接 `a/e/o/u`），引擎把 `w` 当作简拼给出候选，
随后按的数字 `1` 被 fcitx 当作「选第 1 个候选汉字」，上屏「我」，剩下 `in0`，得到 `我in0`。
更本质的痛点是**验证码类无意义字母数字混合**：此前提出的 `fcitx-autoeng` 触发词表只能覆盖
预先枚举的英文前缀，无法应对每次都不同的验证码；而按左 `Shift` 临时切英文虽通用，却每次多一次按键
且需要改变输入习惯。因此用户要求从根上区分两个键盘区：**主键盘数字选词，小键盘数字直接出数字**。

**English**: After migrating from Win10 Baidu IME to system-level fcitx4 + Google Pinyin on Linux,
a behavioral gap surfaced: in Win10 Baidu, typing `win10` meant typing `win`, pressing numpad `10`,
then Enter, and the whole string committed. Under Google Pinyin, `win` is not a valid pinyin syllable
(`w` can only be followed by `a/e/o/u`), so the engine treats `w` as an abbreviation and shows
candidates; the subsequent digit `1` is interpreted by fcitx as "choose candidate #1", committing
「我」 and leaving `in0` → `我in0`. The deeper pain point is **meaningless alphanumeric captchas**:
the earlier `fcitx-autoeng` trigger-word list only covers pre-enumerated English prefixes and cannot
handle ever-changing captchas; tapping left `Shift` for temporary English mode is general but adds a
keystroke and changes muscle memory. Hence the request to distinguish the two key zones at the root:
**main-row digits select candidates, numpad digits emit digits directly**.

---

## 2. 过程 / Process

### 2.1 源码与二进制定位 / Source & Binary Localization

**中文**：先确定 fcitx4 的选词判定链，全部来自上游源码核对与本机反汇编，未做盲改：

```
ime.c:894  FcitxInstanceProcessKey
  → FcitxCandidateWordCheckChooseKey
  → FcitxHotkeyCheckChooseKeyAndModifier   (ime.c:1865, libfcitx-core.so.0.3)
      if (state != (unsigned)candState) return -1;
      char *p = strchr(strChoose, FcitxHotkeyPadToMain(sym));   // ime.c:1871
      return p ? p - strChoose : -1;
  → FcitxHotkeyPadToMain                   (hotkey.c:876, libfcitx-config.so.4.1)
      PAD_TO_MAIN(FcitxKey_KP_0, FcitxKey_0);   ...   PAD_TO_MAIN(FcitxKey_KP_9, FcitxKey_9);
```

`FcitxHotkeyPadToMain` 是一个 62 项跳转表（vaddr `0x126e0`，索引 = `sym - 0xff80`），
把 `KP_0..KP_9`（`0xffb0..0xffb9`，索引 `0x30..0x39`）硬编码折算为主键盘 `0..9`，
**无任何配置开关**，谷歌、搜狗等所有 fcitx4 引擎一致。

同时确认了 XIM 前端的按键流（`src/frontend/xim/ximhandler.c`）：

- `:216` `XLookupString(kev, ..., &originsym, NULL)` 得到 `originsym = KP_1 (0xffb1)`、字符串 `"1"`；
- `:219` `state = kev->state - NumLock - CapsLock - ScrollLock; state &= UsedMask;`，即**剥掉 NumLock 位**；
- `:221` `FcitxHotkeyGetKey(originsym, state, &sym, &state)` 后 `sym = KP_1, state = 0`，于是命中选词；
- `:252` 当引擎返回 `IRV_TO_PROCESS` 且选词未命中时，
  `XimForwardKeyInternal(xim, GetXimIC(ic), &call_data->event)` 转发的是**含 NumLock 的原始 XKeyEvent**。

**关键结论**：只要让 `KP_0..KP_9` 不再被 `PadToMain` 折算，就不会命中选词串；
之后 Google 拼音 `FcitxGooglePinyinDoInput` 对 `KP_` 返回 `IRV_TO_PROCESS`，
XIM 转发原始事件，应用用 `XLookupString` 在 NumLock 开启时即可把 `KP_1` 解析为字符 `1`——
链路端到端闭环，不需要改动转发逻辑。

**English**: The candidate-selection chain was pinned down from upstream source plus local disassembly,
with no blind patching:

```
ime.c:894  FcitxInstanceProcessKey
  → FcitxCandidateWordCheckChooseKey
  → FcitxHotkeyCheckChooseKeyAndModifier   (ime.c:1865, libfcitx-core.so.0.3)
      if (state != (unsigned)candState) return -1;
      char *p = strchr(strChoose, FcitxHotkeyPadToMain(sym));   // ime.c:1871
      return p ? p - strChoose : -1;
  → FcitxHotkeyPadToMain                   (hotkey.c:876, libfcitx-config.so.4.1)
      PAD_TO_MAIN(FcitxKey_KP_0, FcitxKey_0);   ...   PAD_TO_MAIN(FcitxKey_KP_9, FcitxKey_9);
```

`FcitxHotkeyPadToMain` is a 62-entry jump table (vaddr `0x126e0`, index = `sym - 0xff80`) that
hard-codes `KP_0..KP_9` (`0xffb0..0xffb9`, indices `0x30..0x39`) down to main-row `0..9`,
**with no configuration switch**, identically for every fcitx4 engine (Google, Sogou, etc.).

The XIM frontend key flow (`src/frontend/xim/ximhandler.c`) was verified too:

- `:216` `XLookupString(kev, ..., &originsym, NULL)` yields `originsym = KP_1 (0xffb1)`, string `"1"`;
- `:219` `state = kev->state - NumLock - CapsLock - ScrollLock; state &= UsedMask;` — **NumLock is stripped**;
- `:221` `FcitxHotkeyGetKey(originsym, state, &sym, &state)` gives `sym = KP_1, state = 0`, so it hits selection;
- `:252` when the engine returns `IRV_TO_PROCESS` and no candidate is selected,
  `XimForwardKeyInternal(xim, GetXimIC(ic), &call_data->event)` forwards the **original XKeyEvent with NumLock intact**.

**Key conclusion**: once `KP_0..KP_9` stop being folded by `PadToMain`, they no longer match the
selection string; Google Pinyin's `FcitxGooglePinyinDoInput` then returns `IRV_TO_PROCESS` for `KP_`,
XIM forwards the original event, and the application resolves `KP_1` to the character `1` via
`XLookupString` with NumLock on — a closed end-to-end loop requiring no forwarding changes.

### 2.2 排除方案 / Options Considered and Rejected

| 方案 / Option | 结论 / Verdict |
|---|---|
| fcitx 配置项 | 无开关，`PadToMain` 硬编码 / No switch; hard-coded in `PadToMain` |
| `Shift` 临时切英文 | 通用但每次多一次按键，无法「零改动」满足需求 / General but one extra keystroke each time |
| `fcitx-autoeng` 触发词表 | 需预先枚举，无法覆盖随机验证码 / Requires pre-enumeration, cannot cover random captchas |
| 迁到 fcitx5 + Rime `kp_num_processor.lua` | 与用户「fcitx5 不好用」结论冲突，属重大回退 / Conflicts with prior "fcitx5 unusable" verdict |
| 改 `libfcitx-core` 选词函数 | 入口无足够 NOP 空间插桩，需改代码段 / No NOP headroom at entry, requires code-section rewrite |
| **改 `libfcitx-config` 跳转表 10 个表项** | **纯数据改动、20 字节、可精确审计、最接近零风险 / Pure data edit, 20 bytes, auditable, lowest risk** |

### 2.3 补丁实施 / Patch Application

**中文**：目标为 `/usr/lib/x86_64-linux-gnu/libfcitx-config.so.4.1`（`libfcitx-config.so.4` 软链所指的真实文件）。
仅把跳转表索引 `0x30..0x39` 的 10 个 `int32` 表项改为 default 分支的相对偏移 `-15376`
（目标 `0xead0`: `mov %edi,%eax; retq`，即返回原 sym）。原表项值依次为 `-15216 - 16*(idx-0x30)`，
高 2 字节本就是 `0xffff` 与 default 相同，因此实际只改动 **20 字节**。
非数字小键盘键（Enter、方向、加减乘除、Equal 等）的折算完全保留；
`libfcitx-core`、`fcitx-unicode`、`fcitx-autoeng`、`fcitx-punc`、`fcitx-quickphrase` 的代码均未改动。

用 `dpkg-divert` 保护，避免 apt 升级覆盖：

```bash
sudo dpkg-divert --add --rename \
  --divert /usr/lib/x86_64-linux-gnu/libfcitx-config.so.4.1.distrib \
  /usr/lib/x86_64-linux-gnu/libfcitx-config.so.4.1
```

**English**: Target is `/usr/lib/x86_64-linux-gnu/libfcitx-config.so.4.1` (the real file behind the
`libfcitx-config.so.4` symlink). Only the 10 `int32` jump-table entries at indices `0x30..0x39`
are rewritten to the default branch's relative offset `-15376` (target `0xead0`:
`mov %edi,%eax; retq`, i.e. return the original sym). Original values are `-15216 - 16*(idx-0x30)`;
their upper 2 bytes are already `0xffff` like the default, so **only 20 bytes actually change**.
Folding of all non-digit keypad keys (Enter, arrows, `+ - * / =`, etc.) is preserved, and the code
of `libfcitx-core`, `fcitx-unicode`, `fcitx-autoeng`, `fcitx-punc`, `fcitx-quickphrase` is untouched.

Protected with `dpkg-divert` so apt upgrades cannot overwrite it (command above).

---

## 3. 成果与验证 / Results & Verification

**中文**：补丁已部署并在真实桌面 `:0` 生效，fcitx 重启后确认加载补丁库（inode `3417541`）。
保持 NumLock 开启即可：**中文输入态下小键盘数字直接上屏数字，主键盘数字照常选词**。

**English**: The patch is deployed and live on desktop `:0`; fcitx was restarted and confirmed to map
the patched library (inode `3417541`). With NumLock on: **numpad digits commit directly as digits
in Chinese mode, while main-row digits select candidates as before**.

| 验证项 / Check | 结果 / Result |
|---|---|
| `FcitxHotkeyPadToMain(KP_0..KP_9)`（ctypes 直调） | 全部返回原 sym `0xffb0..0xffb9` / all return original sym |
| 非数字折算对照（KP_Enter `0xff8d`→`0xff0d`、KP_Multiply `0xffaa`→`0x2a`、KP_Divide `0xffaf`→`0x2f`、KP_Equal `0xffbd`→`0x3d`） | 保留 / preserved |
| `FcitxHotkeyCheckChooseKeyAndModifier`（ctypes 直调） | 主键盘 `1` → 候选序号 `0`；小键盘 `KP_1` → `-1`（不选词） / main `1`→index 0, `KP_1`→-1 |
| 隔离 Xvfb + GTK3 对照 | `nihao` → `你好`；`ni` + 主键盘 `1` → `你`，无回归 / no regression |
| 真实桌面 `:0` 只读 `XLookupString` | `KP_1`(keycode 87) + `state=0x10`(NumLock on) → `str='1'`；`state=0x00` → `KP_End`（符合 NumLock 语义） |
| 二进制差异 | 仅 20 字节，原库 SHA-256 `f9747cc0f834be2d1048de3722cfe9547dcf8123fe1f3c31f0800ab444298b4c` |

> **诚实说明 / Honest note**：Xvfb 虚拟显示无法可靠模拟 NumLock 小键盘（连无预编辑的 `KP_1 KP_2`
> 都会被吞键），故「小键盘参与选词」依据用户实际描述与源码、以及真实桌面只读 `XLookupString` 核验，
> 并非在虚拟显示里复现；未把未验证的结论当成已验证。
> Xvfb cannot reliably simulate NumLock keypad events (even bare `KP_1 KP_2` are swallowed), so the
> numpad-selection behavior rests on the user's report, source analysis, and read-only `XLookupString`
> checks on the live desktop — not on a virtual-display reproduction.

---

## 4. 局限与回退 / Limitations & Rollback

**中文**：本补丁只解决**数字键归属**（小键盘数字不参与选词），验证码中的**字母部分**在中文态下仍会被
拼音引擎解析。若要整串无感输入任意验证码，最稳妥仍是按一下左 `Shift` 临时切英文，
或配合 `fcitx-autoeng` 词表处理常见英文前缀。此外这是个二进制补丁：系统升级 `libfcitx-config` 时，
apt 会把新版本装到 `.distrib` 而保留补丁文件，需在升级后重新核对/重打。

回退（恢复原版库并重载 fcitx）：

```bash
sudo dpkg-divert --remove --rename \
  --divert /usr/lib/x86_64-linux-gnu/libfcitx-config.so.4.1.distrib \
  /usr/lib/x86_64-linux-gnu/libfcitx-config.so.4.1
pkill -x fcitx; fcitx -r
```

**English**: This patch only fixes **digit-key ownership** (numpad digits no longer select candidates);
the **letter portion** of a captcha is still parsed by the pinyin engine in Chinese mode. For
effortless entry of arbitrary captchas, tapping left `Shift` for temporary English mode remains the
most robust option, optionally combined with `fcitx-autoeng` trigger words for common prefixes.
Being a binary patch, on `libfcitx-config` package upgrades apt will install the new version into
`.distrib` while keeping the patched file — re-verify or re-apply after upgrades.

Rollback command above restores the original library and reloads fcitx.

---

## 5. 复现脚本 / Reproducibility

本目录附带：/ Bundled in this directory:

- [`patch_keypad.py`](patch_keypad.py) — 从原版库生成补丁副本并校验差异 / builds the patched copy from the original library and verifies the diff;
- [`revert.sh`](revert.sh) — 移除 divert、恢复原版并重载 fcitx / removes the divert, restores the original and reloads fcitx.

**免责 / Disclaimer**：直接修改系统库存在风险，操作前务必备份并确认 `dpkg-divert` 生效；
本补丁仅针对 `libfcitx-config4 4.19.x`（Debian bullseye，文件大小 97792 字节、跳转表 vaddr `0x126e0`）验证，
其他版本需先重新定位跳转表偏移。
Modifying system libraries carries risk — back up first and confirm `dpkg-divert` is active.
Verified only against `libfcitx-config4` on Debian bullseye (97792 bytes, jump table vaddr `0x126e0`);
other versions require relocating the jump table.

---

## 6. 运维踩坑：软链回归与 autoeng 配合 / Ops Pitfall: Symlink Regression & autoeng

**中文**：`dpkg-divert` 保护的是真实文件 `libfcitx-config.so.4.1`，但动态链接器实际按 SONAME
加载软链 `libfcitx-config.so.4`。2026-12-28 09:20 系统重建该软链为指向 `libfcitx-config.so.4.1.distrib`
（原版库），导致补丁库虽在磁盘上却未被 fcitx 加载，小键盘补丁实际失效。排查与修复：

```bash
# 核对软链指向与进程实际加载的库
ls -la /usr/lib/x86_64-linux-gnu/libfcitx-config.so.4*
grep 'libfcitx-config' /proc/$(pgrep -x fcitx | head -1)/maps
# 若软链指回 .distrib，重新指向补丁库并重启 fcitx
sudo ln -sfn libfcitx-config.so.4.1 /usr/lib/x86_64-linux-gnu/libfcitx-config.so.4
pkill -x fcitx; fcitx -d
```

**另需澄清补丁边界**：本补丁按设计「主键盘数字继续选词、小键盘数字不选词」，因此
`win` + **主键盘** `10` 必然仍是 `我in0`，补丁对此不适用。要让 `win10` 这类固定英文前缀
在主键盘下也整串上屏，应对症启用 `fcitx-autoeng` 触发词表：把系统自带 12 条前缀连同
`win`、`win10`、`win11`、`windows`、`office`、`python`、`linux`、`pdf`、`cpu`、`gpu`、`usb`
写入 `~/.config/fcitx/data/AutoEng.dat` 后 `fcitx -r`。真实桌面实测：`win` + `10` → `win10`，
紧接 `nihao` → `你好`（提交后自动回中文，无卡住），`windows` 整串上屏。随机验证码仍建议左 `Shift`
临时切英文；另注意 `xdotool key KP_1` 会自动附加 Shift 走 `KP_End` 层，无法可靠模拟真实 NumLock
小键盘，故小键盘行为应以真实键盘为准。

**English**: `dpkg-divert` protects the real file `libfcitx-config.so.4.1`, but the dynamic linker
loads via the SONAME symlink `libfcitx-config.so.4`. On 2026-12-28 09:20 the system recreated that
symlink pointing to `libfcitx-config.so.4.1.distrib` (the original library), so the patch sat on disk
without being loaded by fcitx. Diagnosis and fix are shown above.

**Scope clarification**: by design, main-row digits still select candidates, so `win` + **main-row**
`10` necessarily yields `我in0` — the patch does not apply here. To make fixed English prefixes like
`win10` commit as a whole from the main keyboard, enable the `fcitx-autoeng` trigger-word list
(command above). Live desktop verification: `win`+`10` → `win10`, followed by `nihao` → `你好`
(auto-returns to Chinese, no stuck state), and `windows` commits whole. Random captchas still favor
a left `Shift` tap for temporary English mode; note also that `xdotool key KP_1` implicitly adds Shift
and hits the `KP_End` layer, so it cannot faithfully emulate a real NumLock keypad — verify keypad
behavior on a physical keyboard.

## 7. 小键盘数字重排问题与 LD_PRELOAD 原文提交 / NumPad Digit Reordering & LD_PRELOAD Raw Commit

> 2026-12-28 后续：第 6 节的 `autoeng` 配合方案已被撤回，原因与最终解法如下。
> Follow-up 2026-12-28: the `autoeng` complement in §6 was retracted; see below.

### 7.1 现象 / Symptom
用户实际用小键盘输入时发现字母数字被**重排**，而非原样输出：
With a real NumPad, letters and digits were **reordered** instead of kept in order:

| 输入 / Input | 期望 / Expected | 实际 / Actual |
|---|---|---|
| `g` + KP_1 + `y` + KP_2 + Enter | `g1y2` | `12gy` |
| `win` + KP_1 + KP_0 + Enter | `win10` | `10win` |

且 `autoeng` 词表带来副作用：按完 `win` 必须先回车，否则小键盘数字打不出来。故把
`~/.config/fcitx/data/AutoEng.dat` 移走为 `.bak` 撤回该方案。
The `autoeng` trigger list also broke the flow: after `win`, Enter was required before NumPad digits
would appear. `AutoEng.dat` was therefore moved aside (`.bak`).

### 7.2 根因 / Root Cause
第 2 节的 `PadToMain` 补丁让小键盘数字不再参与选词后，按键走 `IRV_TO_PROCESS`，
由 `ximhandler.c:252` 转发**含 NumLock 的原始 XKeyEvent**，数字立刻上屏。
但此时字母仍停留在 `fcitx-googlepinyin` 的 `buf`（preedit）中，直到 Enter/Space 才提交，
于是数字总排在字母前面，形成 `12gy` / `10win`。
Once §2's `PadToMain` patch stops NumPad digits from selecting candidates, the key falls through to
`IRV_TO_PROCESS` and `ximhandler.c:252` forwards the raw XKeyEvent (with NumLock), so the digit commits
immediately — while the letters are still buffered in `fcitx-googlepinyin`'s `buf` (preedit) and only
commit on Enter/Space. Digits therefore jump ahead of letters.

### 7.3 复现方法 / Reproduction
`xdotool key KP_1` 会自动附加 Shift 落到 `KP_End` 层，无法可靠模拟 NumLock 小键盘。
改用 `libXtst` 的 `XTestFakeKeyEvent` 直接发原始 keycode（`87=KP_1, 88=KP_2, ..., 90=KP_0`），
NumLock 保持 on，可精确复现 `12gy` / `10win`。
`xdotool key KP_1` implicitly adds Shift (hitting `KP_End`), so it cannot emulate NumLock reliably.
Using `libXtst XTestFakeKeyEvent` with raw keycodes (`87=KP_1 … 90=KP_0`) reproduces `12gy` / `10win`
exactly.

### 7.4 最终方案 / Final Solution
新增 `fcitx_keypad_raw.c`（`LD_PRELOAD` 拦截 `FcitxInstanceProcessKey`）：
当 `event == FCITX_PRESS_KEY(0)`、`state == 0`、`sym ∈ [0xffb0, 0xffb9]`（`KP_0..KP_9`），
且 `FcitxInputStateGetRawInputBuffer` 非空时，先调用 `FcitxInstanceCommitString` 提交原始字母缓冲、
再 `FcitxInstanceResetInput` 清空，最后调用真实 `FcitxInstanceProcessKey` 让数字照常上屏。
顺序即变为 `g1y2` / `win10`。主键盘数字（`0x30..0x39`）完全不拦截，仍照常选词。
`fcitx_keypad_raw.c` uses `LD_PRELOAD` to wrap `FcitxInstanceProcessKey`. On a modifier-free NumPad
digit press with non-empty `RawInputBuffer`, it commits the raw buffer via `FcitxInstanceCommitString`
and resets via `FcitxInstanceResetInput` before delegating to the real function, so the digit's own
commit follows the letters. Main-row digits (`0x30..0x39`) are untouched.

持久化：`dpkg-divert` 将 `/usr/bin/fcitx` 转移为 `/usr/bin/fcitx.distrib`，替换为 bash wrapper
自动注入 `LD_PRELOAD=/usr/lib/x86_64-linux-gnu/fcitx-keypad-raw.so`（`exec -a fcitx` 保持进程名），
登录会话重启同样生效。第 2 节的 `PadToMain` 补丁保留作为纵深防御。
For persistence, `/usr/bin/fcitx` is diverted to `.distrib` and replaced with a bash wrapper that
exports `LD_PRELOAD` then `exec -a fcitx /usr/bin/fcitx.distrib "$@"`; the §2 `PadToMain` patch is
kept as defense in depth.

### 7.5 验证 / Verification（真实桌面 :0，libXtst 原始 keycode）
- `g` + KP_1 + `y` + KP_2 + Enter → `g1y2`
- `win` + KP_1 + KP_0 + Enter → `win10`
- `a` + KP_3 + `f` + KP_9 + `K` + KP_2 + Enter → `a3f9k2`（第 8 节起已改进为 `a3f9K2` / improved to `a3f9K2` since §8）
- 混合后中文自动恢复：`g1y2` + `nihao` → `g1y2你好`；`win10` + `nihao` → `win10你好`
- 主键盘无回归：`g`+`1`+`y`+`2` → `个也`；`n`+`i`+`1` → `你`；纯小键盘 `KP_1 KP_2 KP_3` → `123`

### 7.6 局限与回退 / Limitations & Rollback
- 字母经拼音引擎缓冲会归一化为小写（`K` → `k`）——**已于第 8 节解决** / **resolved in §8**。
- 方案依赖 `fcitx-googlepinyin` 把 `buf` 同步到 `RawInputBuffer`（eim.cpp:333 已确认）。
  Relies on `fcitx-googlepinyin` syncing `buf` to `RawInputBuffer` (confirmed at eim.cpp:333).
- `revert.sh` 已更新，可一键撤销 wrapper、`fcitx-keypad-raw.so`、`PadToMain` 补丁并恢复 `AutoEng.dat`。

---

## 8. 候选框残留与大写字母归一化修复 / Stale Candidate Popup & Uppercase Preservation

> 2026-12-28 后续：第 7 节方案上屏顺序正确，但暴露两个新问题，均在同一 LD_PRELOAD 库中修复。
> Follow-up 2026-12-28: §7 produced correct text order but exposed two more issues, both fixed in the same LD_PRELOAD library.

### 8.1 现象 / Symptom
1. **残留候选框 / Stale candidate popup**：连续输入 `g1y2win10g1y2` 后文字上屏正确，但屏幕残留最后一个拼音缓冲的候选框（如 `y` → `1.有 2.也 3.要…` 或 `w in` → `1.我 2.为…`），按空格、退格、回车均无反应，无法关闭。
   After typing `g1y2win10g1y2`, text commits correctly but a candidate popup showing the last raw pinyin (`y`, `w in`) stays on screen and ignores Space/Backspace/Enter.
2. **大写字母被归一化 / Uppercase letters lowercased**：`K`（Shift+k）经拼音引擎缓冲后变成 `k`，导致 `a3f9K2` → `a3f9k2`，大小写敏感的验证码/密码不可用。
   `K` (Shift+k) becomes `k` after passing through the pinyin buffer, breaking case-sensitive captchas/passwords.

### 8.2 根因 / Root Cause
反汇编 `libfcitx-core.so.0` 的 `FcitxInstanceProcessInputReturnValue`（`0x10d00`）可见 fcitx 标准重置序列：
Disassembling `FcitxInstanceProcessInputReturnValue` (`0x10d00`) in `libfcitx-core.so.0` shows fcitx's standard reset sequence:

```
FcitxInstanceCommitString (0xe100)
  -> FcitxInstanceCleanInputWindow (0x10ba0)
  -> FcitxUIUpdateInputWindow (0x165e0)
  -> FcitxInstanceResetInput (0x106c0)
  -> FcitxUICloseInputWindow (0x165c0)   <-- 关闭候选框 / dismisses popup
```

`FcitxInstanceResetInput` 只清候选链表与 `RawInputBuffer`，**不刷新/关闭 UI 候选窗口**。
§7 的补丁只调用了 `CommitString` + `ResetInput`，漏了 `FcitxUICloseInputWindow`，
于是内部已无输入、按键不再被输入法处理，但 UI 候选窗口还挂着旧内容，形成「去不掉的候选框」。
`FcitxInstanceResetInput` only clears the candidate list and `RawInputBuffer`, it does **not** refresh/close the
UI candidate window. §7 omitted `FcitxUICloseInputWindow`, leaving a stale popup whose backing state was empty —
so Space/Backspace/Enter had nothing to act on.

大写归一化同样源于字母进入了拼音引擎的 `RawInputBuffer`：任何进缓冲的字母都被转小写。
Uppercase loss has the same origin: any letter entering the pinyin `RawInputBuffer` is lowercased.

### 8.3 修复 / Fix
在 `fcitx_keypad_raw.c` 中：
- 每次原文提交后补上 `FcitxUICloseInputWindow(instance)`，与 fcitx 标准重置序列一致。
- 新增大写 ASCII 字母分支：`event==0`、`sym ∈ ['A','Z']`、`state` 仅含 Shift(0x1)/CapsLock(0x2)/NumLock(0x10) 时，
  先提交缓冲并关闭候选框，再直接返回 `IRV_TO_PROCESS (0)`（`ime.h` 定义：交回客户端处理原始按键），
  让 Shift+字母 / CapsLock 字母原样上屏，不经过拼音引擎缓冲。Ctrl/Alt/Super 组合键不拦截。
  Main-keyboard digits and lowercase letters remain untouched.

In `fcitx_keypad_raw.c`: call `FcitxUICloseInputWindow` after every raw commit; and for uppercase ASCII letters
with only Shift/CapsLock/NumLock modifiers, commit+close then return `IRV_TO_PROCESS (0)` so the raw key event
is forwarded to the client verbatim. Ctrl/Alt/Super combos and lowercase letters are untouched.

### 8.4 验证 / Verification（真实桌面 :0，libXtst 原始 keycode + 截图）
- `g KP_1 y KP_2 w i n KP_1 KP_0 g KP_1 y KP_2` → `g1y2win10g1y2`，**无残留候选框** / no stale popup（截图确认）
- `g KP_1 y KP_2 SPACE` → `g1y2 `（空格正常响应，未卡死）/ Space still responsive
- `a KP_3 f KP_9 SHIFT+K KP_2` → `a3f9K2`（**大写 K 保留**）/ uppercase `K` preserved
- `SHIFT+A SHIFT+B KP_1` → `AB1`
- 主键盘无回归：`n i 1 RETURN` → `你`；`g 1 y 2 RETURN` → `个也`

### 8.5 关于自动英文词库 / About AutoEng.dat
系统默认 `/usr/share/fcitx/data/AutoEng.dat` 含 12 条网络/协议前缀（`www.` `ftp.` `http:` `mail.` `blog` `news`
`bbs.` `forum.` `https` `ftp:` `telnet:` `mailto:`），并非空。
第 7 节曾往用户态 `~/.config/fcitx/data/AutoEng.dat` 写入 `win`/`win10`/`windows` 等 12 条，
因触发「打完 win 必须回车」副作用已移为 `AutoEng.dat.bak` 停用。
第 8 节从机制上解决了大小写与顺序问题，无需再依赖 `autoeng` 词表，故保持停用。
The system default `AutoEng.dat` has 12 URL/protocol prefixes (not empty). The 12 custom `win*` entries added
in §7 were moved to `AutoEng.dat.bak` due to the "must press Enter after win" side effect; §8 removes the
need for `autoeng` entirely, so it stays disabled.

## 9. 百度式自动英文补全 / Baidu-style Automatic English Completion

Google 拼音引擎无中英混输/英文补全能力（二进制核实：仅有 `dict_pinyin.dat`，无英文词表或前缀索引）。
逆向百度私有 API 在合规与工程上均不可行；本机 fcitx5 源缺 `fcitx5-rime` 组件。
最终在已稳定的 fcitx4 + Google 拼音上，用第二个 `LD_PRELOAD` 模块增量实现英文前缀补全，
完整保留小键盘原样输出、大写直出、百度词库等既有成果。

Google Pinyin has no mixed Chinese-English input or English completion (verified: only `dict_pinyin.dat`).
Reverse-engineering Baidu's private API is neither compliant nor reliable; local apt lacks `fcitx5-rime`.
A second `LD_PRELOAD` module adds English prefix completion incrementally on the existing stable fcitx4 setup.

### 9.1 实现 / Implementation
- 源码 `fcitx-eng-complete.c`，词表 `eng_extra.txt`（常见科技/AI/计算机词汇，含 `workbuddy`/`llm`/`gpu`/`api` 等）。
- 构造期 `dlopen("libfcitx-core.so.0")` 解析候选列表 API，加载 hunspell `en_US.dic`（49,270 词）与 `eng_extra.txt`，排序去重。
- hook `FcitxInstanceProcessKey`（正确签名 `(instance, event, timestamp, sym, state)`；通过
  `FcitxInstanceGetInputState(instance)` 取输入状态，此前误把 instance 当 state 导致注入从不触发）。
- 纯 ASCII 字母缓冲时：`FcitxCandidateWordReset` 清空拼音候选 → `FcitxCandidateWordAppend` 注入最多 10 个英文前缀匹配 → `FcitxUIUpdateInputWindow(instance)`。
- 候选回调写 `FcitxInputStateGetOutputString` 后返回 `IRV_COMMIT_STRING (0x208)`，上屏后自动回中文。
- 注入必须放在 `real_process_key` **之前**（core 在 ProcessKey 内部处理数字选词）与**之后**（引擎每次按键重建拼音候选列表）各一次。

### 9.2 验证 / Verification（真实桌面 :0，截图确认）
- `comput` → `1.computation 2.computational 3.compute 4.computer ...`；按 4 → 上屏 `computer`
- 随后 `nihao` + 1 → `computer你好`，中文状态自动恢复 / returns to Chinese automatically
- `work` → `1.work ... 9.workbuddy`；按 1 → `work`
- `llm` → `1.llm`；按 1 → `llm`
- 小键盘/大写补丁无回归 / NumPad and uppercase patches unaffected

### 9.3 边界 / Limitations
- 本地词库级补全，无百度云端词频与联想 / Local dictionary completion only, no Baidu cloud ranking.
- 新词需加入 `eng_extra.txt` 并重启 fcitx / New words require adding to `eng_extra.txt` and restarting fcitx.

### 9.4 回归修复：单字汉字打不出来 / Regression: Single Chinese Characters Broke
- 现象：加入英文补全后 `a`/`wo`/`chen` 等拼音单字上屏成英文或不上屏。
- 根因1：原实现用 `FcitxCandidateWordReset` 清空整表后重建，把中文候选的 `callback`/`owner`/`priv` 换成了英文回调；
  Google 拼音的中文选词依赖 `priv` 中的索引调用 `im_choose`，丢失后中文无法上屏。
- 根因2：`FcitxCandidateWordFree` 会 `free(priv)`，注入候选的 `priv=instance` 是悬空隐患。
- 根因3：hunspell 的 `Chen/M`（专有名词）让 `chen` 被判为「完整英文词」抢占首位。
- 修复：
  - 只删除/插入自己注入的候选（callback==eng_choose），中文候选对象完全不碰；
    注入候选 `priv=NULL`，选词回调改用静态保存的 instance。
  - 加拼音冲突名单（a/wo/ni/chen/china/...），这些输入即便命中英文词也保持中文优先。
  - 英文乱串被拼音硬解时（首候选 ≥2 个 UTF-8 字符，如 `comput`→`从欧盟普通`）英文补全过程优先。
  - 完整英文词（work/llm/computer）英文优先。
- 验证：`a→啊` `wo→我` `chen→陈` `nihao→你好`；`work→work` `llm→llm`；
  `comput`+4→`computer`+中文恢复；小键盘/大写补丁无回归。
