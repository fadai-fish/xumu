# MVP技术架构设计

## 1 最小技术方案

采用Vue 3、Element Plus、ECharts前端，Python、FastAPI、Pydantic后端，SQLite保存数据，FAISS实现小规模向量检索。一个后端进程直接处理页面操作和单智能体分析，不引入任务调度平台或多智能体框架。

已确认的配置保持不变：模型网关为 `https://api.kapibala.asia/v1`，聊天模型为 `gpt-5.6-sol`；本机单用户部署，允许调用在线API，无账号系统；知识导入支持MD、TXT、DOCX和文字型PDF，不做OCR。API密钥放本地环境变量。Embedding服务与模型仍需在真实接入时配置，不默认使用聊天模型生成向量。

调用关系为：三个前端页面 → FastAPI → SQLite数据操作或Agent循环；Agent通过普通Python工具函数访问业务数据、计算指标、查询标准和检索FAISS。

## 2 SQLite数据库

使用Python内置sqlite3和参数化SQL，启动时通过 `CREATE TABLE IF NOT EXISTS` 建表，不引入迁移框架。第5.1阶段使用以下12张表；普通列使用TEXT、INTEGER、REAL，JSON内容序列化后存TEXT。

| 表 | 必要字段 |
|---|---|
| pig_houses | house_id主键，name、house_type、capacity、current_count、area_m2、ventilation |
| pig_batches | batch_id主键，name、breed、growth_stage、count、age_days、avg_weight_kg、house_id、entry_date、as_of_date |
| breeding_pigs | pig_id主键，breed、sex、birth_date、parity、house_id、status |
| feeding_records | record_id主键，batch_id、date、count、feed_kg_per_head_day、total_feed_kg、crude_protein_pct、total_lysine_pct；digestible_energy_mj_kg可空 |
| growth_records | record_id主键，batch_id、date、avg_weight_kg、count |
| environment_records | record_id主键，house_id、observed_at、temperature_c、humidity_pct、ammonia_ppm、co2_ppm |
| reproduction_records | record_id主键，pig_id、parity、farrow_date、wean_date、total_born、born_alive、weaned、foster_net |
| batch_history_periods | record_id主键，batch_id、house_id双外键，growth_stage、start_date、end_date、cohort_id；同一猪群闭区间不重叠 |
| knowledge_documents | id主键，source_id、title、filename、file_path、domains_json、source_url、source_note、index_status |
| knowledge_chunks | id主键，document_id、chunk_no、content、location；位置保存章节或真实页码 |
| reference_standards | standard_id主键，domain、metric、unit、lower、upper、stage、weight_min_kg、weight_max_kg、weight_min_inclusive、weight_max_inclusive、conditions、source_id、source_url、locator、reference_type、status |
| decision_tasks | id主键，title、status、created_at、updated_at、messages_json、context_json、loaded_skills_json、tool_calls_json、report、citations_json |

启用外键，档案删除有引用时阻止；片段随文档删除。业务记录保留必要唯一约束：饲喂和生长为对象+日期，环境为猪舍+采样时间，繁殖为个体+胎次。知识文档来源编号与标准来源编号只用于简单关联和展示，不建立独立来源管理系统。

任务只用一行记录：messages保存普通会话及模型工具协议消息，context保存对象、周期和必要分析条件，loaded_skills保存技能名称列表，tool_calls保存实际调用及结果，report保存自然语言文本，citations保存引用片段和来源。工具结果内的数据用于历史图表，不另建报告、会话、执行事件或快照表。

第5.1阶段统一查询batch_history_periods确定历史猪舍、阶段及群体连续性，移除PG-001特判。历史不完整或跨不同群体标识时提示限制，不以当前档案或相同头数代替历史依据。任务结束后编辑业务数据不影响已保存报告；想使用更新数据时新建分析。

## 3 Agent Loop与补充问答

一个 `agent.py` 实现基本循环：

