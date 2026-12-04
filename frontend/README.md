# 大模型驱动的生猪养殖数字人交互式辅助决策系统 V1.0

## 前端运行

首次部署先按[根目录README](../README.md)安装依赖、配置本地 `.env`。在项目根目录激活虚拟环境后，执行唯一的系统初始化命令：

```bash
python -m backend.init_data
```

升级前停止后端并备份原数据库及同目录知识资源文件夹。默认沿用 `runtime/app.sqlite3`；如果原部署使用 `XUMU_DB_PATH` 环境变量，保持原值。该命令使用唯一完整的 `文档/生猪智慧养殖_测试数据与知识库.zip`，一次完成建表、1279条业务种子、8份知识文档和分块、6条参考标准导入，以及真实Embedding和FAISS索引构建。业务截止日为2026-08-15。异常样本和预期结果文件不导入。

终端必须返回 `status: ready`、`knowledge.index.status: indexed` 且退出码为0，才表示初始化完成。缺少Embedding配置时写入前停止；服务或索引失败会返回非零退出码，已提交的数据保留，修正后重跑同一命令。重复运行跳过已有记录、保留用户修改及历史任务，并重新构建知识索引；不自动覆盖或清空数据。业务种子差异在 `verification.existing_modified_business_rows` 中报告。

在“养殖数据管理 → 猪群历史管理”维护历史猪舍、阶段和群体标识，支持增删改查、CSV模板及事务导入。起止日期均包含在内，同一猪群不可重叠；空群体标识表示连续性未知。历史记录须完整覆盖分析周期才可确认统一归属，跨不同群体标识不计算固定群体总增重和料肉比。

验收命令（不是另一套初始化入口）：`python -m backend.init_check` 使用临时库验证完整初始化、真实RAG、重复执行与失败退出码，需要可用Embedding；`.venv/bin/python -m backend.smoke_check`、`.venv/bin/python -m backend.tools_check`；`stage51_check`另外在临时库验证历史CRUD、CSV及连续性，不修改正式库。

在项目根目录启动后端：

```bash
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

另开终端，使用 Node.js 22.12+ 和 pnpm：

```bash
cd frontend
pnpm install
pnpm dev
```

打开 http://127.0.0.1:5175 。开发服务器将 `/api` 代理到本机8000端口。
`pnpm build` 检查生产构建；运行文件和依赖已由项目 `.gitignore` 排除。

本机若没有独立安装 Node / pnpm，可在当前终端使用已有Codex运行环境：

```bash
export PATH="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/fallback:$PATH"
```

模型密钥只由后端读取项目根目录的本地 `.env`，不要配置到前端或使用 `VITE_` 前缀。
智能决策支持真实任务、SSE执行详情、补充问答、报告、工具数据图表和任务内引用。
任务运行期间禁止重复发送，但可切换到其他页面或历史会话查看；切换不会中断当前SSE，任务在后台继续执行，返回时按已保存进度显示并在结束后自动刷新。浏览器离线时会中止当前SSE等待；连接中断后通过历史列表或“刷新任务”查看已保存结果，不自动重发，后台已开始的任务可能仍继续执行。
临时CSV/TXT须使用UTF-8编码，每个文件不超过200KB；仅用于本次分析，不导入养殖业务表。

后端保留普通决策接口，并提供 `POST /api/decision/tasks/stream` 和
`POST /api/decision/tasks/{task_id}/reply/stream`；附件使用请求模型已有的 `attachments` 字段。
实际模型、Embedding地址和密钥继续配置在项目根目录本地 `.env`。

## 数字人基础界面

首页左侧“禾安”为本项目自行绘制的本地分层SVG养殖顾问，未使用第三方人物素材。
`components/DigitalHuman.vue` 仅渲染人物与状态，使用CSS呼吸、眨眼及轻微头部姿态，支持减少动态效果设置。
接口：`state`（idle/thinking/waiting/finished/error/listening/recognizing/synthesizing/speaking）、`compact`（默认false）、`statusText`（可选实际状态说明）、`mouthOpen`（0～1，默认0，超出范围自动约束）。
嘴部只由真实播放音频驱动，录音、识别及合成过程中保持闭合。文字提交沿用原有Agent与SSE；语音录音、识别及播报见下节。
任务页采用放大的头肩局部显示，便于观察真实口型；历史running任务显示“状态待刷新”，有限结论明确标注分析受限。

## ASR语音输入（SenseVoiceSmall）

默认使用阿里巴巴/FunAudioLLM的 **SenseVoiceSmall**，通过k2-fsa的sherpa-onnx量化模型在本机CPU运行，无需ASR密钥或云端调用费用。安装后端依赖后，下载官方转换包，解压将`model.int8.onnx`、`tokens.txt`、`LICENSE`及`README.md`放到项目`runtime/sensevoice/`：

- 模型包：https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2
- 原模型：https://github.com/FunAudioLLM/SenseVoice
- 转换与运行说明：https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html
- 权重许可：https://github.com/modelscope/FunASR/blob/main/MODEL_LICENSE （保留来源、作者信息及SenseVoiceSmall模型名；转换包同时保留其原附许可）

本地`.env`配置：

```dotenv
ASR_BACKEND=sensevoice
ASR_MODEL=SenseVoiceSmall
ASR_MODEL_DIR=runtime/sensevoice
ASR_TIMEOUT=60
```

模型文件及本地`.env`不提交Git。首次识别需要加载模型。浏览器用MediaRecorder采集真实声音；本地识别接收16kHz单声道16位PCM WAV，由浏览器Web Audio解码和转换，不需要FFmpeg。通过Chrome/Edge的`http://localhost`、`http://127.0.0.1`或HTTPS访问并允许麦克风；普通局域网HTTP可能无法录音。

