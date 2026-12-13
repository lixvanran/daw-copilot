# 乐手扒谱 Agent 插件 · 开发计划 v0.2

> ⚠️ **目标已调整**：本文档的「扒谱」部分已降级为 `编曲软件控制插件（daw-copilot）` 的输入适配器之一。
> 当前主计划见 **`编曲软件控制插件_开发计划_v1.md`**。本文档保留作为算法层与渲染层的技术底稿。

> 目标：给 Agent 装上「耳朵」和「手」。用户丢一段音频（文件 / 链接 / 录音），Agent 产出可直接进 Guitar Pro 编辑的 GTP 谱、可播放的分轨音频、以及一份结构化的谱面 JSON。
>
> **v0.2 变更**：新增第七章「渲染后端与 DAW 集成」，把「用 SF2 音源糊一版试听」升级为「用 DAW 级音色与效果链出 demo」。总工期 14 周 → 18 周。

---

## 一、产品定位

### 1.1 一句话
**音频进，谱子出，还能听。**

### 1.2 用户真实场景（按优先级）

| 优先级 | 场景 | 用户诉求 | 交付物 |
|---|---|---|---|
| P0 | 想弹一首喜欢的歌，找不到靠谱的谱 | 主音吉他 / 节奏吉他谱 | .gp5 + 试听 |
| P0 | 乐队排练要分轨伴奏 | 去掉吉他的伴奏轨 | 分轨 WAV/MP3 |
| P1 | 想练 solo，原速跟不上 | 变速不变调 + 循环 | 60/70/80/90% 练习版 |
| P1 | 贝斯手 / 鼓手要自己的谱 | 贝斯谱、鼓节奏谱 | .gp5 多轨 |
| P1 | 想听「这首我扒的谱大概是什么效果」 | demo 级音质，不是 MIDI 塑料味 | 混音 WAV + 工程文件 |
| P2 | 已有谱想改调 / 改编 | 移调、换调弦、简化指法 | 新 .gp5 |
| P2 | 教学 / 内容创作 | 谱 + 演示音频 + 分段 | 打包 zip |

### 1.3 明确不做（v1 边界）

- ❌ 密集复调钢琴的精确转谱（当前模型准确率不足）
- ❌ 鼓的左右手手法标注（只出节奏谱）
- ❌ 用 GUI 自动化去「点击操作」DAW（详见第七章，这是个坑）
- ❌ 曲库 / 版权内容分发（只处理用户提供的音频）
- ❌ 实时扒谱（v1 走异步任务）

---

## 二、技术选型

| 环节 | 选型 | 理由 | 风险 |
|---|---|---|---|
| 音源分离 | **Demucs `htdemucs_6s`** | 6 轨：vocals/drums/bass/piano/guitar/other，吉他单独成轨是关键 | guitar 轨常混入钢琴/合成器，需二次过滤 |
| 节拍 / 拍号 | **BeatNet** 或 **madmom** → 小节网格 DP 对齐 | downbeat 检测比纯 librosa 稳 | 变速曲、自由节奏段落会崩 |
| 多音转录（主） | **YourMT3+** | 多乐器同时转，减少 instrument leakage | 显存要求高（≥8G） |
| 单音转录（辅） | **basic-pitch** | 轻量、CPU 可跑、单音线条准 | 和弦会糊成一团 |
| 钢琴 | **Transkun / Aria-AMT** | 专用模型，比通用模型准一档 | 只做 P2，v1 可选挂载 |
| 鼓 | **ADTOF** / omnizart-drums | 鼓专用，直接出 GM 打击乐 MIDI | GM → GP 打击乐映射要校准 |
| 和弦识别 | **madmom CNNChord** / autochord | 24 类 + bass 音，够用 | 转位、挂留和弦易错 |
| 指法编排 | **自研 DP / beam search** | 市面无可用库，这是核心壁垒 | 可弹性主观，需人工评测集 |
| GTP 序列化 | **PyGuitarPro**（GP3/4/5 写） | 纯 Python，GP5 兼容性最好 | 不支持写 GPX/GP7 |
| GP7 / MusicXML / 渲染 | **alphaTab** | 读 GP3–GP8 + MusicXML，导出 .gp / MIDI / WAV | MPL-2.0，商用需核实条款 |
| 交换格式 | **MusicXML**（带 `<technical><string><fret>`） | 事实标准 | tab 信息在部分软件会丢 |
| 采样器（v0.2 新增） | **sfizz**（SFZ）+ **DrumGizmo** | 命令行可无头渲染，音色远胜 GM | SFZ 库需挑授权 |
| 效果链（v0.2 新增） | **Spotify Pedalboard** | Python 内加载 VST3 离线渲染 | Linux 容器内 VST3 兼容性需实测 |
| 变速（v0.2 新增） | **Rubber Band** | 变速不变调质量最好 | — |
| 快速试听（v0.2 新增） | **MuseScore 4 CLI** | 直接读 .gp5 出 mp3，秒级 | MuseScore 4 音频导出的 CLI 参数需实测 |
| 服务框架 | FastAPI + RQ/Celery + Redis | 异步任务、进度回传、结果缓存 | — |

