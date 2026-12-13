# daw-copilot · LMMS 编曲助手

用 WorkBuddy 让 Agent 直接产出**可继续编辑的 LMMS 工程**，并由本机 LMMS 导出试听 WAV。

不是"生成一段音频"，也不是"模拟点击界面"：Agent 把编曲意图写成结构化 Session，本机连接器生成 LMMS 原生 `.mmp`，再用官方 CLI 渲染。工程可以在 LMMS 里继续改。

```
自然语言 → arrange 技能 → Session v1 → 本机连接器 → 新 .mmp → LMMS CLI → WAV
```

## 状态

| 项 | 状态 |
|---|---|
| 目标软件 | Windows 64 位 + LMMS 1.2.2 |
| 真实渲染 | ✅ 两份四轨样例由官方 LMMS 1.2.2 导出，时长/RMS/削波/音高全部通过 |
| 自动测试 | 16 项通过（含真机渲染与连接器 stdio 全链路） |
| WorkBuddy 客户端 | ⚠️ 尚未在客户端完成一次自然语言验收 |

已实测（`outputs/LMMS_M0/`，WAV 未入库）：

| 样例 | 编曲 | 时长（含 LMMS 尾部小节） | RMS | 采样峰值 |
|---|---|---:|---:|---:|
| `night-pulse` | 128 BPM / 8 小节 / 4 轨电子 | 16.869 s | −20.68 dBFS | −7.43 dBFS |
| `slow-burn` | 96 BPM / 16 小节 / 4 轨乐队 | 42.498 s | −19.80 dBFS | −7.91 dBFS |
| `lo-fi-draft` | 84 BPM / 12 小节 / 4 轨 lo-fi | 37.140 s | −21.36 dBFS | −9.36 dBFS |

`lo-fi-draft` 不是预设样例：它是按一句新需求（84 BPM、12 小节、A 小调、四轨、后半段进主旋律）现场写出的编配，经**已安装的**连接器走完「环境检测 → 新建 → 回读 → 渲染」，可以当作端到端证据。复现：

```bash
python tools/e2e_local.py --root outputs/LMMS_M0 \
    --session outputs/LMMS_M0/lo-fi-draft.session.json \
    --lmms <lmms.exe> --project-id check-01
```

失败路径也在同一份安装上验过：手改工程 → `PROJECT_CHANGED` 且不产出 WAV；`../escape` → `INVALID_ARGUMENT`；不存在的 ID → `PROJECT_NOT_FOUND`。

独奏 A4 在一秒窗内零交叉计数约 439 Hz（验收区间 440 ± 2 Hz）。

## 能力边界

- **能**：4/4、60–200 BPM、1–16 小节、最多 8 轨；内置音色 `lead` `pad` `bass` `kick` `sine`；每轨一个可在 Piano Roll 编辑的片段；整曲 44.1 kHz / 16 bit / 立体声 WAV。
- **不能**：实时控制已打开的 LMMS、读取未保存状态、走带控制、分轨渲染、第三方插件或采样、扒谱、GP5 导出。

音频指标通过不等于音质通过：内置合成器决定了这是**编曲草稿**，不是成品混音。

## 安装

需要 Python 3.11+（`python` 可直接调用）与官方 [LMMS 1.2.2](https://lmms.io/download)。

```bash
python -B install_daw_copilot.py                     # 只预览，不写文件
python -B install_daw_copilot.py --apply \
    --tools-dir "<WorkBuddy>/resources/.../skills/plugin-creator/scripts"
```

`--apply` 才会写入本地插件市场：先在工作区内校验，再复制成带版本号的独立副本（不删除旧版），最后用 WorkBuddy 自带的 `register_plugin.py` 登记。装完重启客户端，启用并信任 `daw-bridge`——它只在本机跑，不需要账号或密钥。

客户端不会自动扫描市场目录：按官方文档，在插件页点 **+** 添加插件市场地址。

LMMS 装在非默认位置时，在插件数据目录放一个 `config.json`：

```json
{"lmms": "D:/Apps/LMMS/lmms.exe"}
```

查找顺序：`--lmms` → `DAW_COPILOT_LMMS` → 插件数据 `config.json` → `PATH` → `%ProgramFiles%\LMMS` → `%LOCALAPPDATA%\Programs\LMMS`。只接受绝对路径且文件名必须是 `lmms.exe`。

## 命令行

```bash
root="$(pwd -W)/local-projects"
python -I -B server/bridge.py --root "$root" demo night-pulse
python -I -B server/bridge.py --root "$root" demo slow-burn --style rock
python -I -B server/bridge.py --root "$root" inspect night-pulse
python -I -B server/bridge.py --root "$root" doctor
python -I -B server/bridge.py --root "$root" render night-pulse
python -B -m unittest discover -s tests -v
```

非默认安装位置时，在子命令之前加 `--lmms <绝对路径>`。设置 `DAW_REAL_LMMS` 后，真机测试会渲染两份样例并核对 A4。

## Session v1

标准 MIDI 音高（C4=60、A4=69），每四分音符 48 tick、4/4 每小节 192 tick，音符位置从工程起点计，最后一小节必须至少有一个音符。

```json
{
  "title": "One-bar sketch",
  "bpm": 120,
  "bars": 1,
  "tracks": [
    {"name": "Lead", "instrument": "sine",
     "notes": [{"tick": 0, "duration": 192, "midi": 69, "velocity": 95}]}
  ]
}
```

写进 `.mmp` 时，音高按 LMMS 的 C0=0 约定减 12（MIDI 60 → `key="48"`）；工程头 `version="1.0"` 与 `creatorversion="1.2.2"` 是两个不同的版本字段。

## 安全设计

- 只写新 ID 的工程，**绝不覆盖**已有工程或 WAV；修订另建 ID。
- 渲染前用摘要比对：手改过的工程拒绝渲染，请在 LMMS 里直接导出。
- 拒绝符号链接/目录联接、非项目路径、`CON`/`COM1` 之类保留名。
- 连接器只接受结构化参数，不接收 Agent 传来的可执行文件路径、命令或外部采样路径。
- 渲染在专用临时目录中进行，配置与工作目录都指向该目录，结束后清理。

## 结构

```
daw-copilot/
├── .codebuddy-plugin/plugin.json      清单
├── mcp.json                           本机 stdio 连接器
├── skills/arrange/                    编曲技能 + references/arrangement-cookbook.md
├── server/                            bridge.py / lmms_project.py / lmms_render.py / demo.py
├── tests/test_lmms.py                 16 项测试
└── install_daw_copilot.py             安装与登记
outputs/
├── 编曲软件控制插件_开发计划_v1.md      里程碑与验收
├── 目标DAW选型_LMMS.md                 选型取舍
└── LMMS_M0/                           实测工程（WAV 未入库）
tools/e2e_local.py                     端到端检查：已安装连接器 → 真实 LMMS
```

## 后续

M1 客户端对话验收 → M2 段落与多片段 → M3 分发验证。设计取舍见 `outputs/` 下的两份文档。

## 许可证

[MIT](LICENSE)。LMMS 本身是 GPL-2.0-or-later；本项目不链接其代码，只生成工程文件并调用它的命令行，因此可以选择自己的许可证。