1. 创建或读取decision_tasks，将用户消息、选择对象和分析周期加入上下文。新任务扫描本地Skill目录并保存元数据与内容指纹快照，初始仅向模型提供名称、描述和领域；工具由服务端独立授权。
2. 调用真实模型，发送当前消息及可用工具定义。模型返回tool_calls时按名称、参数和本轮开放范围检查，然后执行对应Python函数。
3. 将工具结果按原生Function Calling协议加入消息，保留tool_call_id配对，并保存实际调用记录；再请求模型继续分析。
4. 模型按初始问题或中间结果调用load_skill，核对任务快照后读取Markdown正文并加入上下文；工具权限不随Skill变化。重复加载只返回已加载状态。
5. 先查询数据库，必要信息仍缺失时由模型调用ask_user，保存问题和当前消息，状态设为waiting_input，结束这次执行。
6. 用户补充时读取同一task_id的消息、对象、已加载技能和工具结果，追加用户回答后继续循环；不重建任务。已加载Skill正文沿用持久化消息；未加载文件变更则拒绝静默替换。缺少目录快照的旧版未完成任务只读保留，提示新建任务。
7. 模型返回最终自然语言回答后保存report和引用，设为completed。错误、超时或调用上限触发时设为failed，并显示原因。

任务状态仅需running、waiting_input、completed、failed。每轮结束和等待补充时直接保存整行任务JSON，不设计检查点或自动中断恢复。失败任务可以重新发起分析，不能伪装为已完成；waiting_input的普通补充继续原任务。

上下文按系统指令、用户及助手消息、对象与周期、已加载Skill正文、工具结果组织。当前任务需要的数据直接保留，不做自动压缩或长期记忆；工具返回本次分析所需的有限记录和统计。用户在补充时明确改变条件，后续查询使用新条件，必要时重算相关指标，不引入版本或自动失效系统。

保留Pydantic参数校验、已开放工具检查、简单轮次/调用次数上限和模型/工具请求超时。上限或上下文过长时停止并提示，不进行复杂预算、自动重试或任务排队。前端运行期间禁用重复提交即可。

## 4 Skill与Tool

本地Skill按一级子目录动态发现，使用name、description、domain三个YAML Front Matter字段及Markdown正文。5.4将四份综合内容迁移为单一职责Skill，当前精简后保留10个；新增合法Skill无需修改源码或重启。过程性知识与执行权限分离，不建立插件、审核或版本体系。

| 类型 | 能力 |
|---|---|
| 通用工具 | 加载Skill、查询养殖对象、知识检索、结构化标准查询、向用户追问 |
| nutrition | 查询饲喂记录，计算采食与营养摄入，比较适用营养参考 |
| environment | 查询关联猪舍环境，统计温湿度及气体，比较有参考值的指标 |
| breeding | 查询指定母猪繁殖记录，统计和比较相同胎次表现 |
| production | 查询生长及饲喂记录，计算ADG/FCR、周期变化及目标体重时间 |

用一个函数字典将工具名映射到Python函数；每轮可用工具由注册表与任务服务端白名单决定，不依赖Skill加载集合。Skill可以建议工具但不能注册、授权或执行工具。Tool用普通描述和参数Schema供模型调用，服务端不执行任意代码或模型自行声明的工具。第5.2阶段在通用工具中提供get_database_schema和execute_readonly_sql，由SQLite只读连接、Authorizer八表白名单及查询资源上限约束模型生成的SQL；业务语义见backend/semantic_schema.yaml，结构信息来自真实SQLite。

跨领域分析仍由同一个循环完成；场景入口不替模型指定固定执行路径，也不强制加载全部Skill。指标查询与计算可合并在少量领域函数中，无需单独的指标注册或单位转换框架。

必要计算口径直接写在相关函数中：

- 固定群体ADG为首末平均体重差除以天数；FCR为同期总耗料除以总增重。缺少完整周期、群体变化无法解释或分母无效时说明不能计算。
- 日末8月1日至8日的体重差对应8月2—8日耗料，不能将称重端点日期误当耗料天数。演示使用Asia/Shanghai业务日期和2026-08-15截止日。
- 每头日粗蛋白或总赖氨酸摄入量为采食kg×浓度百分数×10，单位g；多日逐日计算再汇总，不能把缺值当0。
- 出栏时间为向上取整的“目标与当前体重差÷近期ADG”，注明增重恒定假设；目标已达到返回0，ADG不为正时无法估算。
- 环境按实际样本统计；繁殖指标按有效记录计算均值并显示样本数。数据使用固定明确单位，输入单位不符时提示更正。

## 5 基础RAG与标准查询

MD/TXT直接读取文本，DOCX使用python-docx，文字型PDF使用pypdf。保留标题、来源及可获得的章节/页码，按段落或固定长度分块，将片段写入knowledge_chunks。

使用真实Embedding接口将片段向量化，写入单个FAISS索引文件及简单的向量位置到chunk_id映射。查询使用同一个Embedding模型，做向量相似度Top-K检索，返回原文片段及文档来源，按需筛选领域；不使用目录关键词匹配代替语义检索。