> ⚠️ 待办：逐一核实 PyGuitarPro / alphaTab / Demucs / YourMT3+ / sfizz / Pedalboard 的 License 与商用限制，写进 `LICENSES.md`。

---

## 三、系统架构

### 3.1 四层结构

```
┌─ L1 接口层 ─────────────────────────────────────────┐
│  MCP Tools  │  Skill（流程编排）  │  Web 预览编辑器   │
└─────────────────────────────────────────────────────┘
┌─ L2 编排层 ─────────────────────────────────────────┐
│  Pipeline DAG · 任务队列 · 内容寻址缓存 · 进度事件     │
└─────────────────────────────────────────────────────┘
┌─ L3 算法层 ─────────────────────────────────────────┐
│ 分离 → 节拍 → 转录 → 和弦 → 结构 → 指法编排           │
└─────────────────────────────────────────────────────┘
┌─ L4 输出层 ─────────────────────────────────────────┐
│ GTP 谱 │ MusicXML │ 渲染音频 │ 分轨 │ 工程文件         │
└─────────────────────────────────────────────────────┘
```

### 3.2 主流水线

```
audio ──▶ [probe] ──▶ [separate] ──▶ stems
                                      │
                    ┌─────────────────┼─────────────────┐
                    ▼                 ▼                 ▼
              [beat/downbeat]    [transcribe]      [chord]
                    │                 │                 │
                    └────────┬────────┘                 │
                             ▼                          │
                      [quantize/align] ◀────────────────┘
                             ▼
                        [structure]  (intro/verse/chorus/solo)
                             ▼
                        [fingering]  ← tuning / capo / hand_span
                             ▼
                         ScoreIR
                             ▼
        ┌────────────┬───────┴────────┬──────────────┐
        ▼            ▼                ▼              ▼
     .gp3/4/5      .gp7          MusicXML      render/ (见第七章)
   (PyGuitarPro)  (alphaTab)                  音频 · 分轨 · 工程
```

**每级产物落盘 + 内容寻址缓存**（key = 输入 hash + 参数 hash），改指法不用重跑分离。

### 3.3 插件形态（三层，缺一不可）

1. **MCP Server（能力层）** — 无状态工具，只做「输入 → 文件/JSON」。
2. **Skill（流程层）** — 一份 `SKILL.md`：什么话术调哪个工具、参数默认值、什么时候必须追问（调弦？变调夹？要几轨？要什么音色风格？）、出错怎么降级。
3. **Expert（人格层，可选）** — 「扒谱师」角色包：先问风格和用途，再决定编配密度；交付时说明「哪几处置信度低」。

---

