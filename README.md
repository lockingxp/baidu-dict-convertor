```
 ____   _____     _     ____   __  __   _____
|  _ \ | ____|   / \   |  _ \ |  \/  || ____|
| |_) ||  _|    / _ \  | | | || |\/| ||  _|
|  _ < | |___  / ___ \ | |_| || |  | || |___
|_| \_\|_____|/_/   \_\|____/ |_|  |_||_____|
```

# 百度输入法词库转换器 · Baidu IME Dictionary Convertor

**中文** | [English](#english)

由 `baidu-dict-import` 与 `fcitx-cloud-candidate-race` 合并而来，并扩展为四类词库任意互转工具。
Merged from `baidu-dict-import` and `fcitx-cloud-candidate-race`, extended to convert freely among four dictionary formats.

---

## 功能 / Features

| 格式代号 / Format | 说明（中文） | Description (English) |
|---|---|---|
| `win_user` | Windows 版用户词库 `.bin`（`<cnword>` 段，魔改 base64 + `MASK 0x2D382324` 异或位旋转） | Windows user dictionary `.bin` (custom base64 + XOR/rotate) |
| `win_special` | Windows 版专项/分类词库 `.bdict`（`0x350` 头 + 拼音索引对 + UTF-16LE 词） | Windows specialized/category `.bdict` |
| `linux_user` | Linux 版用户词库（`fcitx-baidupinyin` 导入/导出文本，UTF-16LE BOM，`词(拼音\|拼音) 频度`） | Linux user dictionary import/export text (UTF-16LE BOM) |
| `plain` | 词库明文（UTF-8，`词<TAB>拼音1 拼音2<TAB>频度`；兼容读入百度 UTF-16LE 明文） | Plain UTF-8 text; also reads Baidu UTF-16LE plaintext |

四类格式之间 **任意双向互转**（4 × 3 = 12 条路径全部由同一中间模型 `Entry(word, pinyin, freq, extra)` 完成），
并支持格式自动探测、多词库合并去重与旧子命令兼容。
**Arbitrary pairwise conversion** (all 12 directed paths) through one canonical `Entry` model,
plus auto format detection, deduplicating merge, and legacy subcommand compatibility.

## 环境要求 / Requirements

- Python 3.8+，纯标准库，无第三方依赖 / stdlib only, no third-party packages
- 仅 `import` / `count` 子命令需要 Linux 版百度输入法引擎 `libbaiduiptcore.so`（银河麒麟 V10 SP1 实测）
  / Only `import` and `count` require the Linux Baidu engine binary

## 使用 / Usage

```bash
# 任意互转（省略 -f 时自动探测输入格式）/ Convert (input format auto-detected if -f omitted)
python3 baidu_dict_convertor.py convert -i win_user.bin -f win_user -o dict.txt -t plain
python3 baidu_dict_convertor.py convert -i dict.txt -o linux_user.bin -t linux_user
python3 baidu_dict_convertor.py convert -i dict.txt -o special.bdict -t win_special
python3 baidu_dict_convertor.py convert -i special.bdict -o win_user.bin -t win_user

# 查看格式与统计 / Inspect
python3 baidu_dict_convertor.py info -i win_user.bin

# 合并去重 / Merge with dedup
python3 baidu_dict_convertor.py merge -i a.txt b.txt -o merged.txt -t plain

# 旧命令兼容 / Legacy commands
python3 baidu_dict_import.py decode 百度输入法词库导出.bin -o dict.txt
python3 baidu_dict_import.py parse-bdict "dict_file_*.bdict" -o bdict.txt
python3 baidu_dict_import.py import dict.txt
python3 baidu_dict_import.py count
```

## 实测验证 / Verified Results

| 项目 / Item | 结果 / Result |
|---|---|
| `decode` 真实 Windows bin / Real Windows bin | 75,947 行全部解出，0 失败 / all 75,947 lines, 0 failures |
| `parse-bdict` 分类词库 / Category dicts | 8 个文件 25,029 条 / 25,029 entries from 8 files |
| 引擎批量导入 / Engine batch import | 74,202 条，约 44 万词/秒 / ~440k words/s |
| 最终词库 / Final dictionary | 95,307 条，重载与抽查通过 / 95,307 entries, reload & spot-check passed |
| 四格式 12 条转换路径 + 3,000 条真实数据往返 / 12 paths + 3,000-entry roundtrip | 全部通过 / all passed (`python3 tests/test_convertor.py`) |

## 格式要点与限制 / Format Notes & Limitations

- **可逆性 / Reversibility**：`win_user` 的编码器是 `decode_bin_line` 的精确逆运算并带逐行自校验；
  `win_special` 可回写 `0x350` 头 + 拼音索引对，旧解析器 100% 解出。
  / The `win_user` encoder is the exact inverse of `decode_bin_line` with a per-line self-check;
  `win_special` writes back a `0x350` header plus syllable pairs, fully readable by the legacy parser.
- **`.bdict` 无频度 / No frequency in `.bdict`**：经 `win_special` 中转时频度归一化为 1，属格式固有约束。
  / Frequency is normalized to 1 via `win_special`, an inherent format constraint.
- **`.bdict` 音节表约束 / Syllable table**：要求音节数=字数且 ≤20，拼音须落在百度声母/韵母表内；
  不满足的条目会被跳过并计数。/ Entries failing these checks are skipped and counted.
- **引擎导入 / Engine import**：`词(拼音|拼音) 频度` UTF-16LE，**频度为 0 的行被引擎跳过**；
  `InputLib::create` 第 4 参数（用户数据目录）不能为 NULL，两目录参数不能传反。
  / Rows with frequency 0 are silently skipped; the 4th argument must not be NULL and directory order matters.

## 原理 / How It Works

- Windows `.bin`：64 字符魔改 base64 表 + `MASK 0x2D382324` 异或 + 位旋转，算法源自
  [imewlconverter issue #204](https://github.com/studyzy/imewlconverter/issues/204)，本工具实现其逆编码并验证 0 失败。
- Linux 引擎导入链（符号未剥离，ctypes 直接调用）：
  `InputLib::create(PlatformEnv*, NetMan*, sys_dict_dir, user_data_dir)` → `core = *(InputLib + 8)`
  → `UserDict::userword_import(core + 0x8174, path, core)` → `ipt_core_save(core)`；
  `PlatformEnv`/`NetMan` 用 16 槽全 no-op 假 vtable 桩即可。

## 风险与免责 / Risks & Disclaimer

直接操作引擎私有数据结构；`import` 默认自动全量备份。仅在银河麒麟 V10 SP1 + 百度输入法 1.0.1.0 上验证，
其他版本请先小批量测试。请勿用于非法用途。
Manipulates private engine structures; `import` backs up automatically by default. Verified only on Kylin V10 SP1
with Baidu IME 1.0.1.0 — test on a small batch elsewhere. Do not use for illegal purposes.

## 致谢 / Acknowledgements

- [imewlconverter](https://github.com/studyzy/imewlconverter) issue #204（Windows bin 解码算法）

## License

MIT

---

# English

`baidu-dict-convertor` is the merge of `baidu-dict-import` and `fcitx-cloud-candidate-race`.
It migrates Windows Baidu IME user dictionaries to Linux and converts among four dictionary formats
(`win_user`, `win_special`, `linux_user`, `plain`) in any direction, with zero third-party dependencies.

See the [Features](#features), [Usage](#usage), [Verified Results](#verified-results), and
[fcitx-cloud-candidate-race](#fcitx-cloud-candidate-race--fcitx-云候选竞态完整复盘--full-postmortem) sections above.
The original race-condition investigation artifacts (logs, patches, test rig) live in
[`docs/fcitx-cloud-candidate-race/`](docs/fcitx-cloud-candidate-race/), with the full bilingual
postmortem and critique in [`docs/fcitx-cloud-candidate-race/POSTMORTEM.md`](docs/fcitx-cloud-candidate-race/POSTMORTEM.md).

---

## fcitx-cloud-candidate-race — fcitx 云候选竞态完整复盘 / Full Postmortem

> 合并自 `lockingxp/fcitx-cloud-candidate-race`；原始证据见 `docs/fcitx-cloud-candidate-race/`。
> Merged from `lockingxp/fcitx-cloud-candidate-race`; raw evidence in `docs/fcitx-cloud-candidate-race/`.

### 1. 核心结论 / Bottom Line

**中文**：本机输入法反复出现数字选词错位、吞字、`☁` 上屏与崩溃，根因是百度闭源引擎
`fcitx-baidupinyin` 的 **云候选异步竞态**（`CANDFLAG_CLOUD` 返回瞬间改写候选列表，显示序号与引擎内部索引失同步）；
叠加「Linux 版词库只能清空不能导入」「麒麟打包 `FCITXDIR` 字典路径 bug」「升级触发黑屏/锁屏」
等一连串厂商与发行版缺陷。最终选择：**系统级 fcitx4 + Google 拼音，仅保留搜狗与谷歌，
将两份百度词库（75,947 + 25,052 行）合并编译进 Google 词典并用 `dpkg-divert` 保护**。

**English**: Repeated wrong number-key selection, swallowed characters, `☁` committed to text,
and crashes traced to the **asynchronous cloud-candidate race** in Baidu's closed-source
`fcitx-baidupinyin` (`CANDFLAG_CLOUD` rewrites the candidate list on arrival, desynchronizing
display indices from engine indices), compounded by "Linux UI can only clear, never import",
a Kylin `FCITXDIR` dictionary-path bug, and upgrade-induced black screens / lock screens.
**Final choice**: system-level fcitx4 + Google Pinyin; keep only Sogou and Google; merge both
Baidu dictionaries (75,947 + 25,052 lines) into the Google dictionary, protected by `dpkg-divert`.

### 2. 结构化复盘 / Structured Retrospective

| 维度 / Dimension | 内容（中文） | Content (English) |
|---|---|---|
| **问题 / Problems** | ① 百度云候选数字键错位：`woxianshiyige` 按 4 选「我先」后云候选「十四格」异步返回，再按 3 上屏「我先十四格」；② 吞字、`☁` 上屏、引擎崩溃；③ Linux 百度设置界面只能清空词库、不能导入、无账号同步；④ 升级后频繁黑屏，F7 后回锁屏；⑤ fcitx5 候选乱码/不好用；⑥ 用户态 Google 方案候选乱码 | ① Baidu cloud-candidate number-key race: pressing 4 selects "我先", async "十四格" arrives, pressing 3 commits "我先十四格"; ② swallowed chars, `☁` committed, crashes; ③ Linux UI clears but cannot import, no sync; ④ post-upgrade black screens, F7 returns to lock screen; ⑤ fcitx5 garbled/unusable; ⑥ user-space Google garbled candidates |
| **尝试 / Attempts** | ① Edge A/B 测试 60+ 轮；② GTK3 immodule 数字键 50ms defer 补丁；③ 盲 hook 百度云候选（4 版 `fix.so`）；④ `fcitx --debug -d` + 实战抓日志；⑤ 关云候选；⑥ 逆向 `libbaiduiptcore.so` 批量导入；⑦ fcitx5 + libime 转换 95,244 条；⑧ LD_PRELOAD 用户态 Google；⑨ root 系统级安装 Google + 词典合并；⑩ 清理百度及其他输入法 | ① 60+ Edge A/B rounds; ② GTK3 immodule 50ms digit defer patch; ③ blind hooking of Baidu cloud candidates (4 `fix.so` builds); ④ `fcitx --debug -d` + live log capture; ⑤ disable cloud candidates; ⑥ reverse-engineer `libbaiduiptcore.so` batch import; ⑦ fcitx5 + libime convert 95,244 entries; ⑧ LD_PRELOAD user-space Google; ⑨ root system-wide Google install + dict merge; ⑩ purge Baidu and other IMEs |
| **踩坑 / Pitfalls** | 场景错配（Edge vs WorkBuddy/Electron 22）；`pkill -f` 误杀自身 shell；`pkill sogouImeService` 连带 fcitx 退出；dbus 自动激活反复拉起 fcitx4；`FCITXDIR` 触发麒麟打包 bug 跑到 `libdir/sunpinyin/data` 找字典；`InputLib::create` 第 4 参数 NULL 崩溃、两目录传反导致词库被「迁移」；频度 0 行被引擎静默跳过；Xvfb :99 残留 + UKUI 300s 锁屏 + Xorg `BadWindow` abort；Google 用户词典仅 40 字节空头；Google 词典最长 4 字 | Scene mismatch (Edge vs WorkBuddy/Electron 22); `pkill -f` kills own shell; `pkill sogouImeService` takes fcitx down; dbus auto-activation resurrects fcitx4; `FCITXDIR` triggers Kylin lookup bug into `libdir/sunpinyin/data`; `InputLib::create` NULL 4th arg crash, swapped dirs "relocate" user dict; freq-0 rows silently skipped; leftover Xvfb :99 + UKUI 300s lock + Xorg `BadWindow` abort; empty 40-byte Google user dict; Google dict 4-char limit |
| **解法 / Solutions** | 关云候选 `DoesShowCloudResult=false`（百度稳定态）；改用系统级 fcitx4 + Google 拼音；`DictBuilder` 合并两份百度明文编译进 Google 词典 + `dpkg-divert` 保护；基础库/glibc 保持原版；只清 `Xvfb :99`，不整机重启 | `DoesShowCloudResult=false` (Baidu stable state); switch to system-level fcitx4 + Google Pinyin; `DictBuilder` merges both Baidu plaintexts into Google dict + `dpkg-divert` guard; keep glibc/base libs untouched; kill only `Xvfb :99` without full reboot |
| **教训 / Lessons** | 用户亲历现象优先于自己的测试结论；测试场景必须与真实场景一致；闭源 addon 日志是金矿（`fcitx --debug` 只覆盖框架层）；竞态无法用「期望词 vs 实际词」统计测出，须同拍捕获候选窗口+提交内容；避免盲 hook 闭源二进制与宽泛 `pkill`；修改系统自带词典用 `dpkg-divert` 防 apt 覆盖 | User-observed symptoms outrank synthetic test conclusions; match the real app/scene; closed-source addon logs are gold (`fcitx --debug` only covers framework); races can't be measured by expected-vs-actual word statistics — capture candidate window + commit simultaneously; avoid blind hooking and broad `pkill`; guard modified system dicts with `dpkg-divert` |
| **最终选择 / Final Choice** | 系统原生 fcitx4 单实例，无 `LD_PRELOAD`/`FCITXDIR`；仅搜狗 + 谷歌，默认谷歌，XIM `@server=fcitx`；Google 词典 137,061 lemma（2,605,414 字节）含两份百度词库；真实桌面验证 `aihuazhen+1→矮化砧`、`naihanzuowu+1→耐旱作物`、`woxianlaiyige+1→我先来一个` | Native system fcitx4 single instance, no `LD_PRELOAD`/`FCITXDIR`; only Sogou + Google, default Google, XIM `@server=fcitx`; Google dict 137,061 lemmas (2,605,414 bytes) with both Baidu dicts; real-desktop verified `aihuazhen+1→矮化砧`, `naihanzuowu+1→耐旱作物`, `woxianlaiyige+1→我先来一个` |

### 3. 各责任方吐槽 / Critique of Responsible Parties

**中文**

1. **百度（闭源 Linux 版 `fcitx-baidupinyin`）**：云候选异步返回会改写候选列表结构，却不同步维护显示序号与引擎内部索引的映射——一个可稳定复现的数据竞争，多年不修，最终「解法」竟是让用户关掉云候选。更甚者，设置界面只能清空词库、不能导入，也没有账号同步；用户多年积累的个人词库被锁在私有二进制格式里，必须逆向 `libbaiduiptcore.so` 才能搬走自己的数据。自家 Windows 导出的 `.bin` 与 Linux 版之间甚至没有官方互通通道。
2. **麒麟 / UKUI 打包方**：定制 `FCITXDIR` 触发字典路径 bug，跑到 `libdir/sunpinyin/data` 找词典导致候选乱码；定制 fcitx 4.2.9.8 与上游行为不一致；空闲 300 秒锁屏叠加 VT switch，使输入框架异常在用户眼里变成「纯黑屏、按 F7 回到锁屏登录界面」，无任何可诊断提示；Xorg 因 Qt `BadWindow` 在 `FreeCursor ← ChangeWindowAttributes` 处直接 signal 6 abort，而非优雅恢复。
3. **fcitx 上游 / GTK3 immodule**：`fcitx --debug` 不覆盖按键/commit 路径，排查者只能依赖闭源 addon 自己打印的引擎日志；immodule 对异步 commit 缺少时序保护，逼得用户自己打 50ms defer 补丁兜底；fcitx5 迁移既没有平滑的词库通路，体验又被用户直接判定「非常不好用」，缺乏回退引导。
4. **搜狗（Linux 版）**：新版细胞词库格式改为只认纯汉字、不带拼音，社区转换器导入后提示成功却词条数为 0；服务进程与 fcitx 生命周期耦合，`pkill sogouImeService` 会连带 fcitx 退出，输入法整体失效。
5. **行业共性**：输入法是中国用户每天高频使用的基础设施，却长期停留在「闭源 + 私有格式 + 无导入导出 + 无同步 + 无有效缺陷反馈闭环」的状态。用户词库是多年积累的个人资产，却被厂商格式绑架；一个可复现的候选竞态，最终不是修 bug，而是「关掉功能」乃至「换引擎、重装词库」。这种把工程成本转嫁给用户的做法，值得所有责任方反思。

**English**

1. **Baidu (closed-source Linux `fcitx-baidupinyin`)**: async cloud-candidate responses rewrite the candidate list without keeping display indices and internal engine indices in sync — a reliably reproducible data race left unfixed for years, whose eventual "solution" is to tell users to turn cloud candidates off. Worse, the settings UI can only *clear* the user dictionary, never import it, and offers no account sync; years of personal vocabulary are held hostage in a private binary format, forcing users to reverse-engineer `libbaiduiptcore.so` just to migrate their own data. Not even the company's own Windows `.bin` export has an official path into the Linux build.
2. **Kylin / UKUI packagers**: the customized `FCITXDIR` triggers a dictionary lookup bug into `libdir/sunpinyin/data`, producing garbled candidates; the patched fcitx 4.2.9.8 diverges from upstream; a 300-second idle lock plus VT switch turns an input-framework fault into a "pure black screen → F7 → lock screen" dead end with zero diagnostics; Xorg aborts with signal 6 on a Qt `BadWindow` (`FreeCursor ← ChangeWindowAttributes`) instead of recovering gracefully.
3. **fcitx upstream / GTK3 immodule**: `fcitx --debug` does not instrument the key/commit path, leaving only the closed-source addon's own engine logs; immodule lacks timing guards for async commits, forcing users to write a 50ms defer patch themselves; the fcitx5 migration offers neither a smooth dictionary path nor acceptable UX (bluntly judged "very unpleasant" by the user), with no fallback guidance.
4. **Sogou (Linux)**: the newer cell-dictionary format accepts bare Hanzi only, without pinyin, so community converters report success while importing 0 entries; its service lifecycle is coupled to fcitx, so `pkill sogouImeService` takes down the entire IME stack.
5. **Industry-wide**: the IME is daily-use infrastructure for Chinese users, yet remains closed-source, proprietary-format, import/export-hostile, sync-less, and devoid of an effective bug-feedback loop. A user dictionary is years of personal data held hostage by vendor formats. A reproducible candidate race was resolved not by fixing the bug, but by disabling the feature — or abandoning the engine and rebuilding the dictionary. Offloading engineering cost onto users deserves scrutiny from every responsible party.

> 完整逐帧日志、补丁、隔离测试台与双语长版复盘见
> [`docs/fcitx-cloud-candidate-race/POSTMORTEM.md`](docs/fcitx-cloud-candidate-race/POSTMORTEM.md)。
> Full frame-by-frame logs, patches, isolated test rig, and extended bilingual postmortem:
> [`docs/fcitx-cloud-candidate-race/POSTMORTEM.md`](docs/fcitx-cloud-candidate-race/POSTMORTEM.md).

---

## fcitx4 小键盘数字不参与选词补丁 / fcitx4 Keypad Digits Bypass Patch

**中文**：针对「验证码类无意义字母数字混合」与 Win10 百度式混输差异，对 `libfcitx-config.so.4.1`
中 `FcitxHotkeyPadToMain` 的跳转表施加 20 字节最小补丁：仅移除 `KP_0..KP_9 → 0..9` 的折算，
使中文输入态下**小键盘数字直接上屏、主键盘数字照常选词**，非数字小键盘键折算与其他模块均不受影响。
已用 `dpkg-divert` 保护并提供回退脚本，经 ctypes、隔离 Xvfb 与真实桌面只读 `XLookupString` 闭环验证。

**English**: To address meaningless alphanumeric captchas and the Win10 Baidu-style mixed-input gap,
a 20-byte minimal patch to the `FcitxHotkeyPadToMain` jump table in `libfcitx-config.so.4.1` removes
only the `KP_0..KP_9 → 0..9` folding, so in Chinese mode **numpad digits commit directly while
main-row digits still select candidates**; non-digit keypad folding and all other modules are untouched.
Protected by `dpkg-divert` with a rollback script, verified via ctypes, isolated Xvfb, and read-only
`XLookupString` on the live desktop.

完整原因、过程、成果与复现脚本见
[`docs/fcitx-keypad-digits-patch/README.md`](docs/fcitx-keypad-digits-patch/README.md)。
Full motivation, process, results, and reproducible scripts:
[`docs/fcitx-keypad-digits-patch/README.md`](docs/fcitx-keypad-digits-patch/README.md).