首页及等待补充区域均有“语音输入”。录音最长60秒，文件最多10MB；结束录音后转录文字追加到原输入框，用户修改确认后点击原有发送按钮，不自动创建任务。录音、准备及识别期间锁定页面切换和发送；取消、页面隐藏、离开或组件销毁都会释放音轨，取消后的旧结果不会回填。取消识别会中止浏览器等待，本地已开始的推理可能仍需短暂完成，但不会写入任务或回填文字。麦克风或ASR异常时仍可文字操作。

接口：`GET /api/speech/config`只返回可用状态、格式和限制；`POST /api/speech/transcribe`接收multipart字段`file`，仅返回`{"text":"实际转录文字"}`。音频在请求结束后释放，不作为业务资源保存，不访问知识库或创建决策任务。

可选OpenAI兼容服务：设置`ASR_BACKEND=openai`并独立填写`ASR_BASE_URL`（含`/v1`的基础地址）、`ASR_API_KEY`、`ASR_MODEL`；实际请求为`audio/transcriptions`。`ASR_FORMATS`按服务文档填写`webm,wav,ogg,mp4,mp3`的子集。原生录音格式受服务支持时直接上传，否则服务支持WAV时在浏览器转换。未配置服务或模型时明确报错，不默认使用聊天模型。两种方式只在语音模块内以简单条件分支选择，不改变Agent。


## TTS语音播报（Edge-TTS）

安装/更新后端依赖并重启后端：`.venv/bin/python -m pip install -r backend/requirements.txt`。
使用`edge-tts==7.4.1`和中文普通话男声`zh-CN-YunxiNeural`（禾安）。无需API Key；默认配置如下，可在本地`.env`调整：

```dotenv
TTS_ENABLED=true
TTS_VOICE=zh-CN-YunxiNeural
TTS_RATE=+0%
TTS_VOLUME=+0%
TTS_PITCH=+0Hz
TTS_TIMEOUT=30
```

Edge-TTS调用微软Edge在线语音服务，并非微软正式开放的开发者API；需要网络，会将待播报文本发送至外部在线服务，上游接口可能变化。系统并非完全离线运行。合成失败会提示，文字报告、Agent任务及ASR仍可继续使用。将`TTS_ENABLED=false`可关闭后端合成。
`GET /api/speech/tts/config`提供公开启用状态与限制；`POST /api/speech/synthesize`接收`{"text":"实际播报文字"}`，返回`audio/mpeg`。单请求最多1000字符、10MB音频，默认总超时30秒；音频仅在内存中处理，不保存到数据库或长期文件。

自动播报首次打开默认关闭，开关通过sessionStorage保留在当前浏览器标签页会话；新建决策、查看历史和刷新不重置，关闭时立即停止当前语音。仅对开启后本会话执行产生的真实追问/完成事件生效。历史任务只可手动播放，不重跑Agent。任务页提供播放/重新播报及停止按钮。Markdown经解析清理格式、引用编号和URL，保留数值、单位、业务编号。清理格式后完整播报报告，不按关键词省略异常与可能原因，以免遗漏风险。明确的NH3/CO2转换为氨气/二氧化碳，数值后的kg、g、℃读作中文单位；业务编号和数值保持不变，ppm保留原单位。有限结论始终加提示并保留全部报告，不额外调用LLM，不截断句子；长内容按句子分段请求。

浏览器用真实MP3和Web Audio AnalyserNode计算RMS能量驱动`mouthOpen`，这是振幅驱动，不是音素级唇形同步。实际播放才进入speaking；静音、停止、播放结束或异常时闭嘴。若浏览器拦截自动播放，保留已合成音频并提示“点击播放语音”。
开始录音前立即停止/取消TTS，录音及识别中禁止播报。提交新问题或补充、切换历史或页面、新建任务、页面隐藏/离开及组件销毁都会取消旧请求、释放音频和Blob URL并闭嘴；TTS不会锁住导航。验证音频输出和麦克风时请使用Chrome/Edge并允许相应权限。


## 手动语音验收与截图

使用Chrome/Edge，在1440×900或1920×1080窗口、100%缩放下操作；截图由用户采集，正式软件说明书不在本阶段修改。

1. 新建决策：采集首页完整人物、四类入口和语音按钮。
2. 点击语音输入，实际说出PG-001营养分析问题：录音持续几秒时采集“正在聆听”和计时；结束识别后、发送前采集真实识别文字和确认输入框。不要以手工文字代替识别截图。
3. 发送PG-002营养分析问题，等待真实追问；播放追问时点击语音输入，实际补充采食量及营养成分，确认文字后提交。记录补充前后的同一任务编号，采集追问/补充区域与最终结果。
4. 开启自动播报，或在历史报告点击播放：实际声音响起、状态为“正在语音播报”时采集人物、控制按钮及结果；跨领域案例同时保留已加载Skill、工具执行详情和必要限制。

可将选定截图自行保存到`docs/数字人截图/`。没有实际麦克风权限或声音输出时，相关完整语音闭环需在可用设备上补验；浏览器若提示“点击播放语音”，点击恢复已合成音频。