文档新增、修改或删除后在当前请求中直接重建整个小索引，页面显示处理中、完成或失败。重建期间不提供检索；失败时明确提示索引不可用，用户手动重建即可。没有后台索引任务、多代索引或故障恢复机制；改变Embedding模型后也直接全量重建。

来源使用普通 `[1]`、`[2]` 编号，由检索返回真实片段与来源网址，模型在相关论述处引用，前端展示对应片段。完成任务时把使用的引用信息直接存到decision_tasks，即使文档后来删除也可看旧任务引用。不增加证据管理器、复杂引用校验协议或来源核验状态系统。

标准由SQLite查询和少量Python条件判断实现，核对指标口径、单位、阶段、体重及必要适用条件。参考目标和最适范围分别解释，不作法规合规结论。测试包的25—60kg粗蛋白范围为[25,60)，60—80kg为[60,80]；90kg不自动匹配。保留边界字段即可，不设计规则表达式语言；不明确的条件提示信息不足，冲突参考不随意选取。

## 6 数据维护、前端与SSE

FastAPI按数据、知识和决策三类操作直接提供接口，不提前设计完整API契约。CSV使用标准csv库，在一次请求中完成校验和事务导入：任何错误则不写入并给出行号/原因，全部有效才提交。主键或对象+日期等唯一键重复直接提示，不创建预检、提交和导入任务流程。

唯一系统初始化入口为 `python -m backend.init_data`，读取完整统一ZIP的8类业务CSV（1279条）、8份知识摘要和6条标准，依次完成资源预检、原SQLite建表、业务导入、知识分块和标准导入、真实Embedding及FAISS构建。重复执行保留已有记录与用户修改并重建索引。仅status=ready且索引indexed时成功退出；索引失败返回非零退出码，已提交数据保留，修正后重跑同一命令。异常样本及expected_results.json仅用于测试。列名沿用包内英文表头，界面显示中文；模拟数据与说明随演示展示，不增加数据治理模块。

前端参照HTML原型保留左侧导航/历史、四场景入口、中间结果和右侧执行详情。只做三个业务页面，档案与记录、文档与标准通过各自页面内标签切换。

报告按Markdown文本展示，普通页面组件直接读取工具结果中的指标、表格和趋势数据；不让模型生成图表代码，不设计结构化报告协议。历史页读取decision_tasks原内容，不重跑模型或计算。

分析请求用fetch读取简单SSE响应，后端在实际Skill加载、工具执行、等待输入和完成时直接推送事件。首次事件包含task_id，便于补充与历史查看。连接断开后提示刷新查看已保存内容，不做事件补发或执行恢复承诺；重启时不自动继续未完成执行。SSE只负责实时展示，任务JSON负责普通保存。

## 7 简洁项目目录

以下是未来实现所需的最小目录示意，本次不创建代码目录或占位文件：

```text
xumu/
├── 文档/                         # 四份原始材料，保持原样
├── docs/设计评审/
│   ├── MVP功能需求.md
│   └── MVP技术架构设计.md
├── frontend/
│   ├── package.json
│   └── src/
│       ├── App.vue
│       ├── pages/                # 智能决策、养殖数据、畜牧知识
│       ├── components/           # 需要复用的表格、图表、引用与详情
│       └── api.ts
├── backend/
│   ├── main.py                   # FastAPI入口与接口
│   ├── db.py                     # 建表及直接数据操作
│   ├── agent.py                  # 模型调用、上下文、Loop及任务状态
│   ├── tools.py                  # 映射、参数Schema和领域函数
│   ├── knowledge.py              # 解析、分块、Embedding、FAISS
│   ├── init_data.py              # 唯一系统初始化入口：完整数据、知识、标准及FAISS
│   ├── requirements.txt
│   └── skills/
│       ├── nutrition/SKILL.md
│       ├── environment/SKILL.md
│       ├── breeding/SKILL.md
│       └── production/SKILL.md
├── runtime/                      # 实际运行后产生的SQLite、文档和索引
├── .env                          # 本地密钥与模型配置，不提交
└── .gitignore
```

以原测试方案T01—T15作为人工功能验证参考，保留少量基础计算检查和真实工具调用验证。测试包中的故障模拟等内容不作为新增工程要求；不建设多层自动化测试、性能/并发测试或自动截图系统。截图由真实操作人工采集。
