```
 ____   _____     _     ____   __  __   _____
|  _ \ | ____|   / \   |  _ \ |  \/  || ____|
| |_) ||  _|    / _ \  | | | || |\/| ||  _|
|  _ < | |___  / ___ \ | |_| || |  | || |___
|_| \_\|_____|/_/   \_\|____/ |_|  |_||_____|
```

# Linux 百度输入法词库导入工具 · Linux Baidu IME Dictionary Importer

**中文** | [English](#english)

把 Windows 版百度输入法积累的用户词库迁移到 Linux 版（银河麒麟 / Deepin / UOS）。
Migrate your Windows Baidu IME user dictionary to the Linux build (Kylin / Deepin / UOS).

## 简介

Linux 版百度输入法（`fcitx-baidupinyin`）的设置界面**只能清空词库、不能导入**，也没有账号同步功能，用户词库是私有二进制格式。本工具逆向引擎 `libbaiduiptcore.so`，调用其内部批量导入接口，实现词库一次性迁移。

The Linux build of Baidu Input Method (`fcitx-baidupinyin`) can only *clear* its user dictionary from the settings UI — there is no import function, no account sync, and the dictionary is stored in a private binary format. This tool reverse-engineers the engine (`libbaiduiptcore.so`) and calls its internal batch-import API to migrate everything in one shot.

## 功能 / Features

| 子命令 | 功能 | Command | Description |
|---|---|---|---|
| `decode` | 解码 Windows 版导出的 `.bin` 词库 | `decode` | Decode Windows-exported `.bin` dictionary |
| `parse-bdict` | 解析 `.bdict` 分类词库 | `parse-bdict` | Parse `.bdict` category dictionaries |
| `import` | 批量导入 Linux 版引擎 | `import` | Batch-import into the Linux engine |
| `count` | 查看当前词库词数 | `count` | Show current word count |

## 环境要求 / Requirements

- Linux 版百度输入法 `fcitx-baidupinyin`（银河麒麟 V10 SP1 实测 / tested on Kylin V10 SP1）
- Python 3.8+，纯标准库，无第三方依赖 / stdlib only, no third-party packages

## 使用 / Usage

### 1. Windows 端导出 / Export on Windows

Windows 版百度输入法：设置 → 词库 → 用户词库导出，得到 `.bin` 文件。
In Windows Baidu IME: Settings → Dictionary → Export user dictionary, producing a `.bin` file.

### 2. 解码 / Decode

```bash
python3 baidu_dict_import.py decode 百度输入法词库导出.bin -o dict.txt
```

### 3.（可选）解析 bdict 分类词库 / Parse bdict dictionaries

```bash
python3 baidu_dict_import.py parse-bdict "dict_file_*.bdict" -o bdict.txt
```

### 4. 导入 / Import

```bash
python3 baidu_dict_import.py import dict.txt
```

工具自动完成：全量备份 → 批量导入 → 落盘 → 重载验证。
The tool automatically backs up the dictionary, batch-imports, saves, and verifies by reloading.

### 5. 重启输入法 / Restart the IME

```bash
pkill -x baidu-qimpanel; sleep 2
/opt/apps/com.baidu.fcitx-baidupinyin/files/bin/baidu-qimpanel &
```

## 实测结果 / Verified Results

| 步骤 / Step | 结果 / Result |
|---|---|
| Windows bin 解码 / Decode | 75947 行全部成功 / all 75,947 lines, 0 failures |
| 主词库导入 / Main import | 74202 条，44 万词/秒 / 74,202 words at ~440k words/s |
| bdict 解析 / bdict parsing | 8 个文件 25029 条全部解出 / 25,029 words from 8 files |
| 最终词库 / Final dictionary | 95307 条，重载+抽查通过 / 95,307 words, reload & spot-check passed |

## 原理 / How It Works

### Windows bin 格式 / Format

百度魔改 base64：64 字符私有映射表 + `MASK 0x2D382324` 异或 + 位旋转。解码算法源自 [imewlconverter issue #204](https://github.com/studyzy/imewlconverter/issues/204) 社区逆向，本工具在 75947 行真实数据上验证 0 失败。

Baidu uses a customized base64: a private 64-character mapping table, XOR with `MASK 0x2D382324`, plus bit rotation. The decoding algorithm comes from the community reverse-engineering in [imewlconverter issue #204](https://github.com/studyzy/imewlconverter/issues/204); verified against 75,947 real lines with zero failures.

### bdict 格式 / Format

```
[从 0x350 起，逐条 / per entry starting at 0x350]:
  py_len   uint32        拼音音节数 / syllable count
  索引对    py_len × 2B   每音节 (声母1B, 韵母1B) / (initial, final) per syllable
  词条      py_len × 2B   UTF-16LE，字数 = 音节数 / word, chars = syllables
```

注意：bdict **没有频度字段**（部分资料把 py_len 高 16 位误读为频度）。
Note: bdict has **no frequency field** (some references misread the high 16 bits of `py_len` as frequency).

### 引擎导入链 / Engine import chain

```c
// libbaiduiptcore.so（符号未剥离，可直接 ctypes 调用 / symbols intact, callable via ctypes）
InputLib* InputLib::create(PlatformEnv*, NetMan*,
                           const char* sys_dict_dir,    // 系统词库目录 / system dict dir
                           const char* user_data_dir);  // 用户数据目录 / user data dir
core = *(InputLib + 8);                                 // s_iptcore
UserDict::userword_import(core + 0x8174, path, core);   // 批量导入 / batch import
ipt_core_save(core);                                    // 落盘 / persist
```

关键点 / Key gotchas（全部实测踩坑得出 / all learned the hard way）：

- `PlatformEnv` / `NetMan` 用 **16 槽全 no-op 假 vtable 桩**即可 / a **16-slot all-noop fake vtable** works
- 第 4 个参数（用户数据目录）**不能为 NULL**，否则 `strlen` 崩溃 / the 4th argument must not be NULL (crashes in `strlen`)
- 两个目录参数**不能传反**，否则引擎会把用户词库当系统词库「迁移」走 / swapping the two directory arguments makes the engine *relocate* your user dictionary
- 导入行格式：`词(拼音|拼音) 频度`，UTF-16LE；**频度为 0 的行会被引擎跳过** / line format is `word(pinyin|pinyin) frequency`, UTF-16LE; **rows with frequency 0 are silently skipped**
- 词与拼音写在同一个括号字段里，引擎的 `dstr_to_zids` 自动提取 / the engine's `dstr_to_zids` extracts both from the parenthesized field

## 风险与免责 / Risks & Disclaimer

本工具直接操作引擎私有数据结构。导入前请确认备份完成（工具默认自动备份）。仅在银河麒麟 V10 SP1 + 百度输入法 1.0.1.0 上验证，其他版本请先小批量测试。请勿用于非法用途。

This tool manipulates private engine data structures. Make sure the automatic backup has completed before importing (it is on by default). Only verified on Kylin V10 SP1 with Baidu IME 1.0.1.0 — test with a small batch on other versions first. Do not use for illegal purposes.

## 致谢 / Acknowledgements

- [imewlconverter](https://github.com/studyzy/imewlconverter)（深蓝词库转换）issue #204 提供的 bin 解码算法 / the bin decoding algorithm from imewlconverter issue #204

## License

MIT