## 四、核心数据模型 ScoreIR

所有算法只跟 ScoreIR 打交道，序列化器只认 ScoreIR。**这是整个项目的解耦点**，第一天就要定死。

```json
{
  "version": "1.0",
  "meta": {
    "title": "untitled",
    "source": { "audio_uri": "s3://...", "sha256": "...", "duration_sec": 213.4 },
    "bpm": 128, "bpm_map": [[0, 128], [48.2, 126]],
    "time_signature": [4, 4], "key": "E minor",
    "confidence": { "beat": 0.93, "pitch": 0.81, "chord": 0.74 }
  },
  "tracks": [
    {
      "id": "gtr_lead", "name": "Lead Guitar", "role": "lead",
      "instrument": { "kind": "distorted_guitar", "gm_program": 30 },
      "tuning": [64, 59, 55, 50, 45, 40],
      "capo": 0,
      "measures": [
        {
          "index": 0, "start_tick": 0, "time_signature": [4, 4], "tempo": 128,
          "voices": [
            { "id": 0, "notes": [
              { "start": 0, "dur": 480, "pitch": 64,
                "string": 1, "fret": 0, "vel": 92,
                "tech": ["hammer_on"], "tie": false,
                "conf": 0.91, "src": "yourmt3" }
            ]}
          ],
          "chords": [{ "start": 0, "dur": 1920, "symbol": "Em",
                       "root": 4, "quality": "min", "bass": 4, "conf": 0.88 }]
        }
      ]
    }
  ],
  "sections": [{ "name": "verse", "start_measure": 4, "end_measure": 11 }],
  "issues": [
    { "level": "warn", "track": "gtr_lead", "measure": 17,
      "msg": "第 17 小节检测到 7 个音同时发声，可能为双轨叠加" }
  ]
}
```

**约定**
- `tick` 用 PPQ=960，全曲绝对 tick。
- `string` 1 = 最细弦（高音 E），与 GP 一致。
- `conf` 逐音符置信度 —— 前端用它做「可疑音高亮」，这是产品体验的关键差异点。
- `issues` 让 Agent 有话可说，而不是干巴巴丢个文件。

---

## 五、MCP 工具契约

| 工具 | 输入 | 输出 | 说明 |
|---|---|---|---|
| `audio.ingest` | `uri` \| `file` \| `url` | `asset_id, duration, sr` | 支持本地/直链/B站/YouTube（yt-dlp，需合规提示） |
| `transcribe.start` | `asset_id, stems[], quality` | `job_id` | `quality: fast\|balanced\|best` |
| `transcribe.status` | `job_id` | `state, progress, stage, eta` | 长轮询 |
| `score.get` | `job_id` | `ScoreIR` | 完整谱面 |
| `score.patch` | `job_id, ops[]` | `ScoreIR` | 移调、删轨、改调弦、合并小节 |
| `tab.arrange` | `job_id, track_id, tuning, capo, hand_span, style` | `ScoreIR` | 重算指法；`style: economy\|comfort\|open_chord` |
| `export.guitarpro` | `job_id, format: gp3\|gp4\|gp5\|gp7` | `file_uri` | gp5 为默认 |
| `render.preview` | `job_id, from_sec, dur_sec` | `file_uri` | 30 秒片段，MuseScore 后端，秒级 |
| `render.full` | `job_id, preset_id` | `job_id` | 全曲渲染，走第七章渲染图 |
| `render.preset` | `list` \| `preset_id` | `preset_json` | 风格预设：clean/crunch/metal/acoustic/funk |
| `render.stems` | `job_id, preset_id, tracks[]` | `zip_uri` | 分轨 WAV（含效果处理） |
| `project.export` | `job_id, format: rpp\|ardour` | `file_uri` | 交给用户自己的 DAW |
| `practice.pack` | `job_id, speeds[], loop_sections[]` | `zip_uri` | 谱 + 分轨 + 多速音频 |
| `preview.url` | `job_id` | `https://...` | alphaTab 网页预览，可拖拽改指法 |

