# 前端运行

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
