# 大模型驱动的生猪养殖数字人交互式辅助决策系统 V1.0

## 安装与配置

使用 Python 3.12、Node.js 22.12+、pnpm。在项目根目录运行：

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
cp -n .env.example .env
```

Windows使用 `py -3.12 -m venv .venv` 和 `.venv\Scripts\activate`；首次部署手工复制 `.env.example` 为 `.env`，保留已有配置。

编辑本地 `.env`，填写实际可用的服务配置：

- `EMBEDDING_BASE_URL`、`EMBEDDING_MODEL`、`EMBEDDING_API_KEY`：初始化和知识检索必需，使用支持 embeddings 接口的真实向量模型。
- `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY`：执行智能决策必需，与Embedding独立配置。

密钥仅由后端读取，不写入前端、源码或数据包。系统默认使用项目 `runtime/app.sqlite3`；已有部署若通过环境变量 `XUMU_DB_PATH` 指定了数据库，请在同一终端保留原值后执行初始化和启动命令。

## 统一初始化

已有部署先停止后端，备份原SQLite文件及其同目录的 `<数据库文件名去扩展名>_knowledge/` 文件夹。然后在已激活虚拟环境的项目根目录运行：

```bash
python -m backend.init_data
```

此命令直接读取唯一完整资源 `文档/生猪智慧养殖_测试数据与知识库.zip`，完成建表、全部业务数据导入、知识文档分块、专业标准导入及真实Embedding/FAISS索引构建，无需解压或执行其他导入命令。

成功输出必须同时包含 `status: ready`、`knowledge.index.status: indexed`，且进程退出码为0。业务种子共1279条：8猪舍、12猪群、20母猪、330饲喂、341生长、496环境、60繁殖和12历史管理记录；知识资料8份、参考标准6条。资料为公开来源整理摘要；业务数据为模拟数据，截止日2026-08-15。异常样本及预期结果文件仅供测试，不导入业务库。

重复运行跳过已存在的主键或业务唯一键，不覆盖用户业务数据、知识内容、标准或任务轨迹，并重新构建索引。修改过的业务种子会列在 `verification.existing_modified_business_rows`；冲突造成种子缺失或知识文件丢失会明确失败，不自动覆盖修复。

缺少Embedding配置时在写入前退出。服务连接或索引构建失败时退出码非零，已提交的数据保留；修正配置或网络后重跑同一命令。业务CSV整体事务导入，知识文档、标准、索引分阶段处理，整个流程不是跨数据库与文件的原子事务。重复构建会再次调用Embedding服务。

## 启动

项目根目录启动后端：

```bash
source .venv/bin/activate
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

另开终端启动前端：

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

打开 http://127.0.0.1:5175 ，Swagger接口页面为 http://127.0.0.1:8000/docs 。前端将 `/api` 代理到本机8000端口；`pnpm build` 检查前端构建。

“养殖数据管理”包含八类数据、历史周期维护和CSV模板/导入；“畜牧知识管理”支持文档和标准管理、真实知识检索。历史管理的群体标识只能在成员连续性已确认时填写，相同头数不能证明同一群体。

语音输入需要另外下载本地SenseVoiceSmall模型，语音播报需要可访问Edge在线服务。模型下载地址、配置及浏览器权限要求见 [前端与语音运行说明](frontend/README.md)。缺少语音模型时仍可使用文字输入；系统初始化不下载ASR模型。

## 验证

在已激活虚拟环境的项目根目录执行：

```bash
python -m backend.smoke_check
python -m backend.tools_check
python -m backend.stage51_check
python -m backend.init_check
```

`stage51_check`只读核对当前库中的模拟种子，用户修改过种子会报告差异；增删改验证使用临时库。`init_check`使用自动清理的临时库验证完整命令、真实Embedding检索、重复执行与失败退出码，需要有效的Embedding配置。以上是验收脚本，不是部署初始化入口。

## 源码交付

提交修改后，可在项目根目录生成仅含运行源码、完整数据和运行说明的压缩包：

```bash
git archive --format=zip --output=xumu-source.zip HEAD README.md .env.example .gitignore backend frontend '文档/生猪智慧养殖_测试数据与知识库.zip'
```

交付包不包含本地 `.env`、API密钥、`runtime/`、SQLite数据库、FAISS索引、已下载模型、依赖安装目录或旧升级包。接收方安装依赖、填写自己的服务配置，再执行唯一初始化命令即可重新生成数据库和索引。