**设计原则**
- 所有工具**幂等**，同样参数重复调用直接命中缓存。
- 长任务一律 `job_id` 异步，绝不阻塞 Agent 对话。
- 出错返回结构化 `error.code`（`NO_PITCH_DETECTED` / `UNSUPPORTED_TIME_SIG` / `GPU_OOM` / `SFZ_NOT_FOUND`），Skill 里写好每种 code 的降级话术。

---

## 六、指法编排引擎（核心壁垒）

同一段 MIDI，指法不同，可弹性天差地别。

### 6.1 算法
**动态规划 / beam search over fretboard positions**

- 状态：`(note_index, string, fret, hand_position)`
- 转移代价：
  - 把位移动距离 `w1 · |Δposition|`
  - 手指跨度超限惩罚 `w2 · max(0, span - hand_span)`
  - 跨弦跳跃 `w3 · |Δstring|`
  - 空弦奖励 `-w4`
  - 同音多位置时偏好低把位 `w5 · position`
  - 连续同弦滑音/锤勾可行性 `-w6`
- 剪枝：每步保留 top-K（K=8）；整曲按乐句分段后再拼接，避免 O(n²) 爆炸。

### 6.2 约束接口
```python
@dataclass
class FingeringConstraints:
    tuning: list[int]          # MIDI, 低→高
    capo: int = 0
    hand_span: int = 4         # 品
    max_position: int = 12
    prefer_open_strings: bool = True
    avoid_strings: list[int] = []
    style: Literal["economy", "comfort", "open_chord"] = "comfort"
```

### 6.3 可弹性度量
- 平均把位移动次数 / 小节
- 超跨度音程占比
- 单弦连续音占比
- 不可弹组合数（同弦同品冲突、跨度 > 6 品）→ 必须为 0

---

## 七、渲染后端与 DAW 集成

### 7.1 先说结论：不要用 GUI 自动化操作 DAW

想「让 Agent 操作编曲软件」，最直觉的做法是 pyautogui / 截图点击。**这条路会死**：DAW 版本一升级坐标全变、无法并行、状态不可观测、单曲成本高十倍、失败无法重试。

正确的问题不是「怎么点 DAW」，而是「**DAW 到底给了我们什么，能不能拆出来单独用**」。

### 7.2 Ardour 的实测结论（能省你两周）

Ardour 是开源 DAW 里脚本能力最强的（Lua API + OSC + XML 工程文件），但查完官方手册后必须泼冷水：

| 需求 | Ardour 支持情况 |
|---|---|
| Lua 建轨 | ⚠️ 仅 Editor（GUI）上下文；实时上下文**明确禁止**建轨 |
| Lua 导入音频 | ⚠️ 同上，依赖 Editor 对象 |
| Lua 写自动化 | ❌ 官方列为「未来计划」 |
| 无 GUI 批处理 | ⚠️ 有 `luasession` 命令行工具，但**只暴露 `load_session` / `close_session` 两个函数** |
| 无 GUI 导出 | ❌ 未提供。官方原话：「绝大部分复杂功能由 Editor UI 提供」 |

**结论：Ardour 不能做无头渲染后端。** 它能做的是「人接手编辑」的终点——我们生成 `.ardour` 工程，用户打开继续改。OSC 也只适合推子/走带，不适合建工程。

（REAPER 的 ReaScript + `-renderproject` 确实能无头渲染，工程文件 `.rpp` 还是纯文本、LLM 直接可写——但它不开源，且 $60/席。作为备选记在这里。）

### 7.3 三条路线

