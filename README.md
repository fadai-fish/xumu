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
python -m backend.sql_check
python -m backend.skill_check
python -m backend.presentation_check
python -m backend.session_check
python -m backend.context_check
```

`stage51_check`只读核对当前库中的模拟种子，用户修改过种子会报告差异；增删改验证使用临时库。`init_check`使用自动清理的临时库验证完整命令、真实Embedding检索、重复执行与失败退出码，需要有效的Embedding配置。以上是验收脚本，不是部署初始化入口。

## 自然语言只读查询（5.2）

在智能决策页面直接提问多对象统计、排名或周期比较。新任务可调用“获取数据库Schema”和“执行SQL查询”；在右侧执行详情展开查看实际SQL、结果、失败原因及调用轮次。纯数据问题可直接返回表格，专业分析仍按需调用已有Skill、专业工具和RAG。历史任务保留原权限快照，不因升级自动获得SQL权限。

完整业务语义在 [backend/semantic_schema.yaml](backend/semantic_schema.yaml)：八张表、61个字段和25项指标，包含粒度、单位、别名、枚举、历史归属、群体连续性、日期边界及缺失数据规则。表类型、主外键和唯一约束通过SQLite实时读取，字段与语义不一致时报错。只新增轻量依赖PyYAML解析此文件，不维护另一套DDL或SQL模板库。

SQL执行通过只读连接、query_only及SQLite Authorizer限制为八张业务表，单条SELECT或非递归只读CTE；禁止写操作、内部表、数据库管理操作和未开放函数。支持普通聚合、JOIN、子查询和窗口函数。限制为20,000字节SQL、32列、100行、64KiB序列化结果、32KiB SQLite值/行、2秒及100万VM指令步数；另限制表达式深度和编译规模。结果按列名数组与位置对应的数据行返回，保留重复列名，截断有明确标记；失败记录为工具失败。

SQL安全限制由服务端执行；业务口径由语义指导及专业工具核查，不能把SQL执行成功视为任意自然语言问题的语义正确性保证。模型根据错误纠正查询，提示同一查询最多纠正两次，并受整个任务硬预算限制。默认每次执行最多10轮、28次工具调用：真实跨领域案例需要超过原16次上限，因此适度增加，仍保留超限处理。

`sql_check`在临时库检查查询指标与专业工具一致性、31类非法查询、资源上限、历史权限和无写入。真实模型验收的问题、实际SQL、调用顺序、结果及引用见 [5.2真实Agent验证](docs/验收/5.2真实Agent验证.json)。初始化和部署命令不变。

## 动态Skill（5.3）

Skill是分析方法与业务约束，不授予工具权限。新任务从第一轮即可使用服务端授权的通用和专业工具，模型按初始问题或中间结果决定是否加载一个或多个Skill；简单查询可以不加载。5.4将原四份综合内容迁移为单一职责Skill；精简临时数据功能后，当前保留10个Skill。无需重新初始化数据库。

新增Skill时，在固定目录 `backend/skills/` 下创建同名一级目录和UTF-8的 `SKILL.md`：

```markdown
---
name: my_analysis
description: 描述该方法适用的问题及能提供的分析指导。
domain: cross_domain
---

