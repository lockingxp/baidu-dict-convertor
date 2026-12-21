# baidu-linux-dict-import

百度输入法 Linux 版词库导入工具。

把 Windows 版百度输入法积累的用户词库迁移到 Linux 版（银河麒麟 / Deepin / UOS）。
支持解码 Windows 导出的 `.bin` 全量词库、解析 `.bdict` 分类词库，并通过逆向出的
引擎 API 一次性批量导入。

## 背景

Linux 版百度输入法（`fcitx-baidupinyin`）存在三个硬伤：

1. 设置界面（BDIMSettings）的「用户词库」页**只有清空，没有导入**
2. **没有账号同步**功能（Windows 版词库无法通过百度账号云同步过来）
3. 用户词库 `usr3user.bin` 是私有二进制格式，无法直接编辑

本工具通过逆向引擎 `libbaiduiptcore.so`，找到其内部批量导入接口，绕过以上限制。

## 功能

| 子命令 | 功能 |
|---|---|
| `decode` | 解码 Windows 版百度输入法导出的用户词库 `.bin` → 明文 |
| `parse-bdict` | 解析百度 `.bdict` 分类词库（8 个文件 25029 条实测全部解出） |
| `import` | 批量导入词库到 Linux 版引擎（自动备份 → 导入 → 落盘 → 重载验证） |
| `count` | 查看当前用户词库词数 |

## 环境要求

- Linux 版百度输入法（`fcitx-baidupinyin`，银河麒麟 V10 SP1 实测）
- Python 3.8+（纯标准库，无第三方依赖）

## 使用

### 1. 导出 Windows 词库

在 Windows 版百度输入法：设置 → 词库 → 用户词库导出，得到 `.bin` 文件。

### 2. 解码

```bash
python3 baidu_dict_import.py decode 百度输入法词库导出.bin -o dict.txt
```

### 3.（可选）解析 bdict 分类词库

```bash
python3 baidu_dict_import.py parse-bdict "dict_file_*.bdict" -o bdict.txt
```

### 4. 导入

```bash
python3 baidu_dict_import.py import dict.txt
```

工具会自动：

1. 全量备份 `~/.config/BaiduPY.user/` → `BaiduPY.user.backup-<时间戳>/`
2. 调用引擎批量导入（7.4 万条约 0.2 秒）
3. 落盘并重新加载验证

### 5. 重启输入法

```bash
pkill -x baidu-qimpanel; sleep 2
/opt/apps/com.baidu.fcitx-baidupinyin/files/bin/baidu-qimpanel &
```

## 实测结果

| 步骤 | 结果 |
|---|---|
| Windows bin 解码 | 75947 行全部成功（0 失败） |
| 主词库导入 | 74202 条，44 万词/秒 |
| 8 个 bdict 解析 | 25029 条全部解出 |
| 最终词库 | 95307 条，重载验证 + 逐词抽查通过 |

## 原理

### Windows bin 格式

百度魔改 base64：64 字符私有映射表 + `MASK 0x2D382324` 异或 + 位旋转。
解码算法源自 [imewlconverter issue #204](https://github.com/studyzy/imewlconverter/issues/204)
社区逆向，本工具在 75947 行真实数据上验证 0 失败。

### bdict 格式

```
[0x350 起，逐条]:
  py_len   uint32          拼音音节数
  索引对    py_len × 2B     每音节 (声母1B, 韵母1B)，查百度私有拼音表
  词条      py_len × 2B     UTF-16LE，字数 = 音节数
```

注意 bdict **没有频度字段**（某些资料把 py_len 高 16 位误读为频度）。

### 引擎导入链

```c
// libbaiduiptcore.so（符号未剥离，直接 ctypes 调用）
InputLib* InputLib::create(PlatformEnv*, NetMan*,
                           const char* sys_dict_dir,    // 系统词库目录
                           const char* user_data_dir);  // 用户数据目录
core = *(InputLib + 8);                                 // s_iptcore
UserDict::userword_import(core + 0x8174, path, core);   // 批量导入
ipt_core_save(core);                                    // 落盘
```

关键点：

- `PlatformEnv` / `NetMan` 用 **16 槽全 no-op 假 vtable 桩**即可（引擎不调用其虚方法）
- 第 4 个参数（用户数据目录）**不能为 NULL**，否则 `strlen` 崩溃
- 两个目录参数**不能传反**，否则引擎会把用户词库当系统词库「迁移」走
- 导入行格式：`词(拼音|拼音) 频度`，UTF-16LE 编码；**频度为 0 的行会被引擎跳过**
- 词与拼音写在同一个括号字段里，引擎的 `dstr_to_zids` 自动提取

## 风险与免责

- 本工具直接操作引擎私有数据结构，**请在导入前确认备份完成**（工具默认自动备份）
- 仅在本人设备上验证过银河麒麟 V10 SP1 + 百度输入法 1.0.1.0，其他版本请先小批量测试
- 请勿用于非法用途

## 致谢

- [imewlconverter](https://github.com/studyzy/imewlconverter)（深蓝词库转换）issue #204 提供的 bin 解码算法

## License

MIT