| 路线 | 做法 | 可自动化 | 音质上限 | 定位 |
|---|---|---|---|---|
| **A 工程交接** | 生成 `.rpp` / `.ardour` / `.mmpz`，人打开自己渲染 | ❌ | 取决于用户音源 | 交付「可继续编辑的工程」 |
| **B 现成 CLI** | MuseScore CLI / `lmms render` / `reaper -renderproject` | ✅ | 中 | 快速试听、格式校验 |
| **C 自建渲染图** | sfizz(SFZ) + Pedalboard(VST3) + Rubber Band | ✅ | 高 | **主渲染路径** |

### 7.4 推荐：C 为主，B 兜底，A 交付

**C 路线 = 把 DAW 拆成零件，用 Python 编排。** 这是整个 v0.2 的核心思路：

```
MIDI 分轨（来自 ScoreIR）
   │
   ├─▶ 音源轨   sfizz_render（SFZ 采样）
   │             · 电吉他：清音 / crunch / 高增益 三套 SFZ
   │             · 贝斯：指弹 / 拨片
   │             · 钢琴：Salamander Grand
   │             · 鼓：DrumGizmo（多麦克风采样，远胜 GM 鼓）
   │
   ├─▶ 插入效果 Pedalboard（Python 内加载 VST3，离线）
   │             噪声门 → 过载/箱模 → EQ → 压缩 → 延迟 → 混响
   │
   ├─▶ 混音总线 numpy（pan law + 增益求和）
   │
   ├─▶ 母带     Pedalboard：EQ → 总线压缩 → 限幅（true peak < -1 dBTP）
   │
   └─▶ 变速     Rubber Band（练习版，50%–120% 音高不变）
```

**为什么这条路比接 DAW 强**

| 维度 | 接 DAW（GUI 自动化） | 自建渲染图 |
|---|---|---|
| 无头运行 | ❌ 需虚拟显示 | ✅ Docker 内直接跑 |
| 并行 | ❌ 单实例 | ✅ 多进程 |
| 可复现 | ❌ 依赖版本/界面 | ✅ 参数全记录 |
| 增量渲染 | ❌ 整曲重跑 | ✅ 只重渲改动的轨 |
| 可解释性 | ❌ 黑盒 | ✅ 每个节点参数可查 |
| Agent 可控 | ⚠️ 靠点击 | ✅ 靠 JSON preset |

**B 路线兜底**：MuseScore 4 CLI 能直接读 `.gp5` 出 mp3。它有两个用途：① 30 秒快速试听，比完整渲染快一个数量级；② **导出结果校验**——如果 MuseScore 打不开你生成的 gp5，说明格式有问题。LMMS `lmms render` 作备选。

**A 路线交付**：同时输出 `.rpp`（纯文本，人可读可改）或 `.ardour`。用户是音乐人，最终还是要进自己的 DAW 换音源——**给他一个能继续干活的工程，比给他一个完美的 WAV 更有价值**。

### 7.5 接口抽象

```python
class RenderBackend(Protocol):
    name: str
    def capabilities(self) -> set[str]: ...   # {"sfz","vst3","timestretch","stems"}
    def render(self, score: ScoreIR, preset: RenderPreset, out: Path) -> RenderResult: ...

class ProjectWriter(Protocol):
    format: Literal["rpp", "ardour", "mmpz", "gp5"]
    def write(self, score: ScoreIR, preset: RenderPreset, out: Path) -> Path: ...
```

`RenderPreset`（Agent 可直接编辑的 JSON，这是「音色可控」的关键）：

```json
{
  "name": "rock_band_demo",
  "sample_rate": 48000,
  "tracks": {
    "gtr_lead":   { "instrument": "sfz://strat_lead",  "chain": ["gate","ts808","cab_4x12","eq","comp","delay","reverb"], "gain_db": -3, "pan": -0.2 },
    "gtr_rhythm": { "instrument": "sfz://strat_crunch","chain": ["gate","plexi","cab_4x12","eq"],                        "gain_db": -6, "pan": 0.3 },
    "bass":       { "instrument": "sfz://pbass_pick",  "chain": ["comp","eq","sat"],                                     "gain_db": -4 },
    "drums":      { "instrument": "drumgizmo://muldjordkit", "chain": ["comp","eq","room"],                              "gain_db": -2 }
  },
  "master": ["eq", "bus_comp", "limiter"],
  "target_lufs": -14
}
```