# 分析方法
写明真实适用条件、分析原则、工具使用建议及必要限制。
```

`name`须以小写英文字母开头，后续允许小写字母、数字、下划线或短横线，最长64字符，且与目录名称一致。`domain`支持 `nutrition`、`environment`、`breeding`、`production`、`cross_domain`，仅用于分类；不同Skill可以同领域。元数据只能包含这三个字段，description为1至400字符，正文不能为空。不支持脚本、工具授权字段、YAML锚点或别名。

保存后新建任务即可发现，无需修改Agent源码或重启后端。新增、修改、删除均只影响新任务目录。已有任务在context JSON保存元数据及SHA-256指纹；初始模型仅看到三项元数据，正文按需作为tool message注入。未加载的文件变化或删除会明确拒绝，已加载正文沿用原消息，不重复读取或注入，用户补充仍使用同一task_id。

文件读取拒绝路径穿越和所有符号链接，并使用目录句柄避免检查与打开之间的链接替换。此安全实现支持macOS/Linux；Windows请在WSL中运行后端。单文件最多32KiB、Front Matter最多2KiB，根目录最多128项、有效Skill最多64项、扫描内容最多256KiB、目录摘要最多32KiB。超限或非法条目在任务执行详情中显示校验错误，不授予加载权限；合法条目仍可使用。整个根目录项数超限时拒绝发现，需整理目录后新建任务。

历史报告、原Skill名称及执行轨迹保持可查看。旧版未完成任务缺少目录快照，继续时明确提示新建任务，并保留旧任务状态与权限；不会将旧四领域授权静默转为新架构。新架构任务恢复保留目录、已加载正文与服务端权限快照。默认10轮、28次工具调用不变。

`python -m backend.skill_check`使用临时Skill与临时数据库检查发现、校验、解耦和任务持久化；其中协议替身只用于确定性边界测试。真实模型问题、加载顺序、中间结果及补充恢复见 [5.3真实Agent验证](docs/验收/5.3真实Agent验证.json)。临时验证Skill不属于正式业务Skill，不随源码交付。

## 单一职责专业Skill（5.4）

正式目录保留以下10项，可按问题和实际中间结果自由组合，名称或领域不用于程序路由：

| Skill | 职责与主要策略 |
|---|---|
| nutrition_assessment | 实际摄入评价：逐日营养计算、适用参考匹配；相对采食低不等于营养不足 |
| feeding_adjustment | 已有异常后的供料、配方、饮水核查与监测建议 |
| environment_assessment | 多舍环境统计、实际适用标准、改善优先级 |
| heat_impact_analysis | 同期高温与采食/增重变化关联，保留反向证据和非因果限制 |
| reproduction_assessment | 同胎次、品种与个体繁殖表现，明确窝数、缺失及寄养影响 |
| sow_selection | 基于多指标及逐胎稳定性的候选/观察名单，不自动淘汰 |
| production_comparison | 日末周期比较、固定群体保护、明确排名依据与重点复核 |
| market_planning | 按指定近期周期、目标体重进行确定性线性估算和批次安排 |
| same_house_comparison | 历史同舍对照，区分共同因素与群体特有因素 |
| production_anomaly | 证据综合、矛盾复核及全场处理优先级 |

删除原 `nutrition`、`environment`、`breeding`、`production` 四份综合Skill文件，不修改历史数据库。已加载旧正文仍从任务消息恢复；旧任务快照中尚未加载但文件已删除的条目明确报错，不静默替换为新Skill。无需重新初始化。

需要新Skill指导的工具选择或参数，应在模型收到正文后再作下一次决策；同轮请求的工具参数不能被视为已经受新正文指导。独立查询仍可并行，工具权限不依赖加载。复杂任务优先聚合筛查重点对象，仍保持10轮、28次预算。

八个真实业务案例及必要补充验证见 [5.4真实Agent验证](docs/验收/5.4真实Agent验证.json)，包含原始问题、SQL及结果、工具参数与轮次、Skill顺序、关键结果、引用及业务口径检查。验收期间仅使用隔离数据库副本。

后续5.5可复用 `execute_readonly_sql` 的 `sql/columns/rows/row_count/truncated/elapsed_ms`（行是位置数组，重复列名不丢值）；专业工具保留营养 `metrics/daily/comparisons/reference_context`、环境 `statistics/trend/comparisons`、繁殖 `table`、周期比较 `previous/current/changes`、出栏 `estimated_days/growth_basis`。展示时保留对象、周期、单位、缺失与适用条件，不能把SQL截断片段当完整数据，也不能将描述性跨群体指标当有效排名。本阶段不新增可视化组件。现有图表只展示部分专业工具结果，多对象SQL及完整对比需查看执行详情和报告，留待5.5统一展示。

## 源码交付

提交修改后，可在项目根目录生成仅含运行源码、完整数据和运行说明的压缩包：

```bash
git archive --format=zip --output=xumu-source.zip HEAD README.md .env.example .gitignore backend frontend '文档/生猪智慧养殖_测试数据与知识库.zip'
```

交付包不包含本地 `.env`、API密钥、`runtime/`、SQLite数据库、FAISS索引、已下载模型、依赖安装目录或旧升级包。接收方安装依赖、填写自己的服务配置，再执行唯一初始化命令即可重新生成数据库和索引。


## 智能体动态展示（5.5）

新建智能决策任务后，Agent可按实际需要调用 `set_result_presentation`，从本轮真实SQL或专业工具结果中选择指标卡片、表格、柱状图、折线图。支持同类结果合并、按业务键关联及双轴；每个问题最多4张卡片、1张表格、2张图。无需额外服务、依赖或数据库初始化，模型与业务工具预算保持不变。

点击展示项的“数据来源与限制”可查看全部来源，并跳转右侧原始调用。未生成展示方案时只显示报告，不套用专业固定图表。用户补充后旧方案失效；历史方案直接由保存的配置和工具结果恢复，不重新执行SQL或模型。5.5以前的历史任务正常显示原报告与执行轨迹，不补造图表。

`python -m backend.presentation_check` 使用临时库验证引用、合并、单位、业务限制及历史恢复；其中协议替身仅用于确定性的任务生命周期测试，不代表真实模型验收。实际参数协议、真实模型记录及浏览器截图见 [5.5动态展示验收](docs/验收/5.5动态展示验收.md)。


## 会话与任务接口（5.6.1）

同一Session可连续创建多个独立Task；只有Agent追问后的补充继续原Task。新Task独立使用10轮、28次工具预算。5.6.2增加下述有界历史问答和显式结果读取，仍不拼接前序Task的原生消息、工具协议或Skill正文。5.6.4前端使用Session接口展示连续聊天；原Task接口继续保留兼容。

已有部署升级时，先停止旧后端并备份SQLite文件，然后使用原命令启动**单worker**后端：

```bash
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1
```

启动自动执行增量结构迁移：新增 `decision_sessions`，每条原Task分别进入一个Session，顺序为1；保留Task ID及所有原字段。无需重新运行完整初始化、导入数据包或重建Embedding索引。迁移可以重复执行。首次部署仍使用原统一初始化入口。

同一数据库只运行一个后端实例；不要同时通过CLI启动任务。后端使用数据库旁的 `.server.lock` 文件保持进程锁，关闭后锁自动释放，**不要在服务运行时删除锁文件**。支持macOS/Linux，Windows使用WSL；不支持多worker、多主机共享SQLite部署。

| 方法 | 接口 | 用途 |
|---|---|---|
| POST | `/api/decision/sessions` | 空body或`{}`创建空会话；可传`{"title":"自定义标题"}` |
| GET | `/api/decision/sessions?q=营养&limit=20&offset=0` | 按最后更新时间倒序查询、搜索及分页 |
| GET | `/api/decision/sessions/{session_id}` | 会话和按turn_index排列的完整Task详情 |
| PATCH | `/api/decision/sessions/{session_id}` | `{"title":"新标题"}`重命名，不再自动覆盖 |
| DELETE | `/api/decision/sessions/{session_id}` | 事务删除会话及所属Task；running禁止，waiting_input可明确放弃 |
| POST | `/api/decision/sessions/{session_id}/tasks` | `{"question":"完整问题"}`创建并执行新Task |
| POST | `/api/decision/sessions/{session_id}/tasks/stream` | 相同参数，沿用原SSE事件 |
| POST | `/api/decision/tasks/{task_id}/reply` | `{"answer":"补充内容"}`恢复waiting_input Task；原reply/stream仍可用 |

其余对象、周期等参数沿用DecisionCreate/DecisionReply；Swagger可查看。原独立创建接口自动创建Session。Task详情和SSE开始/结束事件增加session_id、turn_index；round/tool事件协议保持不变。普通HTTP状态冲突返回409；SSE在响应流已建立后通过failed事件返回错误，不重复执行任务。

新Task创建和补充恢复使用SQLite短事务及唯一索引保护，LLM调用期间不占用写事务。创建、完成、失败、等待补充均更新会话时间。空会话默认“新会话”，首问截取前80字符作为默认标题；手动命名通过额外布尔字段保留，即使手动改为“新会话”也不会覆盖。

仅在正式应用启动时检查残留running任务：本阶段会在任务context记录执行主机和PID，确认同机进程已退出才改为failed并保存中断原因，不重跑Agent，已保存结果保留。waiting_input不变。无进程信息的旧版running任务、其他主机任务、存活或被复用的PID、无权限确认的PID均保守保留，并在启动日志提示；管理员需要核实此类历史异常，不能安全推断已退出而强行解锁。

`python -m backend.session_check` 在隔离数据库上使用确定性模型协议替身，验证迁移、连续任务、追问、并发、实际子进程退出恢复、HTTP/SSE及历史恢复；不是实际LLM验收。简洁记录见 [5.6.1验收](docs/验收/5.6.1会话与任务管理验收.md)。


## 上下文与历史结果复用（5.6.2）

通过同一 `/api/decision/sessions/{session_id}/tasks` 连续提问，新Task可获得近期有效问答及业务结果索引。默认查看最近5个已结束Task，过滤失败、有限结论及缺少回答的任务；追问与补充按原顺序组织，历史引用编号隔离。历史资料以普通user角色数据提供，不复制历史系统消息、Skill正文、原生tool消息或完整业务结果。当前Task保存独立原生执行消息，恢复时复用已构建的历史快照，不重复追加。

`.env`或环境变量可调整（均为UTF-8字节，不等于精确Token）：

```dotenv
HISTORY_TASK_WINDOW=5
HISTORY_TEXT_BYTES=32000
HISTORY_INDEX_COUNT=24
HISTORY_INDEX_BYTES=64000
LLM_REQUEST_MAX_BYTES=512000
```

历史问答超限从最早Task整块移除；索引优先最近结果。每次真实请求将模型参数、工具定义和消息一并计数，先减少历史问答、再减少索引；当前Task自身超限明确结束，不拆分assistant/tool消息批次、不自动摘要、不重试。可根据实际聊天服务容量调整请求上限，字节上限不是模型Token容量的精确换算。

通用工具 `get_session_result`：

- `{"result_refs":["真实引用"]}`：一次最多6份结果、总响应最多256000字节。
- `{"task_id":"前序Task编号"}`：读取指定Task的有限索引。
- `{"offset":5}`：按前序已结束Task每页5个浏览索引，返回next_offset；默认offset=0。

只接受当前Task实际所属Session的前序、完整完成Task内成功且受支持的业务结果。失败/有限结论Task、被后续补充替代的旧轮次结果不开放；超大单个结果需重新查询更小范围。仅浏览索引不会授予展示引用。

读取结果保留原Task、turn_index、工具调用和result_ref，属于历史快照，不代表实时库。读取操作与按需返回内容记录在当前Task轨迹中，服务端记录授权关系；set_result_presentation只能使用本轮已合法读取的历史引用，仍执行原append/join、周期、群体、单位和最多两张图的校验。历史恢复只用保存的配置、读取轨迹和引用关系，不重跑工具或模型。报告中的历史引用编号不可直接复用；读取到的真实标准按当前Task引用目录重新编号。

前端仅补充“读取会话历史结果”工具名称、来源Task说明及定位到读取轨迹的按钮；没有重构会话UI。使用原独立Task创建入口仍会创建不同Session，不具备跨Session记忆。

验证：`python -m backend.context_check`。本阶段不需数据库结构升级、重导数据或重建索引；从5.5直接升级仍须按5.6.1说明迁移。真实三轮及定向验证见 [5.6.2验收](docs/验收/5.6.2上下文与历史结果复用验收.md)。


## Agent流式输出（5.6.3）

已有创建Task、Session下创建Task及补充回答的 `/stream` 接口启用 OpenAI兼容 `stream=True`。无需新配置或数据库迁移；服务端模型须支持流式 Chat Completions 和 Function Calling。普通JSON接口及CLI仍用非流式响应，两种方式进入同一个Agent执行循环。流式失败明确结束，不自动降级重发用户任务。

保留 `task_started`、`round`、`tool`、`completed`、`waiting_input`、`failed` 事件及原字段，新增：

| SSE事件 | data示例 | 含义 |
| --- | --- | --- |
| `tool_started` | `{"task_id":"…","round":1,"tool_call_id":"call_…","name":"find_objects"}` | 权限、参数及执行前提校验通过，开始实际调用；跳过或未授权的调用不会发送 |
| `answer_delta` | `{"task_id":"…","round":2,"text":"当前存栏"}` | 模型实际文字分片，全部属于暂定回答；没有隐藏推理内容 |
| `answer_reset` | `{"task_id":"…","round":2,"reason":"tool_calls"}` | 撤销该模型轮次的暂定文字；`reason`为`tool_calls`或`failed`，仅已发布文字时发送 |

`tool`完成事件增加 `task_id`，可用 `(task_id, round, tool_call_id)` 关联开始与完成。多个工具参数按原生index完整拼接，正常收完模型响应后才进入原有校验和执行。中断、截断或缺少结束原因不执行缓冲中的调用。密钥跨文字分片时先缓冲并脱敏，再发送。

消费端按Task及round维护临时文字，收到reset时清除；**仅以终止事件中的已持久化task_detail为准**，不要将临时文字直接保存为最终报告。工具上限说明等服务端补充内容以最终report为准。浏览器断开后仍由原后台线程执行并保存，不自动重提任务；增量事件不单独持久化，历史恢复读取已保存结果。

5.6.3提供这些后端事件；5.6.4前端已消费增量及重置事件，在对应助手消息内显示流式回答。网关可能聚合分片，事件到达速度取决于实际服务。新Task按问题需要自然回答，不再默认规定字数或四段式报告；已存在Task恢复时保留原系统消息及Skill快照。

定向检查：`python -m backend.stream_check`（隔离数据库、确定性流式协议替身，不调用真实模型）。验收见 [5.6.3验收](docs/验收/5.6.3Agent流式输出与回答优化验收.md)。


## 聊天式数字人界面（5.6.4）

启动命令不变。请重启后端并刷新前端，确保运行中的服务已提供上述Session接口；仅更新前端而保留旧后端会出现接口404。本阶段未新增后端代码或数据库迁移。从更早版本直接升级时，原5.6.1启动迁移仍会把历史Task分别归入Session，保留既有结果。

- 左侧新建、搜索、选择、重命名及删除会话；删除需确认，有运行中任务时后端拒绝删除。列表按后端更新时间排列，支持加载更多。
- 空会话展示禾安、四类推荐问题和输入框；语音及关联对象在输入工具区。推荐问题只填入文本，发送前可修改。
- 同一会话的新问题使用Session任务流接口创建新Task。每个Task的问答、执行过程、表格、图表和引用独立保留。输入框固定于聊天区域底部，消息独立滚动。
- 真实工具开始/完成事件在同一条执行记录中更新；执行期间展开并滚动，结束后折叠。文字增量是暂定内容，reset撤销对应轮次，最终以保存的task_detail替换。断线不重发，刷新会话查看已保存状态。
- Agent追问以补充卡片展示；普通输入暂时禁用。“提交并继续”调用原Task的reply/stream，不创建新Task。多次追问和补充依工具位置恢复，已答卡片只读。
- 数据来源按钮仅在所属Task内展开执行记录；历史引用定位该Task的合法读取记录。知识引用沿用任务内编号及安全Markdown渲染。
- 自动播报默认关闭，仅对本次提交后的新回答或追问触发；历史恢复不播报。手动播报针对具体消息，只有该消息头像响应音频口型。录音前停止播报，识别文字需用户确认后发送；离开页面停止音频并释放图表资源。

构建：`cd frontend && pnpm build`。本阶段浏览器验收范围、局限及三张实际截图见 [5.6.4验收](docs/验收/5.6.4聊天式数字人UI验收.md)。

## 智能决策功能精简

当前智能决策仅针对养殖业务库中的记录开展专业分析；不再支持聊天中的临时CSV/TXT附件、临时日粮计算或对应Skill。现有六个专业计算工具及十个单一职责Skill保持原有执行方式；语音、主动追问、会话和历史结果复用、Text-to-SQL、养殖数据管理中的CSV批量导入及知识文档管理不变。已有验收记录、截图及历史任务保留原样，旧临时数据任务仅供查看，不作为现行功能；已保存的历史临时分析图表可只读恢复，不再用于新任务的历史结果读取。普通待补充任务继续使用现有任务快照，已删除工具不再授权。使用已停用功能的未完成任务请新建会话继续业务分析。无需数据库迁移。
