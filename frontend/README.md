# 大模型驱动的生猪养殖数字人交互式辅助决策系统 V1.0

## 前端运行

在项目根目录启动后端（已有演示数据库无需重新初始化）：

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
任务运行期间禁止重复发送或切换页面；连接中断后通过历史列表或“刷新任务”查看已保存结果，不自动重发。
临时CSV/TXT须使用UTF-8编码，每个文件不超过200KB；仅用于本次分析，不导入养殖业务表。

后端保留普通决策接口，并提供 `POST /api/decision/tasks/stream` 和
`POST /api/decision/tasks/{task_id}/reply/stream`；附件使用请求模型已有的 `attachments` 字段。
实际模型、Embedding地址和密钥继续配置在项目根目录本地 `.env`。

## 数字人基础界面

首页左侧“禾安”为本项目自行绘制的本地分层SVG养殖顾问，未使用第三方人物素材。
`components/DigitalHuman.vue` 仅渲染人物与状态，使用CSS呼吸、眨眼及轻微头部姿态，支持减少动态效果设置。
接口：`state`（idle/thinking/waiting/finished/error/listening/recognizing）、`compact`（默认false）、`statusText`（可选实际状态说明）、`mouthOpen`（0～1，默认0，超出范围自动约束）。
当前嘴部自然闭合，文字提交沿用原有Agent与SSE；语音录音与识别见下节，未接入合成或播放。
任务页紧凑显示；历史running任务显示“状态待刷新”，有限结论明确标注分析受限。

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