**新增工具**：`render.preview` / `render.full` / `render.preset` / `render.stems` / `project.export`（详见第五章）。

### 7.6 音色资产策略（容易被低估的成本项）

- **内置默认**：只用 CC 授权可再分发的音色 —— Salamander Grand Piano (CC-BY)、DrumGizmo 官方 kits (CC-BY)、SFZ Instruments 社区库。
- **用户挂载**：允许用户把自有 SFZ 目录挂进来（Shreddage / Ample Sound 等商业音色），服务端不打包、不分发。
- **授权红线**：商业 VST3 / SFZ **绝不随服务分发**，只在用户自己的机器上加载。

### 7.7 「功能更强大」具体强在哪

接上渲染图之后，能做的事比纯 MIDI 输出多一个量级：

1. **音色分层**：主音/节奏用不同音箱与增益，不是同一个 GM 音色糊全曲。
2. **风格预设**：Agent 一句「这是 funk，用清音加 wah」就能切 preset。
3. **一键三版**：全轨版 / 伴奏版（去掉吉他）/ 只有吉他版。
4. **母带级输出**：响度对齐 -14 LUFS、真峰 < -1 dBTP，能直接发。
5. **鼓换真采样**：DrumGizmo 多麦克风，比 GM 鼓强两个档次。
6. **工程可交接**：`.rpp` 丢进 REAPER，用户换自己的音源继续做。

---

## 八、里程碑

| 阶段 | 周期 | 交付 | 验收标准 |
|---|---|---|---|
| **M0 骨架** | 1 周 | 仓库、Docker、MCP 空壳、ScoreIR schema、假数据 → GP5 | 硬编码 ScoreIR 导出的 .gp5 能在 Guitar Pro 8 正确显示 |
| **M1 最小闭环** | 3 周 | 分离 → 节拍 → basic-pitch → 量化 → GP5 | 单音 solo（30s）note F1 ≥ 0.75；端到端跑通 |
| **M2 指法引擎** | 3 周 | DP 编排器 + 约束 + 可弹性度量 | 20 段标注片段人工评分 ≥ 3.5/5；不可弹组合 = 0 |
| **M3 多轨与分轨** | 2 周 | YourMT3+ 多轨、鼓谱、贝斯谱、分轨导出 | 4 轨同时产出；鼓节奏对齐误差 < 30ms |
| **M4a 渲染图骨架** | 2 周 | sfizz_render 封装 + numpy 混音 + WAV 输出 | 4 轨渲染无削波；单轨增量重渲生效 |
| **M4b 效果链与预设** | 1.5 周 | Pedalboard 链 + 5 套风格 preset + 母带 | 响度偏差 < 1 LU；真峰 < -1 dBTP |
| **M4c 工程交接** | 1 周 | `.rpp` 导出，REAPER 打开即用 | REAPER 打开后音轨/段落/速度全对 |
| **M5 交互预览** | 2 周 | alphaTab 网页编辑器，改指法实时回写 | 拖动换弦后导出 .gp5 同步更新 |
| **M6 插件封装** | 1 周 | Skill 提示词、错误降级、Expert 包、文档 | Agent 零人工完成「链接 → 谱 + 音频」 |

**合计 18 周（单人 + AI 辅助）**

- **标准版 18 周**：全部做完
- **精简版 16 周**：砍 M4b（先干声 + 混响，不上箱模）
- **最小可用 13 周**：再砍 M5 网页编辑器

### 关键路径
M0 → M1 → **M2**（最易延期）→ M3 → M4a → M6。M4b / M4c / M5 可并行或后置。

---

## 九、评测体系

