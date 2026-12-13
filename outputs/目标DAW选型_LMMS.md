# 目标 DAW 选型：首版采用 LMMS

> 决策状态：通过 · 2026-12-13。实现范围以 `编曲软件控制插件_开发计划_v1.md` 中的 v1.1 执行版为准。

## 为什么选 LMMS

首版要验证的是：**把乐手的编曲想法变成能继续修改的工程，并由真正的 DAW 导出可试听的 WAV**。LMMS 是面向作曲和节奏编排的开源 DAW，在 Windows 上提供稳定版下载。它有文本工程 `.mmp` 和明确的 `render` 命令；这条路径不需要截图点按钮、安装 DAW 内部脚本或依赖付费软件。普及度看上手门槛和用户使用场景，不采用未经核实的下载排名。

| 候选 | 本轮决策 |
|---|---|
| **LMMS** | **采用**。用内置音色和钢琴卷帘交付编曲草稿；工程与渲染可以拆开独立验证。 |
| **Ardour** | 暂缓。其 [官方源码文档](https://community.ardour.org/files/doxygen/index.html) 确实列有命令行导出工具；并非无法无头导出。本轮不再增加一套工程适配，也未测试其 Windows 发行包。 |
| **REAPER** | 暂缓。脚本控制丰富，但不是开源软件。若以后优先做实时操控、且允许非开源后端，再重新评估。 |
| **MuseScore** | 不作为首版 DAW。若将来恢复制谱路线，可另做谱面交付适配。 |

## 首版控制方式

1. Agent 组织速度、轨道和音符，提交结构化 Session v1。
2. 本机连接器以新的工程 ID 生成 `.mmp`，然后读回 BPM、轨数、片段与小节数。不覆盖旧项目，不导入用户已有工程。
3. 用户要音频时，由真实 LMMS 1.2.2 渲染，验证后交付 WAV。缺 LMMS 时只交付工程，不改用自制音频来充当渲染结果。

这里的“控制”是**工程写入与导出**，不是在线操作当前 LMMS 窗口。实时播放控制、读未保存状态、任意插件参数、分轨导出、扒谱和 GP5 均不在首版范围。

## 已核实的工程格式

| 项目 | LMMS 1.2.2 约定 |
|---|---|
| 文件格式与软件版本 | `<lmms-project version="1.0" creator="LMMS" creatorversion="1.2.2" type="song">`；两个版本字段不能混用 |
| 速度、拍号、主音量 | `<head>` 属性 `bpm`、`timesig_numerator`、`timesig_denominator`、`mastervol` |
| 轨道与片段 | `song/trackcontainer/track`；乐器轨 `type="0"`，`instrumenttrack` 与 `pattern` 是同级子节点；用正时值音符生成旋律 pattern，底鼓同样可写在乐器轨 |
| 位置与音高 | 4/4 每小节 192 tick。工程 XML 的 `key` 从 C0 开始：标准 MIDI 60 写 `key="48"`，69 写 `key="57"` |
| 渲染 | `lmms -c lmmsrc.xml render song.mmp -o mix.wav -f wav -s 44100 -x 1`；普通整曲导出包含额外一个尾部小节 |

以上核查来自 [1.2.2 官方发布](https://github.com/LMMS/lmms/releases/tag/v1.2.2)、[随包工程模板](https://github.com/LMMS/lmms/blob/v1.2.2/data/projects/templates/default.mpt)、[Pattern 源码](https://github.com/LMMS/lmms/blob/v1.2.2/src/tracks/Pattern.cpp)、[Note 源码](https://github.com/LMMS/lmms/blob/v1.2.2/include/Note.h) 与 [CLI 源码](https://github.com/LMMS/lmms/blob/v1.2.2/src/core/main.cpp)。随包模板由 1.2.0 保存，用于交叉核对结构；不代替 1.2.2 二进制测试。

## 开工结果与下一关

- `daw-copilot/` 已具备 `arrange` 技能、本机连接器和工程生成工具。它通过 WorkBuddy 清单校验，本地测试验证了握手、创建、回读和拒绝覆盖。
- 已生成两份四轨工程：`outputs/LMMS_M0/night-pulse/`（128 BPM、8 小节）和 `outputs/LMMS_M0/slow-burn/`（96 BPM、16 小节）。
- 官方 Windows LMMS 1.2.2 已成功渲染这两份工程，分别为 16.869 秒和 42.498 秒；RMS、采样峰值和独奏 A4 音高通过验收。实际 WorkBuddy 客户端对话及 LMMS 界面编辑性仍待 M1 确认。
