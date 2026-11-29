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
本阶段智能决策页只提供输入入口与历史列表，发送功能待下一阶段联调。