### 9.1 数据集
- **GuitarSet**（hexaphonic 吉他 + 人工标注，指法真值）
- **MUSDB18**（分离与多轨转录基准）
- **自建集**：30 首，覆盖流行 / 摇滚 / 金属 / 民谣 / Funk，每首人工标 8 小节（主歌、副歌、solo 各一）

### 9.2 指标

| 维度 | 指标 | v1 目标 |
|---|---|---|
| 音高 | note F1（onset ±50ms, pitch 精确） | ≥ 0.75（单音）/ ≥ 0.60（和弦） |
| 节奏 | 音符起始偏差中位数 | < 40 ms |
| 和弦 | root 准确率 / 全匹配 | ≥ 0.85 / ≥ 0.65 |
| 结构 | 段落边界 IoU | ≥ 0.70 |
| 指法 | 人工可弹性评分 | ≥ 3.5 / 5 |
| 音频 | 目标响度偏差 / 真峰 | < 1 LU / < -1 dBTP |
| 性能 | 3 分钟歌端到端（含渲染） | GPU < 4min，CPU < 12min |
| 稳定性 | 任务失败率 | < 2% |

### 9.3 回归
每次改算法跑固定 30 首，指标掉 > 3% 直接 block merge。`eval/run.py` 输出 HTML 报告。

---

## 十、工程结构

```
transcriber/
├─ server/                  # FastAPI + MCP
│  ├─ main.py
│  ├─ mcp_tools/            # 每工具一模块，schema 用 pydantic
│  └─ jobs/
├─ pipeline/
│  ├─ probe.py
│  ├─ separate.py
│  ├─ beat.py
│  ├─ transcribe/{yourmt3,basic_pitch,drums,piano}.py
│  ├─ chord.py
│  ├─ structure.py
│  ├─ quantize.py
│  └─ fingering/{solver,cost,constraints}.py
├─ ir/
│  ├─ score.py              # ScoreIR dataclass + JSON schema
│  └─ validate.py
├─ export/
│  ├─ gp5.py                # PyGuitarPro
│  ├─ gp7.py                # alphaTab（Node 子进程）
│  ├─ musicxml.py
│  ├─ midi.py
│  └─ project/
│     ├─ rpp.py             # REAPER 纯文本工程
│     └─ ardour.py          # XML 工程
├─ render/                  # v0.2 新增
│  ├─ backend.py            # RenderBackend 协议
│  ├─ sfizz.py              # sfizz_render 封装
│  ├─ drumgizmo.py
│  ├─ pedalboard_chain.py   # VST3 效果链
│  ├─ mixdown.py            # pan law + 求和 + 母带
│  ├─ timestretch.py        # Rubber Band
│  └─ presets/*.json        # clean / crunch / metal / acoustic / funk
├─ web/                     # alphaTab 预览编辑器（Vite + TS）
├─ eval/{datasets,run.py}
├─ assets/soundfonts/       # 仅 CC 授权
└─ tests/
```

**技术栈**：Python 3.11（算法 + 渲染）/ TypeScript（web + alphaTab）/ Redis / Docker Compose / S3 兼容存储。

---

## 十一、风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| 转录准确率达不到「能弹」标准 | 交付物没人用 | 置信度可视化 + 「可疑小节」提示；`quality=best` 慢速模式；定位为「草稿 + 人工校对」 |
| 指法算法效果差 | 谱子能看不能弹 | 先做规则版（低把位优先 + 空弦奖励），再上 DP；用 GuitarSet 真值做监督 |
| GP 格式兼容性坑 | 用户打不开 | M0 就把 GP3/4/5 全链路跑通，在 GP8 / TuxGuitar / 手机 App 三方验证 |
| GP 打击乐映射错位 | 鼓谱全乱 | 单独做 GM→GP 映射表 + 单元测试 |
| **VST3 在 Linux 容器里加载失败** | 渲染链断裂 | 锁版本 + 容器内 CI 验证；降级到 LADSPA/内置 DSP |
| **SFZ 音色授权不清** | 法律风险 | 内置只用 CC-BY；商业音色由用户自挂，不分发 |
| **渲染 CPU 成本翻倍** | 单曲成本高 | 增量渲染（只重渲改动轨）；预览走 MuseScore 秒级通道 |
| GPU 资源成本 | 单曲成本高 | CPU 走 basic-pitch 快路径；GPU 只在 `quality=best` |
| 版权 | 法律风险 | 不建曲库、不做分享社区；URL 抓取加合规提示 |
| 长音频 OOM | 任务失败 | 分段 + 重叠拼接；显存不足自动降级模型 |

