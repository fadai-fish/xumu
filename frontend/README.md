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
接口：`state`（idle/thinking/waiting/finished/error）、`compact`（默认false）、`statusText`（可选实际状态说明）、`mouthOpen`（0～1，默认0，超出范围自动约束）。
当前嘴部自然闭合，文字提交沿用原有Agent与SSE；未接入录音、识别、合成或播放。
任务页紧凑显示；历史running任务显示“状态待刷新”，有限结论明确标注分析受限。
