# LMMS 编曲助手 · 初版

面向 WorkBuddy：让 Agent 根据编曲结构生成可编辑的 LMMS `.mmp`，并用已安装的 LMMS 渲染 WAV。包含 `arrange` 技能和本机 `daw-bridge` 连接器。图标可替换。无账号、无 API 密钥、不发送工程到外部服务。

## 安装到 WorkBuddy

运行 `python -B install_daw_copilot.py` **仅预览，不写入**。确需写入时，显式加 `--apply`，通过 `--tools-dir` 传入你本机 WorkBuddy 自带 `plugin-creator` 的 `scripts` 绝对路径（目录必须包含 `validate_plugin.py` 和 `register_plugin.py`）。可用 `--config-root` 指定工作区内的配置根目录做隔离演练。

实际注册在配置根目录（`WORKBUDDY_CONFIG_DIR`，未设置时为 `%USERPROFILE%\.workbuddy`）的本地市场中保留独立版本副本，不删除或覆盖旧版。注册只更新市场清单，不等于客户端已发现或授权；需要在客户端确认插件可见并启用本机连接器。不要用旧 beta.1 / beta.2 的卸载脚本。

## 开发环境与试跑

- Python 3.11+，能用 `python` 启动；项目生成无第三方 Python 依赖。渲染针对 Windows + [官方 LMMS 1.2.2](https://lmms.io/download)；软件不由插件安装。WorkBuddy 连接器把工程写在插件数据目录的 `projects` 下，不写安装目录。
- 命令行示例在 `daw-copilot` 目录内执行（Git Bash 用 `$(pwd -W)` 取得 Windows 格式绝对路径；PowerShell 用 `$PWD.Path`）。输出请指向新的专用目录。

```bash
root="$(pwd -W)/local-projects"
python -I -B server/bridge.py --root "$root" demo night-pulse
python -I -B server/bridge.py --root "$root" demo slow-burn --style rock
python -I -B server/bridge.py --root "$root" inspect night-pulse
python -I -B server/bridge.py --root "$root" doctor
python -I -B server/bridge.py --root "$root" render night-pulse
python -B -m unittest discover -s tests -v
```

两个样例：`pulse` 是 8 小节电子（半拍主歌转四踩副歌），`rock` 是 16 小节乐队草稿（第 5 小节首次出现主旋律，第 9 小节进入更密的副歌）。编曲写法速查见 `skills/arrange/references/arrangement-cookbook.md`。

非标准路径安装时，可在命令的子命令之前添加 `--lmms` 和可信的 `lmms.exe` 绝对路径。客户端里没法加参数，所以改为在插件数据目录写一个 `config.json`：

```json
{"lmms": "D:/Apps/LMMS/lmms.exe"}
```

查找顺序是：`--lmms` 参数 → 环境变量 `DAW_COPILOT_LMMS` → 插件数据目录的 `config.json` → `PATH` → `%ProgramFiles%\LMMS` 与 `%LOCALAPPDATA%\Programs\LMMS`。只接受绝对路径且文件名必须是 `lmms.exe`。

没有 LMMS 时仍可生成或查看 `.mmp`。可把生成的 `.mmp` 在 LMMS 中手动打开并另存；用户手改后的工程需要在 LMMS 中直接导出，原型不会渲染修改过的文件。

设置 `DAW_REAL_LMMS` 为可信 `lmms.exe` 的绝对路径后再运行测试，可启用非模拟测试：用 LMMS 渲染四轨样例，并核对独奏 A4 的基频约为 440 Hz。

## Session v1

既支持脚本 `create <project_id> <session.json>`，也支持 Agent 的 `lmms_create_project`。ID 必须是新的小写 ASCII 标识符，例如 `demo-01`。输入采用标准 MIDI 音高，C4=60、A4=69。每拍 48 tick、每小节 192 tick，音符位置从工程起点计；最后一小节需要至少有一个音符。示例：

```json
{
  "title": "One-bar sketch",
  "bpm": 120,
  "bars": 1,
  "tracks": [{"name":"Lead","instrument":"sine","notes":[{"tick":0,"duration":192,"midi":69,"velocity":95}]}]
}
```

| 能力 | 范围 |
|---|---|
| 工程 | 1–16 小节、4/4、60–200 BPM、最多 8 轨，每轨一个可在 Piano Roll 编辑的旋律片段 |
| 音色 | `lead`、`pad`、`bass`、`kick`、`sine`，不依赖外部采样或第三方插件 |
| 导出 | 新建 44.1 kHz、16 bit、立体声 PCM WAV；LMMS 普通导出有一个尾部小节 |
| 边界 | 不覆盖、不原地改存量工程、不控制实时走带、不读取未保存窗口，不做分轨渲染/扒谱/GP5 |

工程旁的 `session.json` 是原型的结构化会话记录及校验摘要；不是 LMMS 所需文件。开发包通过 WorkBuddy 清单静态校验，并做过隔离注册演练；真实 LMMS 渲染与客户端 GUI 验收以 `outputs/编曲软件控制插件_开发计划_v1.md` 的进度记录为准。