---

## 十二、本周可动的三件事

1. **跑通 M0 的最小验证**：装 PyGuitarPro，用 20 行代码生成一个含 2 轨（吉他 + 贝斯）、有和弦标记、有 hammer-on 的 `.gp5`，丢进 Guitar Pro 8 打开。**这一步能提前暴露 80% 的格式坑。**
2. **验证渲染链的三个假设**（v0.2 新增，各半天）：
   - `sfizz_render` 能否在 Docker 里无头渲染一段吉他 MIDI → WAV
   - Pedalboard 在容器里能否加载一个 VST3 并离线渲染
   - MuseScore 4 CLI 能否读我们生成的 `.gp5` 直接出 mp3

   三个都过，第七章方案成立；任一不过，立刻降级到 B 路线。
3. **定 ScoreIR**：把上面的 JSON schema 落成 `ir/score.py` + JSON Schema 文件，全组认这个契约。

---

## 附录 A：GP 格式速查

| 格式 | 扩展名 | 读写 | 说明 |
|---|---|---|---|
| GP3 / GP4 / GP5 | `.gp3` `.gp4` `.gp5` | 读写（PyGuitarPro） | 二进制，兼容性最好，GP8 / TuxGuitar / 手机 App 通吃 |
| GPX | `.gpx` | 只读（PyGuitarPro 部分） | GP6 的 zip+XML |
| GP7 / GP8 | `.gp` | 读（alphaTab）/ 写（alphaTab 导出） | zip + JSON，新特性多但老软件不认 |
| MusicXML | `.musicxml` `.mxl` | 读写 | 交换用；tab 信息靠 `<technical>` 保留 |
| MIDI | `.mid` | 读写 | 只有音高时值，没有弦品 |

**默认导出 `.gp5`**，用户要新格式再给 `.gp`。

## 附录 B：置信度 → 用户话术

| 置信度 | Agent 说法 |
|---|---|
| > 0.85 | 直接交付，不啰嗦 |
| 0.6 – 0.85 | 「第 17、23 小节我把握一般，标黄了，建议你听一下原曲核对」 |
| < 0.6 | 「这段失真太厚/混响太重，我只给了大致走向，别当准谱用」 |

## 附录 C：DAW 能力对照

| 能力 | 开源方案 | 无头可用 | 备注 |
|---|---|---|---|
| 采样器 | sfizz (SFZ) / liquidsfz | ✅ `sfizz_render` | 音质取决于 SFZ 库 |
| 鼓 | DrumGizmo | ✅ CLI | 多麦克风采样 |
| 效果器宿主 | Pedalboard (VST3/LV2) | ✅ Python 内 | 也可用 LADSPA 兜底 |
| 变速不变调 | Rubber Band | ✅ CLI | 质量优于 librosa |
| 混音 / 母带 | numpy + Pedalboard | ✅ | 需自己做 pan law 与限幅 |
| 谱 → 音频 | MuseScore 4 CLI | ✅ | 读 gp5 直出 mp3 |
| 完整 DAW 工程 | REAPER (.rpp) / Ardour (.ardour) / LMMS (.mmpz) | ❌ 交接用 | 给人接手，不做自动化 |
