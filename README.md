# MindWeaver · 基于大模型的多源资料结构化导图生成与可视化编辑系统

对应《软件工程项目实践》立项书的核心功能模块。核心算法（TF-IDF 关键短语打分、相似度去重、树形分层 + 力导向布局、布局质量指标、字符 bigram + TF-IDF 知识点检索、引用溯源、五维可解释评测）全部用 Python 标准库实现，**本地规则链路完全离线可跑**；另有一条**四段式 AI 生成链**（骨架 → 结构 → 说明 → 实时参考链接），复用 genai-mindmap 的生成范式，接任意 OpenAI Chat Completions 兼容文本模型，**本机默认已接入 DeepSeek（`deepseek-chat` / 深度思考 `deepseek-reasoner`）**，清除配置或换机器后自动降级为本地规则并明确标注，不冒充 AI 结果。另有**可多轮追问的 AI 对话**（每轮带上最新导图大纲与选中节点自带的资料，模型可给导图修改补丁）、**知识库增删改查界面**、**三种图型就地切换**与**习题解析注释**，对应参考项目 genai-mindmap 的对话式导图使用方式。**生成一律由用户手动触发**：写一句主题 → 点「生成导图」→ 四段式 AI → 实时检索到的资料自动出现并挂到节点，生成对话按轮次可回放；**刷新页面只恢复最近一次已保存的导图，不会自动生成**，用户从检索结果里**选择性收藏**才进知识库。**V6 起参考资料来自网页搜索，知识库另成一套逻辑**：新增 DeepSeek Web Search 与 Bing 两个网页搜索源，网页结果优先占位并与学术源一起参与第 ④ 阶段挂接；导图节点上的链接统一 `origin=web_search`（带 `channel`/`search_engine`/`site_name`），`pipeline.annotate_knowledge` 与 `/api/tasks/{id}/link` 不再把知识库静态文献注入节点；反过来，网页搜索到的资料由用户在新增的「网页搜索」页选择性「⭐ 转化为知识库」，知识库 CRUD/练习/问答独立运作。**V7 起信源国内优先**：网页检索源扩为 360 搜索、必应中国、DeepSeek 网页搜索三个国内源 + Bing 国际版作境外补充，国内源在源表、排序加成、候选配额（40 条里前 24 席）、每轮必发与境外源轮换降频上全面优先；检索式用中文核心词前置的定向写法，国内加成与自身词面相关度挂钩并封顶，国内泛词页插不进队。页面「网页搜索」可选「国内优先（推荐）/ 仅国内信源 / 网页＋学术源」三档（`GET /api/references/live` 的 `scope=web|cn|all`），命中带 `domestic`/`region` 与「🇨🇳 国内信源」标签，参考链接页给出国内资料数与挂接占比；知识库仍与导图挂载链路分离。**V8 起生成初始阶段可见**：SSE 先推 `start`，再逐阶段推 `stage`（带 `index`/`elapsed`），「对话」页把每个阶段渲染成一条对话节点随生成实时逐条出现（带耗时、流式光标与自动滚动），中断时保留已完成阶段并给出「重试生成」，不再等整轮结束才回放。V4 起**资料铺满整张图**：骨架为每条一级分支给专属英文检索词，10 个方向实时检索 30 条真实资料、按分支分批交给模型挂接，再把资料不足的节点补足到每节点 3 条（实测节点覆盖率 100%）。**V5 起只挂相关的**：新增统一相关性护栏（节点词面 / 跨语言英文术语 / 分支定向 / 节点定向 / 中文词块），零证据或低于门槛的挂接一律剔除（V6 起知识库静态链接直接不再注入导图）；仍缺资料的节点用自己的英文检索词实时补检索，每条引用都带相关度与匹配依据，实测 100% 覆盖且**无一条无证据挂接**。

针对"看不到 AI 知识点里的参考链接"这一问题，系统内置按课程选题简介**七大方向**整理的 **42 个 AI 知识点、58 条真实参考链接（官方文档 35 / 论文 13 / 仓库 10）与 5 个课程参考 GitHub 项目**；导图的每个节点可挂 `source_refs` 原文出处与 `refs` 参考链接，画布上有引用角标，点击即可查看并跳转到原文/链接，导出时生成完整「参考链接」清单。生成时第 ④ 阶段还会由**国内优先的四个网页搜索源（360 搜索 / 必应中国 / DeepSeek 网页搜索 / Bing 国际版）+ 五个学术/代码公开源实时检索**（按主题与各分支定向，最多 14 个方向、40 条候选）并由模型按分支分批、按候选编号挂接真实链接；知识库不会给导图提供链接；每处挂接都要过**相关性护栏**，缺资料的节点再做节点定向补检索，不是静态清单，也不是从候选池里乱拿凑数。

## 一、快速开始（3 步）

```bash
# 1. 安装后端依赖（Python 3.10+，实测 3.13 / 3.14 均可）
python -m pip install -r requirements.txt
# 用 python -m pip，确保依赖装到下面启动用的同一个解释器

# 2. 启动服务（前端已构建好，无需 npm 即可打开界面）
python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
# Windows 可直接双击 run.bat；Linux/macOS 用 ./run.sh
# 两个脚本都会先自检依赖，缺了会自动安装 requirements.txt

# 3. 浏览器打开 http://127.0.0.1:8000
#    刷新只恢复最近一次已保存的导图（含节点资料与生成对话），不会自动跑生成
#    模型已默认配好；在青色「① AI 生成」条写主题并点「生成导图」才会触发四段式生成
```

**一句话就能出图**（画布上方青色「① AI 生成」条）：写主题/提示词 → 点「生成导图」（或回车），四段式链自动完成骨架、结构、说明与网页搜索参考链接的检索挂接；**不需要先选旧样例资料、也不需要再点一次「实时检索」**。刷新页面时只把最近一次导图原样恢复出来（节点资料、参考链接、生成对话与会话都在），**不会发起任何生成请求**；首次打开没有历史任务时画布显示引导，等用户手动触发。上传/粘贴文档时，已配置模型会自动走 AI 分析链（引文逐字核验）。

**启动提示**：若终端提示 `No module named 'fastapi'`，说明依赖不在当前 `python` 上，执行 `python -m pip install -r requirements.txt` 后重跑第 2 步即可；直接双击 `run.bat` 会自动完成这一步。国内网络可在 pip 命令后加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。

**本地资料怎么进来**（点「本地资料 / 导入（可选）」展开折叠条，复用 genai-mindmap 的「材料」输入范式 + `app/importing/` 层）：
1. **路径**：填相对/绝对路径后按 Enter 或点「生成导图」；
2. **上传文档**：点「📄 上传文档」选本地 PDF / DOCX / Markdown / TXT / HTML / 图片，自动落盘并立即解析；
3. **粘贴材料**：点「✎ 粘贴材料」，用 `#`/`##` 或缩进列表写层级，提交后走完整解析流水线并保留原文溯源；
4. **导入导图**：点「⇲ 导入导图」直接读已有导图文件（JSON / Markdown 大纲 / OPML / XMind / FreeMind / PlantUML），格式自动检测、节点重新编号、告警提示，结果标为**未保存**可继续编辑；
5. **主题**：在「中心主题」框写一句话可直接指定中心主题，不改动材料；折叠条内还有「解析生成」「AI 分析当前资料」「知识点导图」。

**AI 生成怎么进来**（青色主条，对应两个刚需）：
1. **提示词生成导图**：只写一句主题/提示词（如"用思维导图讲清 MCP 协议与 Agent 记忆"），模型直接组织知识产出整棵树，无需上传任何资料；
2. **AI 分析当前资料**：对折叠条里的文档/粘贴材料做四段式 AI 分析，节点引文必须逐字回到原文并带字符区间；已配置模型时，上传文档与粘贴材料也会自动走这条链；
3. **模型服务**：本机已预置默认配置，打开界面即可用；顶栏「模型服务」面板可查看/更换 Base URL / API Key / 模型名（可填深度思考模型），或设环境变量 `MINDMAP_LLM_MODE=model`、`MINDMAP_LLM_BASE_URL`、`MINDMAP_LLM_API_KEY`、`MINDMAP_LLM_MODEL`；页面设置优先、改完立即生效，密钥只回显打码值；
4. **深度思考**勾选后整条生成链统一使用 `MINDMAP_LLM_MODEL_DEEP` 指定的模型；生成时 SSE 实时推送「① 骨架 / ② 结构 / ③ 说明 / ④ 参考链接」阶段进度，最后一帧返回完整导图；
5. **生成对话可回放**：每次生成都把用户提示词与四段式各轮结果写成 `generation.conversation`，并在「对话」页以气泡按轮显示（含本次收到的链接清单），同时自动创建一个绑定该导图的会话，可直接接着多轮追问；`GET /api/tasks/{tid}/conversation` 也能取回。

**多轮对话、参考资料与知识库管理**：
1. **「对话」页签**：新建/切换会话、连续追问；每轮自动注入最新导图大纲（带节点 id）、选中节点的说明/原文片段/参考链接/知识点，以及最近 12 条历史消息；模型可输出 `mindmap-patch` 补丁，点「应用修改到当前导图」即改图并自动重排。选中节点后也可在「节点」页点「带入对话追问这个节点」。会话与消息落 SQLite，重启不丢。
2. **「参考链接」页签即参考资料**：生成导图就有——第 ④ 阶段**按最多 14 个检索方向**（主题 + 每条一级分支的专属英文检索词 + 通用方向）实时检索 9 个源（含 4 个网页搜索，其中国内源 3 个优先），40 条候选自动列出并优先占位国内网页结果（前 24 席）；按分支子树分批交给模型（每批只看本分支节点 + 定向候选），**每处挂接都由 `relevance.py` 复核**：节点词面、跨语言英文术语、分支定向、节点定向、中文词块至少要有可解释证据且达到相关度门槛，只凭「属于这条分支」不算相关，宁缺毋滥。未覆盖的候选、资料不足的节点都只在通过护栏的候选里补；仍缺资料的节点用**自己的英文检索词**做定向补检索，资料天生对应这个节点，且只落本节点或同分支的相关节点。同一条资料最多复用 6 个节点，避免一篇摊满。页签顶部的「资料覆盖」卡显示收到条数、有资料的节点、覆盖率、每节点平均、平均相关度与门槛、因不相关剔除数、节点定向补检索数、检索方向/挂接批次；每条引用都显示相关度与匹配依据；「网页搜索」页里的每条资料可「⭐ 转化为知识库」（新建/追加知识点）或取消收藏；知识库全库静态清单与课程参考项目折叠在「参考链接」页底部，**属于独立逻辑，不会挂到导图节点**。（本页只展示资料覆盖、挂接诊断、当前导图引用与知识库全库折叠区。）
3. **「知识点」页签即知识库管理界面**：知识库=网页搜索得来的资料 + 自己选择性转化收藏（与导图参考链接挂载链路分离）；收藏项标「⭐ 由网页搜索转化」，可照常新增/编辑/删除知识点、逐条增删改参考链接、管理方向；改动原地写回 `backend/data/ai_knowledge.json` 并立即重建检索索引。
4. **图型下拉即时切换**：切到流程图/鱼骨图只重算布局，不重新点生成、不重建节点树，节点自带的 `source_ref` / `refs` / `knowledge` / `note` 全部保留。
5. **「练习」页签**：切过去自动生成 3 道同类题；每题可「查看解析注释（不判分）」，提交后展示参考答案、解析注释、判定依据、命中关键词与查证链接。

样例可直接试：`samples/导入样例.opml`、`samples/导入样例.md`；上传/粘贴产生的临时资料落在 `backend/data/uploads/`。

界面右侧七个页签：**节点**（溯源/参考链接/关联知识点）、**对话**（生成对话回放 + 多轮追问）、**知识点**（方向筛选、检索问答、参考链接、按方向生成导图、收藏标记）、**网页搜索**（国内信源优先：360 搜索 / 必应中国 / DeepSeek 网页搜索 / Bing 国际版，三档检索范围、🇨🇳 国内信源标签、搜到的资料、选择性转化为知识库、逐源诊断、挂到当前导图）、**参考链接**（资料覆盖卡与相关性护栏诊断、国内资料/挂接占比、相关度/匹配依据、当前导图引用、知识库全库折叠区）、**练习**（3 道同类题与掌握度）、**评测**（五维雷达与可解释报告）。顶部可切换**思维导图 / 流程图 / 鱼骨图**三种图型。

**导出交互**（工具条 SVG / 大纲 / 参考链接 / 评测报告 / 雷达图 / JSON）：点击先弹出「选择保存位置」窗口再写入文件，不再新开标签页显示文本；不支持保存选择器的浏览器自动回退为普通下载。文件名自动带任务主题与格式后缀，导出期间按钮禁用并在状态栏提示进度与结果。

**画布视口操作**（`MindMapCanvas.vue`，SVG viewBox 视口变换）：默认 100% 可读比例并聚焦根节点；**滚轮**以指针为锚点缩放（1.5%–600%），**拖拽空白处平移**，拖拽节点改位置；拖拽期间全局禁用文本选择（按下时抑制 mousedown 兼容事件、挂 `mw-no-select`、清除已有选区，指针捕获 + window 松手兜底），鼠标途经侧栏文字不会被刷成蓝色高亮，松手即恢复可正常复制；工具条提供 − / ＋ / **1:1** / **适应全图** 与实时缩放百分比，右下角**全图导航小地图**显示 244 个节点分布与当前视口，点击任意位置即跳转并自动恢复到可读比例；放大后节点标签按缩放级别显示更完整文字，鼠标悬停可看全称。因演示导图内容为超宽树（约 34600 × 600，宽高比 57:1），全局适应后必然压成细线，故采用「局部可读 + 小地图定位」而非默认全局缩放。

其他常用命令：

| 用途 | 命令 |
| --- | --- |
| 命令行跑完整流水线 | `python -m backend.mindweaver.cli run samples/AI知识点导览.md --out samples/output` |
| 指定图型 | 追加 `--shape flowchart` 或 `--shape fishbone` |
| 单元测试 | `python -m unittest discover -s tests -v` |
| 综合评测脚本 | `python eval/evaluate.py` |
| 重新构建前端 | `cd frontend && npm install && npm run build` |
| 前端开发模式 | `cd frontend && npm run dev`（Vite 代理 /api 到 8000 端口） |
| 一键部署 | `bash deploy/bootstrap.sh` 或 `cd deploy && docker compose up --build` |
| 查看/更换模型 | 顶栏「模型服务」面板（无需重启）；或设 `MINDMAP_LLM_*` 五个变量后重启服务 |

**默认模型配置**：本机已配好 DeepSeek —— `base_url=https://api.deepseek.com`、`model=deepseek-chat`、深度思考 `deep_model=deepseek-reasoner`，存在 `backend/data/model_settings.json`，该文件已列入 `.gitignore` 与 `.dockerignore`，**密钥不进代码仓库、不进镜像、不随项目提交**。换机器或清掉设置后，需重新填一个 **Chat Completions 兼容的文本模型**端点（三项必填：`base_url`、`api_key`、`model`；如 `https://dashscope.aliyuncs.com/compatible-mode/v1` + `qwen-plus`），也可改用 `MINDMAP_LLM_*` 环境变量。图片/视频专用端点不能用于导图生成；不配置也能完整使用本地解析、知识点库、练习与评测，只是 AI 入口走本地兜底。面板里的「清除设置」会回到这个兜底状态。

## 二、目录结构

| 路径 | 作用 |
| --- | --- |
| `backend/data/ai_knowledge.json` | **AI 知识点库**：7 方向 / 42 知识点 / 58 条参考链接 / 5 个课程参考项目 |
| `backend/mindweaver/knowledge.py` | 知识点检索、出处问答、参考链接总表、知识点导览 Markdown 导出 |
| `backend/mindweaver/parsers.py` | 多源解析：md/txt/html/docx/pdf/图片 OCR 适配 |
| `backend/mindweaver/extractor.py` | 标题层级识别、TF-IDF 关键短语、节点树构建、**URL 参考链接抽取与继承** |
| `backend/mindweaver/dedup.py` | bigram Jaccard + TF-IDF 余弦去重、无环化 |
| `backend/mindweaver/layout.py` | 树形分层 + 力导向微调 + **三种图型** + 布局质量与覆盖率指标 |
| `backend/mindweaver/export.py` | SVG（带引用角标）、Markdown 大纲（含参考链接清单）、参考链接总表、JSON |
| `backend/mindweaver/practice.py` | 3 道同类巩固练习生成、答题判定、SQLite 掌握度追踪 |
| `backend/mindweaver/report.py` | 五维可解释评测、能力雷达 SVG、评测报告 Markdown |
| `backend/mindweaver/store.py` | SQLite 任务/参数/结构/参考链接/知识点命中/生成对话/日志持久化 |
| `backend/mindweaver/pipeline.py` | 流水线编排、AI 知识点关联（**只关联知识点与说明，不注入知识库静态链接**）、参考链接汇总、编辑后重排 |
| `backend/mindweaver/cli.py` | 命令行入口（支持三种图型与参考链接导出） |
| `backend/mindweaver/importer.py` | 外部导图导入：格式检测 + 6 种解析器表 + 统一归一化（复用 genai-mindmap `app/importing/`） |
| `backend/mindweaver/llm.py` | **模型适配层**：Chat Completions 兼容协议、`MINDMAP_LLM_*` 配置回落、密钥打码、错误分类、JSON 容错解析 |
| `backend/mindweaver/generator.py` | **四段式 AI 生成**：骨架/结构/说明/实时参考链接、5 万字全塞阈值、按支检索、引文逐字核验与 `source_ref` 字符区间 |
| `backend/mindweaver/external.py` | **V7 国内信源优先的网页搜索 + 五源实时外部检索**（`SOURCES` 国内在前：360 搜索 / 必应中国 / DeepSeek 网页搜索三个国内源 + Bing 国际版补充；arXiv/OpenAlex/Crossref/GitHub/StackExchange 学术结果），中文核心词前置的定向检索式、与自身词面相关度挂钩且封顶的国内加成、词面相关性门、去重打分、限额 40 与逐源诊断 |
| `backend/mindweaver/textutil.py` | **V12 网页文本清洗**：反复解码 `&#183;` / `&#0183;` / `&ensp;` / `&nbsp;` / `&amp;` 等 HTML 实体（含二次编码），取数入口、知识库载入/写入、练习出口三层兜底，杜绝界面乱码 |
| `backend/mindweaver/relevance.py` | **V5 相关性护栏**：词面 / 跨语言英文术语 / 分支定向 / 节点定向 / 中文词块证据，归属类证据不能单独成立，给每条引用产出相关度与可展示的匹配依据；保留 `static_judge` 供离线文献校验（知识库链接已不再注入导图） |
| `backend/mindweaver/links.py` | **网页搜索挂接参考链接**：分支定向多方向检索（14 方向 / 40 候选 / 国内信源前 24 席 + 网页结果配额 28，国内源每轮必发、境外源轮换降频）→ 相关性护栏下按分支分批模型挂接 → 只在相关候选里做覆盖兜底 → **节点定向补检索**（节点专属英文检索词）→ 可核验元数据与明确降级 |
| `backend/mindweaver/chat.py` | **AI 多轮对话**：会话/消息 SQLite、带 id 大纲与选中节点资料注入、每轮刷新 system[0]、导图补丁与应用（复用 genai-mindmap `agent/service.py` 范式）；**切换画布任务后发言以当前任务树为准并自动改绑会话**（`send(..., task_id=)`）；**V11 每轮国内优先网页实时资料进 system（答复以网络最新资料为主、知识库只作印证）**、**补丁新增分支强制挂在选中节点下**、**应用补丁后多轮定向网页检索补料，保证每个节点都有网络资料并可核验网络/知识库占比** |
| `backend/api.py` | FastAPI：59 个 REST 接口（50 个 `/api` 路径）+ SSE 流式生成（`start`/`stage`/`error`/`done` 四帧，阶段带 index/elapsed）+ 静态前端托管 |
| `backend/static/` | Vite 构建产物（已生成，开箱即用） |
| `frontend/src/App.vue` | 工作台主界面、模型服务面板、① AI 生成条（仅手动触发）、刷新恢复最近一次导图与空画布引导、本地资料折叠区、七个功能页签（含网页搜索、生成对话回放/知识库转化收藏）、编辑与撤销重做、指标面板 |
| `frontend/src/components/MindMapCanvas.vue` | SVG 画布、**viewBox 视口变换（滚轮缩放/拖拽平移/适应全图）**、全图导航小地图、拖拽折叠、**引用/知识点角标** |
| `tests/` | 182 项单元测试，覆盖解析/抽取/去重/布局/流水线/知识点/练习/评测/模型适配/四段式生成/实时检索与全量挂接/生成对话回放/检索资料收藏/知识库 CRUD/多轮对话/图型切换/**分支定向检索、分批挂接与节点覆盖率兜底**（`test_reference_coverage.py`）/**相关性护栏、静态链接过滤、节点定向补检索与说明阶段检索词串联**（`test_relevance_guard.py`）/**网页搜索源解析、知识库与导图参考链接分离**（`test_web_search_separation.py`）/**国内信源排序加成、定向检索式、国内配额与三档 scope**（`test_domestic_priority.py`）/**生成初始阶段的 SSE 开始帧、阶段对话节点与中断帧**（`test_stream_chat.py`）/**修改节点挂到指定节点、答复实时网页资料护栏、补丁后全节点网络资料覆盖与知识库占比**（`test_chat_web_patch.py`）/**HTML 实体解码、网页命中标题/摘要/链接清洗、知识库载入写出与练习题目无乱码**（`test_entities.py`）/**导出附件响应头、中文文件名与雷达图内联/下载双模式**（`test_export_download.py`） |
| `eval/` | 人工标注小样本评测集与综合评测脚本 |
| `samples/` | 演示资料（`软件工程导论.md`、`AI知识点导览.md`）与流水线输出 |
| `deploy/` | Dockerfile、Compose 与一键部署脚本 |

## 三、「哪个文件用了什么新概念」对照表

| 立项书技术点 | 落地文件 | 实现说明 |
| --- | --- | --- |
| 多格式解析与中间表示 | `parsers.py` / `models.py` | `Block` 带 kind/level/position/page/font_size，位置信息用于溯源 |
| 图片 OCR 可选适配层 | `parsers.py::parse_image` | Pillow + pytesseract，未安装时给出明确安装指引 |
| 标题层级识别 | `extractor.py::infer_level` | Markdown `#`、编号、`docx` 样式、PDF 字号相对分档 |
| 关键短语抽取 | `extractor.py::key_phrase` | 句子级 TF-IDF 打分取信息量最高句，去停用字 |
| 规则/模型双策略 | `extractor.py::build_tree` | `rule` 离线兜底；`model` 保留可选抽取适配接口 |
| **参考链接抽取与逐节点继承** | `extractor.py::extract_refs` / `_propagate_refs` | 从资料抽 URL（论文/仓库/文档分类），同一章节要点继承链接 |
| 相似度去重与合并日志 | `dedup.py::merge_similar` | 0.55×bigram Jaccard + 0.45×余弦，同层合并并上移子节点 |
| 无环节点树 | `dedup.py::ensure_acyclic` | 路径检测切断回边 |
| **AI 知识点关联** | `pipeline.py::annotate_knowledge` | 字符 bigram + TF-IDF 余弦把节点标签匹配到 42 个知识点 |
| **离线知识点问答** | `knowledge.py::answer` | 返回命中知识点、证据片段与真实参考链接，无在线模型 |
| 树形分层布局 | `layout.py::tree_layout` | 子树跨度自底向上测量，父节点居中于子树 |
| **三种图型** | `layout.py::_place_flowchart` / `_place_fishbone` | 流程图单列纵向 + 层级缩进；鱼骨图主干 + 骨刺，递归覆盖任意深度 |
| 力导向微调 | `layout.py::force_refine` | 同层斥力 + 带顺序保护的父子弹簧 + 最小间距硬约束 |
| 交叉边/重叠率优化 | `layout.py::quality_metrics` | 全局矩形重叠、同父子层 x 序逆序对、几何相交诊断、深度偏差、画布利用率 |
| 节点—原文双向溯源 | `models.py::Block.source_ref` | 右栏展示来源文件、位置、页码与原文片段 |
| **引用覆盖率 / 知识点覆盖率** | `layout.py::quality_metrics` | 量化"有多少节点可查证"，对齐 genai-mindmap 的引用覆盖率思路 |
| **参考链接清单导出** | `export.py::to_references_markdown` | 汇总去重链接 + 5 个课程参考项目及可借鉴点 |
| 交互式编辑与撤销重做 | `App.vue`、`api.py::edit_nodes` | 结构快照历史栈；编辑后整体提交并自动重排 |
| **多模态资料输入** | `api.py::upload_document` / `submit_text` / `App.vue` | 上传文档、粘贴材料、主题覆盖中心主题；复用 genai-mindmap 的「材料」输入范式 |
| **外部导图导入** | `importer.py::parse_import` | detect → PARSERS → normalize，6 种格式、只解析不落库（dirty）、告警与 500 节点限额 |
| **四段式 AI 生成** | `generator.py::generate_tree` | 骨架 → 结构 → 说明 → 实时参考链接；`FULL_TEXT_MATERIAL_CHARS=50_000` 全塞/按支检索分岔；纯提示词生成与文档 AI 分析共用一条链 |
| **网页搜索实时参考链接** | `external.py` / `relevance.py` / `links.py` | **V6 网页搜索源**：DeepSeek Web Search 工具 API + Bing 网页结果页解析，命中带 `kind=web`/`search_engine`/`site_name`，网页结果优先占位；知识库静态文献绝不注入导图节点，网页资料由用户选择性转化收藏。**V7 国内信源优先**：源表扩为 360 搜索 / 必应中国 / DeepSeek 网页搜索三个国内源 + Bing 国际版补充，`_focus_queries` 中文核心词前置、`domestic_bonus` 与自身词面相关度挂钩且封顶、`DOMESTIC_QUOTA=24` 优先占位、国内源每轮必发而境外源轮换降频，`scope=web|cn|all` 三档，命中与引用都带 `domestic`/`region`。九源并发联网检索、词面相关性门（中文前缀 3 字 / 英文整词 / 跨语言放行）、去重打分、逐源诊断；**V4 覆盖策略**：骨架给每条分支专属英文检索词 → 最多 14 个方向并发（GitHub/arXiv 隔方向轮换以避限流）、每分支配额 5 条、候选 40 条 → 按分支子树分批交给模型（每批 36 节点 / 14 候选）→ 节点清单不截断、每节点上限 3 条；**V5 相关性护栏**：说明阶段为每个节点产出英文检索词，所有挂接（模型/自动补挂/覆盖兜底）统一过 `relevance.judge`（相关度门槛 1.0，模型档 0.5），零证据、只凭分支归属、跨分支/跨节点定向一律剔除，同一资料最多复用 6 个节点；仍缺资料的节点用自己的英文检索词做定向补检索（最多 40 节点 / 6 并发 / 同分支相关节点可复用）。模型只能按候选 `rank` 挂接，越界编号一律剔除；链接带 `origin=web_search`/`channel`/搜索引擎/来源/检索词/分支/模型/时间/理由/**相关度与匹配依据**，返回平均相关度、剔除数与定向补检索诊断 |
| **模型适配层与配置回落** | `llm.py::resolve` / `chat` | OpenAI Chat Completions 兼容；页面设置 → 环境变量逐字段回落，密钥打码回显，401/404/429/断连分类文案，JSON 围栏与尾随逗号容错 |
| **引用逐字护栏** | `generator.py::_find_quote` / `_to_nodes` | quote 必须在原文逐字命中才写 `source_ref`（字符区间 + snippet），对不上就不写引用，不伪造可核验数据 |
| **SSE 流式阶段进度** | `api.py::generate_stream` + `api.ts::generateStream` | 生成中按「① 骨架 / ② 结构 / ③ 说明」逐帧推送，最后一帧返回完整任务，界面不转圈等到底 |
| **画布视口变换与全图导航** | `MindMapCanvas.vue` | zoom = 屏幕像素/世界单位、center = 视口世界坐标；滚轮以指针为锚缩放、空白拖拽平移、适应全图、小地图点击定位并自动放大、标签随缩放级别展开 |
| **AI 多轮对话** | `chat.py::send` / `build_messages` | 复用 genai-mindmap 的 `selection_text` / `outline_text` / `_refresh_outline`：messages 累积多轮、system[0] 每轮用最新树重建、选中节点资料随轮注入、模型输出 `mindmap-patch` 可一键应用到导图；发言时带上当前画布 `task_id`，与会话原绑定不一致则以当前树为准并自动改绑（`ChatStore.set_task`），上下文返回 `rebound` |
| **知识库增删改查** | `knowledge.py::add_item` 等 / `App.vue` | 知识点、参考链接、方向的增删改查界面；原地持久化 JSON 并重建 TF-IDF 索引，检索/练习/评测立即生效 |
| **图型就地切换** | `api.py::change_shape` / `store.py::update_shape` | 只换 `params.shape` 与布局，不重建节点树，节点资料与溯源全部保留；前端下拉即触发 |
| **习题解析注释** | `practice.py` / `App.vue` | 题库自带 explanation 注释可展开查看（不判分），作答后返回参考答案、解析、判定依据、关键词命中与查证链接 |
| **巩固练习与掌握度** | `practice.py` | 规则模板生成 3 道同类题、关键词覆盖判定、SQLite 掌握度统计 |
| **五维可解释评测** | `report.py` | 分数/权重/命中依据/改进动作 + 能力雷达 SVG + 报告导出 |
| 任务与参数持久化 | `store.py` | SQLite 保存输入、参数、结构、布局、指标、参考链接、生成对话（`generation_data`）与日志；对话会话另存 `chat.db` |
| 前后端实时交互 | `api.py` + `frontend/src/api.ts` | 59 个 REST 接口 + 1 条 SSE 生成流，Vite 开发模式代理 `/api` |
| **生成对话回放** | `generator.py::generate_tree` / `api.py::task_conversation` | 用户提示词 + 四段式各轮结果写成 `generation.conversation`（含收到的链接清单），生成时自动建 chat 会话作为首轮，界面按轮次气泡展示 |
| **网页搜索资料选择性转化收藏** | `knowledge.py::collect_hit` / `App.vue` | 知识库是独立逻辑：只接受网页搜索候选的 URL；用户点「⭐ 转化为知识库」后新建知识点或追加到已有知识点，带 origin/来源/时间/摘要元数据，可照常增删改查，且不会反向挂到导图 |

## 四、AI 知识点与参考链接（重点）

`backend/data/ai_knowledge.json` 按课程选题简介的七大方向各整理 6 个知识点：AI智能体与智能工作流、智能知识库与信息处理、AI赋能软件工程、计算机视觉与智能感知、智能嵌入式与物联网应用、多模态智能与生成式应用、AI+行业与创意应用。每个知识点含说明、关键技术、难度、前置/关联知识点与**可点击的真实参考链接**（如 [ReAct](https://arxiv.org/abs/2210.03629)、[RAG](https://arxiv.org/abs/2005.11401)、[MCP](https://modelcontextprotocol.io/)、[ByteTrack](https://arxiv.org/abs/2110.06868)、[OpenCV](https://docs.opencv.org/)、[FastAPI](https://fastapi.tiangolo.com/) 等）。

同时标注了 5 个**课程参考 GitHub 项目**及其可借鉴能力：

| 项目 | 可借鉴点（节选） |
| --- | --- |
| [DebateForge](https://github.com/bingqilin456/DebateForge) | BYOK 模型配置、SSE 流式、五维雷达与深度复盘、ELO 匹配、评测集量化 |
| [Bababoi-Learning-Machine](https://github.com/plmt3742/Bababoi-Learning-Machine) | 一道错题变三道同类题、掌握度追踪、图片识题、LLM_MOCK 离线兜底 |
| [Lyceum](https://github.com/skwdng/Lyceum) | 评分口径可解释、AI 引用护栏、盲评表与人工标注回收、六维能力雷达 |
| [Labor-Law-AI-Advisory-System](https://github.com/0623som7/Labor-Law-AI-Advisory-System) | 法条 RAG 问答、回答附出处引用、配置分档 |
| [genai-mindmap](https://github.com/c3502419401-chen/genai-mindmap) | 节点 `source_refs` 引用角标可点回原文、引用覆盖率量化、三种图型、**三段式生成（骨架/结构/说明）**、**50k 字全塞阈值与按支检索**、**外部五源实时检索与相关性门**、**Chat Completions 模型设置面板与 SSE 流式进度**、`importing/` 导入层、撤销栈 |

界面「知识点」页签可选中任一知识点查看其参考链接与可借鉴点，也可用离线问答检索；「网页搜索」页签**生成导图即自动列出本次网页搜索收到的真实资料**（可重新检索、切换「国内优先（推荐）/ 仅国内信源 / 网页＋学术源」三档范围、挂到当前导图），每条可「⭐ 转化为知识库」或取消收藏；「参考链接」页签是挂接诊断、当前导图引用（网页链接带搜索引擎/来源/模型/时间/理由/关联节点标签），知识库全库 58 条链接与 5 个项目折叠在底部，不参与导图挂载；导出「参考链接」得到完整清单 Markdown（含来源标注）。

## 五、真实运行结果

以下数字均由本项目在本机实际执行采集，与 `samples/output/metrics.json`、`eval/result.json` 一致。

**单元测试**：`python -m unittest discover -s tests -v` → **182 项全部通过**（含 `test_llm.py` 配置回落/密钥打码、`test_generator.py` 四段式调用链/引文逐字核验、`test_external_links.py` 相关性门/编号护栏/挂接元数据/降级路径，`test_live_collection.py` 自动挂接/root 可挂/生成对话回放/收藏与恢复，`test_reference_coverage.py` 分支定向检索/分批挂接护栏/节点覆盖/同资料复用上限/骨架检索词与刷新方向复用，`test_relevance_guard.py` 跨分支跨节点护栏/跨语言术语/无证据剔除/知识库与导图链接分离/节点定向补检索/说明阶段检索词串联、`test_web_search_separation.py` 网页搜索源解析/范围默认值/收藏转化/知识库不注入导图、`test_domestic_priority.py` 国内源表顺序/中文核心词前置检索式/加成封顶与相关度挂钩/国内配额与三档 scope/国内统计透传、`test_chat.py::TestTaskRebind` 切换画布任务后以当前树为准并自动改绑会话/补丁节点 id 可被大纲解析、`test_stream_chat.py` SSE 开始帧/阶段节点 index 与 elapsed/材料与深度模式标记/中断帧带最后阶段、`test_chat_web_patch.py` 补丁 parent 规范化（root/无效/其它分支一律改挂选中节点）/实时网页资料过滤与国内优先/补丁后定向补检索与多轮短词兜底/全节点网络资料覆盖与知识库占比，`test_entities.py` 命名/数字/二次编码实体解码、Bing 页解析与命中清洗、知识库载入写出与收藏、练习题目与判定结果无乱码，`test_export_download.py` 附件响应头/RFC 5987 中文文件名/五种导出与雷达图内联-下载双模式，以及知识库 CRUD、多轮对话、图型切换与习题解析）。

**命令行流水线**（`samples/AI知识点导览.md`，320 个中间块）：

| 指标 | 结果 |
| --- | --- |
| 节点 / 边 | 244 / 243 |
| 节点重叠对数 / 重叠率 | 0 / 0.0 |
| 交叉边 | 0 |
| 画布利用率 | 0.0839 |
| 参考链接 | 75 条（引用覆盖率 0.9344） |
| 关联 AI 知识点节点 | 76 个（覆盖率 0.3115） |
| 输出文件 | `structure.json`、`layout.json`、`mindmap.svg`、`outline.md`、`references.md`、`knowledge_hits.json`、`metrics.json` |

**综合评测**（3 份人工标注样本 + 12 条知识点检索查询，`eval/result.json`）：

| 指标 | 结果 |
| --- | --- |
| 层级准确率 / 父子关系准确率 | 1.0 / 1.0 |
| 重叠率 / 平均交叉边 | 0.0 / 0.0 |
| 重复生成一致率 | 1.0 |
| 知识点检索 top1 准确率 | 1.0（12/12） |
| 引用覆盖率 / 知识点覆盖率 | 0.9344 / 0.3115 |
| 三图型布局一致性 | 1.0（mindmap / flowchart / fishbone 均无重叠无交叉） |
| 五维评测报告总分 | 0.8885（结构 1.0、溯源 0.9672、布局 1.0、知识关联 0.3115、可用性 1.0） |

**API 端到端验证**（`http://127.0.0.1:8000`）：59 个 REST 操作（50 个 `/api` 路径）全部返回 200，包括健康检查、任务生成/查询/编辑/关联/图型切换、模型状态与设置/连接测试、**提示词生成 / 文档 AI 分析 / SSE 流式生成**、知识点检索问答与**增删改查 / 检索资料收藏**、参考链接总表、**实时检索 / 导图链接刷新 / 生成对话回放**、**多轮对话与导图补丁应用**、练习生成与判定、掌握度、五维报告、雷达图、SVG/大纲/JSON/参考链接导出与静态首页。

**四段式 AI 生成实测**：
- **真实 DeepSeek 默认配置**（`deepseek-chat`，2026-12-21）：连接测试返回「可用」；纯提示词「用思维导图讲清 MCP 协议与 Agent 记忆检索」9 秒生成 8 个一级分支 / 63 节点并批量补写说明；文档 AI 分析「软件需求工程」6 秒生成 42 节点，其中 **12 个引文逐字命中原文**（如 `source_ref {position: 26, end: 60, snippet: "需求获取是软件工程的第一个阶段…"}`），引用覆盖率 0.293，未命中的引文一律不写；SSE 流推送 6 个阶段帧 + 1 个完整导图帧（67 节点）；`deepseek-reasoner` 深度思考档单独连通性验证通过；密钥只以 `sk-2ce****4bb9` 打码回显。
- **本地 OpenAI 兼容 mock 端点**（不消耗真实 Key，用于异常路径与断言）：3 次模型调用依次产出骨架 4 支 → 结构 13 节点 → 说明批量补写，SSE 推送 6 个阶段帧；文档分析时 quote `"需求获取"` 逐字命中原文并生成 `source_ref {position: …, end: …, snippet: "需求获取"}`；密钥以 `sk-moc****7890` 形式回显。
- **第 ④ 阶段真实 DeepSeek 实测**（2026-12-22）：主题「MCP 协议与 Agent 记忆检索」20 秒完成四段式，100 节点；3 个检索方向 × 5 个公开源拿到 36 条候选、29 条过相关性门、8 条入选，模型挂接 **23 条实时参考链接**（去重 8 条，全部 `origin=ai_live` 且带来源/模型/时间/关联节点）；阶段进度依次出现「④ 参考链接」三条，未配置模型或检索无命中时明确回落内置知识点库。
- **V4 资料覆盖真实 DeepSeek 实测**（2026-12-22）：主题「AI Agent 框架与 MCP 协议」32.4 秒完成四段式、71 节点；**10 个检索方向**（主题 + 7 条分支专属英文检索词 + 2 个通用词）拿到 204 条原始候选、195 条过相关性门、30 条入选（22 条带分支定向，五源均有命中：OpenAlex 21 / StackExchange 4 / arXiv 2 / GitHub 1 / Crossref 2）；按 6 个分支分批挂接，模型 151 处 + 候选补挂 7 处 + 覆盖补足 55 处 = **213 处挂接**，**71/71 节点有资料、每节点 3 条、覆盖率 100%**；`POST /api/tasks/{tid}/references/refresh` 复用上次的 10 个方向，25 秒新增 70 处挂接且覆盖率仍 100%。
- **V5 相关性护栏真实 DeepSeek 实测**（2026-12-22）：主题「AI Agent 框架与 MCP 协议」56 秒完成四段式、97 节点；14 个检索方向拿到 215 条原始候选、155 条过门、56 条入选（43 条分支定向），说明阶段给出 29 个节点专属英文检索词；**240 处挂接全部带 `relevance` / `match` 元数据，平均相关度 2.709（门槛 1.0），无一条无证据挂接、无一条无关静态知识库链接**，因不相关剔除 11 处；14 个缺资料节点做定向补检索、挂接 45 处，**97/97 节点有资料、每节点 2–3 条、覆盖率 100%**。V4 同样口径下曾有约 60% 挂接与节点标签零词面重合；V5 用可解释证据替代了「从候选池里硬凑」。刷新接口复用 14 个方向与节点检索词，21.5 秒挂载 89 处、覆盖率仍 100%、平均相关度 2.976。
- Chrome Headless + CDP 实测「模型服务」面板四个字段与打码回显、提示词生成、AI 分析当前资料、阶段进度与左栏 AI 生成信息全部可用。

**资料输入与导入实测**（Chrome Headless + CDP 触发真实点击与文件选择）：粘贴材料 → 生成 6 节点导图且来源变为 `*_粘贴资料.md`；主题输入 → 根节点标签变为「我的课程主题」；导入 `samples/导入样例.opml` → 11 节点、来源「导入样例.opml（OPML）」、状态标为未保存。六种导入格式（OPML / PlantUML / FreeMind / Markdown 大纲 / JSON / XMind）接口均返回 200，上传文档与主题覆盖亦实测通过。

**新功能 CDP 实测**（Chrome Headless，1600×900）：图型下拉 `mindmap→fishbone→mindmap` 状态栏显示「已切换为 fishbone，244 个节点及其资料全部保留」，画布 244 节点无需重新点生成；选中节点后「节点自带的资料」块显示原文片段、链接数、知识点数与「带入对话追问」入口；「对话」页签新建会话并连续追问两轮 → 4 条消息气泡，本轮上下文显示 `deepseek-chat` / 大纲 244 节点 / 选中节点 n1 与其原文片段；「知识点」页新增 K43 → 改名 → 删除，参考链接 2→3→2 条，知识库统计回到 42 个知识点 / 58 条链接；「练习」页展开解析注释、提交判定后出现完整解析块（参考答案 + 解析注释 + 判定依据）。真实 DeepSeek 多轮对话实测：模型能复述上一轮问题并引用节点原文片段，说明选区与历史注入生效；补丁应用后节点 244→245 且原 `source_ref` 保留。

**AI 实时参考链接 CDP 实测**：「参考链接」页签输入 `model context protocol agent memory` → 实时检索返回 8 条候选、5 个逐源诊断标签（25 候选 → 20 过门 → 8 入选）；点「检索并挂到当前导图」后挂载 24 条、当前导图引用 75 → 83 条、「AI 实时」标签 9 个，挂接诊断卡显示 `ai_live / deepseek-chat / 检索方向`；`POST /api/tasks/{tid}/references/refresh` 实测 5.9 秒挂载 11 条、去重 7 条实时链接并持久化到结构与参考链接总表。

**V4 资料覆盖 CDP 实测**（Chrome Headless，1680×950；当时版本为启动即生成，V10 起改为手动触发）：状态栏「AI 四段式生成：82 个节点…实时资料 30 条挂 246 处（覆盖 82/82 节点，每节点 3 条）」；「参考链接」页显示资料覆盖卡（30 条 / 82÷82 / 100% / 每节点 3 条 / 10 方向 ÷ 7 批次）、30 条候选（26 条带「定向·分支」标签）、40 个逐源诊断标签与「模型 198 / 候选补挂 0 / 覆盖补足 48」挂接诊断；「对话」页 11 轮生成对话气泡正常回放，节点角标显示资料数。

**V5 相关性护栏 CDP 实测**（Chrome Headless，1680×950；当时版本为启动即生成，V10 起改为手动触发）：状态栏「AI 四段式生成：94 个节点…实时资料 71 条挂 231 处（覆盖 94/94 节点，每节点 2.46 条）」；「参考链接」页资料覆盖卡显示 71 条 / 94÷94 / 100% / 每节点 2.46 条 / **平均相关度 3.145（门槛 1）** / **因不相关剔除 2 处** / **节点定向补检索 47 处 / 16 节点** / 14 方向 ÷ 7 批次；71 条候选带定向与「节点定向补检索」标签、49 个「相关度」标签、155 行匹配依据、116 个逐源诊断标签；「对话」页 12 轮生成对话气泡正常回放。
**V6 网页搜索 / 知识库分离真实实测**（2026-12-22）：默认主题「AI Agent 框架与 MCP 协议」65.3s 完成四段式、90 节点；14 个方向 × 7 个源（含 2 个网页搜索）拿到 1036 条原始候选、433 条过门、120 条入选（**网页结果 68 条**：DeepSeek Web Search 62 / Bing 6）；228 处挂接**全部 `origin=web_search`**（网页通道 138 / 学术通道 90），90/90 节点有资料、每节点 2.53 条、平均相关度 3.094，无一条知识库静态链接。`GET /api/references/live` 默认只走网页搜索源（16 候选 → 16 过门 → 8 入选），`POST /api/knowledge/collect` 用 Bing 网页命中新建知识点 K43 后导图引用仍只有 `web_search`；刷新接口 36.9s 挂载 96 处、40 条候选中 31 条网页结果、覆盖率 100%。CDP 实测：7 个页签（新增「网页搜索」）、左栏「网页搜索 96 条 / 覆盖 100%」、网页搜索页 96 条资料与 96 个「⭐ 转化为知识库」、逐源诊断 `DeepSeek 网页搜索 ok 8 · 0.54s`，参考链接页 54 个「网页搜索」标签与相关度标签。

**V7 国内信源优先真实实测**（2026-12-24，默认主题「AI Agent 框架与 MCP 协议」）：87.06s 完成四段式、85 节点；14 个方向 × 9 个源（含 4 个网页搜索，国内源 3 个优先）拿到 1129 条原始候选、471 条过门、**124 条去重后真实资料**，其中国内站点 45 条、挂接国内资料 70 处（**挂接占比 32%**）；按 7 个分支分批挂接 + 21 个缺资料节点的定向补检索，共挂 **216 处**（模型 111 / 候选补挂 7 / 覆盖补足 38 / 节点定向 60），**85/85 节点有资料、覆盖率 100%**、每节点 2.54 条、平均相关度 3.082，因不相关剔除 18 处，无一条知识库静态链接；最终 48 条唯一引用带 `domestic`/`region` 标记（国内 16 / 境外 32），网页通道 42 / 学术通道 6。`GET /api/references/live` 三档 `scope=cn|web|all` 实测（查询「MCP 协议 Agent 框架」）分别返回 19 条（国内 8 / 0.421，3 源）、19 条（国内 7 / 0.368，4 源）、40 条（国内 8 / 0.2，9 源），均带 `domestic_count`/`domestic_ratio`/`domestic_priority`/`channel`/`knowledge_base_separate` 与逐源诊断，且国内站点排在结果最前，前端「网页搜索」页提供「国内优先（推荐）/ 仅国内信源 / 网页＋学术源」三档与「🇨🇳 国内信源」标签，参考链接页显示国内资料数与挂接占比；知识库仍只由用户「⭐ 转化为知识库」产生。

**V8 生成初始阶段流式对话 CDP 实测**（2026-12-25，Chrome Headless 1680×950）：手动触发生成期间「对话」页生成对话卡片保持「正在流式生成」标记，T+2s 为 6 个对话节点（开始 / ① 骨架 ×2 / ② 结构），T+12s 增至 9 个（新增「已写出 90 个节点」「③ 说明」「④ 参考链接」），节点带阶段 chip 与耗时（0.01s / 1.42s / 10.63s / 14.2s），最后一条带流式光标并自动滚到底；真实 SSE 首帧为 `start`（主题、图型、深度模式、材料标记与四阶段清单），随后 `stage` 帧带 `index`/`elapsed`，完成后 `done` 帧回填完整对话。左栏同步显示「● 四段式生成中，对话页实时显示各阶段（N 节点）」。

**跨任务追问改绑实测**（2026-12-24，真实 DeepSeek）：会话原绑定 96 节点任务，当前画布为 84 节点鱼骨图任务；把选中节点 `chat_a0b1e3cb`（Prompts 提示模板原语，对话补丁新增节点）带入发言后，`context` 返回 `rebound=true`、`task_id` 切到当前任务、`node_label=Prompts 提示模板原语`、`outline_nodes=84`，模型正确引用该节点并给出资料出处；第二轮不再传 `task_id` 时 `rebound=false`、上下文仍为当前任务，并能识别兄弟节点 `chat_8c7f9f7c`（生命周期收尾与关闭）。

**V9 三栏布局与对话输入区 CDP 实测**（2026-12-25，Chrome Headless 1869×724）：`.body` 网格行高锁定为 `minmax(0, 1fr)` 后三栏高度均为 639px、与容器一致，右栏 `scrollHeight 1020 / clientHeight 639` 自行滚动，底部状态栏回到视口最下沿（y=693）而不再压住对话页；对话输入区吸附右栏底部，滚动到任意位置 `elementFromPoint` 都命中输入框本身，输入框与状态栏无重叠，状态栏长文本单行省略并可用 `title` 查看完整内容。

**V10 刷新只恢复、生成手动触发 CDP 实测**（2026-12-25，Chrome Headless 1869×724）：连续两次刷新，`Network.requestWillBeSent` 收集到的 API 请求完全一致且全为读取类（`/api/tasks` → `/api/tasks/{id}` → `/api/tasks/{id}/conversation` → `/api/chat/sessions/{sid}` 等 12 条），**生成类请求 0 条**；两次都恢复最近一次导图（79 节点 / 50 条参考链接）、12 条生成对话回放气泡、2 条会话消息与已选中会话，状态栏显示「已恢复上次导图…」，提示词输入框为空、无「正在流式生成」标记。手动填入主题点「生成导图」后才有 `/api/generate/stream` 请求，随即出现「正在流式生成」与逐阶段对话节点（开场 6 节点、推进到 ② 结构），完成后 85 节点；验证产物与关联会话已清理，任务列表回到 20 条基线。

**V11 修改节点与网页补料 API 实测**（2026-12-25，真实 DeepSeek + 真实网页搜索）：选中节点 `n_ai_1 交易基本信息` 发言，`context` 返回 `live_hits=4 / live_domestic=4 / web_primary=true`，答复带 4 条国内最新网页资料 URL；把 `parent=root` 的补丁应用并传 `node_id=n_ai_1`，服务端返回 1 条位置校正说明并把新节点挂到 `n_ai_1.children`，新节点即时获得网页搜索资料（如「Query Order_API Dictionary|WeChat Pay Open Platform」），`web_search` 统计 `coverage=1.0 / covered_nodes=35 / node_count=35 / web_refs=79 / kb_refs=0 / web_ratio=1.0 / kb_ratio=0.0`；验证会话与新增节点已清理，任务列表回到 20 条基线、该任务恢复 31 节点。

**前端构建**：Vite 6.4.6，16 个模块，产物 `index.html` 0.49 kB、CSS 13.57 kB、JS 162.15 kB，输出到 `backend/static/`。

**V12 乱码修复与官方名称统一**（2026-12-25）：网页搜索源的标题/摘要常带 `&#183;`（·）、`&#0183;`、`&ensp;`、`&nbsp;`、`&amp;`，经「网页搜索 → 知识库收藏 → 巩固练习」一路泄漏到界面，形成截图里的乱码。现在 `textutil.decode_entities` 在 `external._clean`/`_hit` 取数入口解码（最多 3 轮，兼容 `&amp;#183;` 二次编码），`KnowledgeBase` 载入、写入、收藏与 `PracticeEngine` 出口再各兜一层；历史 `ai_knowledge.json`、`chat.db`、`tasks.db` 已一次性迁移清洗（49 行 / 111 个字段、14 条会话消息），并把 K43 名称补全为完整标题。真实接口复测：`/api/knowledge/K43`、`/api/practice/generate`、`/api/practice/check`、`/api/references/live?scope=cn` 全部无实体残留。

**官方项目名称统一**：前端品牌副标题、页面 `<title>`（`frontend/index.html` 与 `backend/static/index.html`）、README 标题与三份 docx 表格统一为 **「MindWeaver 基于大模型的多源资料结构化导图生成与可视化编辑系统」**，旧的产品副标题与简写页面标题不再出现。

**V13 导出改为「选择目录下载」**（2026-12-25）：原先 `window.open(..., '_blank')` 会把 SVG / Markdown / JSON 当成网页显示在新标签页。现在后端所有导出接口统一返回 `Content-Disposition: attachment`（ASCII `filename` 兜底 + RFC 5987 `filename*=UTF-8''` 中文原名，文件名含任务主题与格式，如 `MindWeaver_XX主题_导图.svg`），直接访问接口 URL 也是下载；`/api/tasks/{id}/radar` 默认仍内联供页面 `<img>` 展示，加 `?download=1` 才作为附件。前端 `doExport` 优先用 `showSaveFilePicker` 在点击手势内弹出「选择保存位置」窗口，选完目录再 `fetch → createWritable → write` 写入；用户取消走 `AbortError` 不报错、不支持或被调用策略禁用时回退 `a[download]` 普通下载并在状态栏提示开启浏览器「下载前询问保存位置」。导出按钮新增「雷达图」，全部按钮在导出中禁用并给出状态提示。**CDP 实测**：点击「SVG」触发 `Browser.downloadWillBegin`，落盘 `MindWeaver_AI 主题生成：原神大纲_导图.svg`（42 896 字节），无新标签页、无 `window.open` 事件，状态栏显示「已下载…」；`showSaveFilePicker` 三种 MIME/扩展名参数在用户手势下均合法（无 TypeError）。

**画布交互实测**（Chrome Headless + CDP 触发真实事件）：初始 100%（viewBox 852×613）→ 滚轮放大 118%（722×519）→ 拖拽平移视口偏移 → 适应全图 2%（34961×25154）→ 点击小地图自动恢复 100% 并定位到目标分支，标签清晰可读；＋/1:1 按钮复位正常。**拖拽禁选专项实测**：从画布空白按下拖到左栏文字区域，拖拽中 `body.mw-no-select` 全程保持、选中文本长度 0、viewBox 平移生效，松手后 class 清空；节点拖动与小地图拖动同样为 0 选中；拖拽期侧栏 `user-select:none`、松手后 `auto`，画布常态 `none`，`selectstart` 被拦截。

## 六、REST API 一览（59 个）

| 分类 | 方法 | 路径 | 说明 |
| --- | --- | --- | --- |
| 系统 | GET | `/api/health` | 健康检查（含知识库统计） |
| 资料输入 | GET | `/api/formats` | 支持的 11 种资料格式与 6 种导图导入格式 |
| 资料输入 | POST | `/api/upload` | 上传本地文档（multipart），落盘后返回可直接生成的路径 |
| 资料输入 | POST | `/api/text` | 粘贴材料文本 → 临时 Markdown 资料 |
| 资料输入 | POST | `/api/import` | 导入外部导图（检测格式 → 解析 → 归一化 → 布局），结果标为未保存 |
| 知识点 | GET | `/api/knowledge/stats` | 知识点/方向/参考链接/项目统计 |
| 知识点 | GET | `/api/knowledge/directions` | 七大方向与知识点数 |
| 知识点 | GET | `/api/knowledge` | 按 direction/query/difficulty 筛选 |
| 知识点 | GET | `/api/knowledge/{id}` | 知识点详情（含关联项与参考项目） |
| 知识点 | GET | `/api/knowledge/{id}/related` | 前置与关联知识点 |
| 知识点 | POST | `/api/knowledge/answer` | 离线检索式问答（含证据与参考链接） |
| 参考链接 | GET | `/api/references` | 全库 58 条链接 + 5 个课程参考项目 |
| 参考链接 | GET | `/api/references/markdown` | 参考链接总表 Markdown（附件下载） |
| 参考链接 | GET | `/api/projects` | 课程参考项目清单 |
| 网页搜索 | GET | `/api/references/live?query=&limit=&scope=` | **国内信源优先的网页搜索**（`scope=cn` 只走 360 搜索 / 必应中国 / DeepSeek 三个国内源；默认 `scope=web` 加 Bing 国际版补充且国内站点排序优先；`scope=all` 才加学术源），返回 `domestic_count`/`domestic_ratio`/`domestic_sources` 与逐源诊断、不需模型（`limit` 默认 40、上限 40） |
| 练习 | POST | `/api/practice/generate` | 由知识点生成 3 道同类题 |
| 练习 | POST | `/api/practice/check` | 作答判定并更新掌握度 |
| 练习 | GET | `/api/practice/mastery` | 掌握度明细与统计 |
| 练习 | GET | `/api/practice/{id}/markdown` | 练习题 Markdown（附件下载） |
| 模型服务 | GET | `/api/model/status` | 配置状态（密钥只回打码值）、模式与环境变量名 |
| 模型服务 | POST | `/api/model/settings` | 页面内保存 Base URL / Key / 模型名，逐字段回落环境变量、立即生效 |
| 模型服务 | POST | `/api/model/settings/clear` | 清除页面设置，回落到环境变量 |
| 模型服务 | POST | `/api/model/test` | 用一次极小真实调用验证端点/密钥/模型名 |
| AI 生成 | POST | `/api/generate/prompt` | **纯提示词 → 模型直接输出思维导图**（无材料） |
| AI 生成 | POST | `/api/generate/analyze` | **上传/粘贴文档的 AI 分析**：材料解析 → 四段式 → 引文核验 → 实时链接 |
| AI 生成 | POST | `/api/generate/stream` | SSE 版四段式：`start` 帧给主题/图型/模式与阶段清单，`stage` 帧逐阶段推对话节点（含 `index`/`elapsed`），`error` 帧带最后阶段，`done` 帧返回完整任务 |
| 导图 | POST | `/api/generate/knowledge` | 直接由 AI 知识点库生成导图 |
| 导图 | POST | `/api/tasks` | 传 `path` 与 `params` 跑完整流水线 |
| 导图 | GET | `/api/tasks` | 任务列表 |
| 导图 | GET | `/api/tasks/{id}` | 任务完整数据（结构/布局/指标/链接/命中） |
| 导图 | PATCH | `/api/tasks/{id}/nodes` | 提交编辑后的节点树，重排并持久化 |
| 导图 | POST | `/api/tasks/{id}/link` | 只把知识点与说明关联到指定节点（不注入知识库静态链接） |
| 评测 | GET | `/api/tasks/{id}/report` | 五维可解释评测 JSON |
| 评测 | GET | `/api/tasks/{id}/radar` | 五维能力雷达 SVG（默认内联展示，`?download=1` 为附件下载） |
| 评测 | GET | `/api/tasks/{id}/report/markdown` | 评测报告 Markdown（附件下载） |
| 导出 | GET | `/api/tasks/{id}/references` | 当前导图参考链接与课程项目 |
| 导出 | GET | `/api/tasks/{id}/references/markdown` | 当前导图参考链接清单（含实时来源标注，附件下载） |
| 参考链接 | POST | `/api/tasks/{id}/references/refresh` | **重新实时检索 + 分分支模型挂接 + 相关性护栏 + 节点定向补检索**，复用上次检索方向与节点检索词，原地更新节点链接与角标（`limit` 默认 40） |
| 导出 | GET | `/api/tasks/{id}/svg` / `/markdown` / `/json` | SVG 导图 / 大纲 / 任务 JSON，均为附件下载（含中文文件名） |
| 知识库管理 | POST | `/api/knowledge` | 新增知识点（原地写回 JSON 并重建索引） |
| 知识库管理 | PATCH | `/api/knowledge/{kid}` | 编辑知识点（名称/摘要/方向/难度/关键技术/前置/关联/项目） |
| 知识库管理 | DELETE | `/api/knowledge/{kid}` | 删除知识点并清理其他条目的关联引用 |
| 知识库管理 | POST | `/api/knowledge/{kid}/references` | 给知识点新增参考链接（url 唯一） |
| 知识库管理 | PATCH | `/api/knowledge/{kid}/references` | 编辑参考链接（可改 url，用 `new_url` 指定） |
| 知识库管理 | DELETE | `/api/knowledge/{kid}/references?url=` | 删除指定参考链接 |
| 知识库管理 | POST | `/api/directions` | 新增方向 |
| 知识库管理 | PATCH | `/api/directions/{did}` | 编辑方向名称/技术/场景 |
| 知识库管理 | DELETE | `/api/directions/{did}` | 删除方向（仍被知识点使用时拒绝） |
| 知识库管理 | POST | `/api/knowledge/collect` | **网页搜索资料选择性转化为知识库**：实时候选 → 新建知识点或追加到已有知识点，带收藏元数据 |
| 导图 | PATCH | `/api/tasks/{id}/shape` | **图型就地切换**：只重算布局，节点资料与溯源全部保留 |
| 导图 | GET | `/api/tasks/{id}/conversation` | **生成对话回放**：四段式各轮提示词/结果 + 可继续追问的会话 id |
| 多轮对话 | GET | `/api/chat/sessions` | 会话列表 |
| 多轮对话 | POST | `/api/chat/sessions` | 新建会话（可绑定当前导图任务） |
| 多轮对话 | GET | `/api/chat/sessions/{sid}` | 会话详情与全部消息 |
| 多轮对话 | DELETE | `/api/chat/sessions/{sid}` | 删除会话 |
| 多轮对话 | POST | `/api/chat/sessions/{sid}/message` | 发一轮消息：带最新大纲、选中节点资料、**本轮国内优先网页实时资料**与历史，返回回复与可选导图补丁 |
| 多轮对话 | POST | `/api/chat/sessions/{sid}/apply` | 应用导图补丁（`node_id` 指定挂接节点、`query` 辅助补料）：强制挂到选中节点、多轮网页检索补齐每个节点的网络资料，返回位置校正与网络/知识库占比统计 |
| 文档 | GET | `/docs` | FastAPI 自动生成的接口文档 |

## 七、参数与可复现性

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `strategy` | `rule` | `rule` 规则离线抽取；`model` 保留可选适配层接口 |
| `shape` | `mindmap` | `mindmap` / `flowchart` / `fishbone` |
| `dedup_threshold` | 0.85 | 同层近似节点合并阈值 |
| `layout_iterations` | 60 | 力导向微调迭代次数 |
| `layer_gap` / `sibling_gap` | 150 / 46 | 层间距 / 兄弟间距 |
| `kb_threshold` | 0.5 | 节点关联 AI 知识点的最低匹配度 |
| `MINDMAP_LLM_MODE` | `demo` | `model` 走在线模型；`demo` 走本地规则兜底 |
| `MINDMAP_LLM_BASE_URL` / `_API_KEY` / `_MODEL` | 空 | Chat Completions 兼容端点 / 密钥 / 模型名，三项齐全才启用 AI 生成 |
| `MINDMAP_LLM_MODEL_DEEP` | 空 | 「深度思考」开关使用的模型，整条生成链统一切换 |
| `FULL_TEXT_MATERIAL_CHARS` | 50 000 | 材料不超过该字数整份进上下文，超过按一级分支检索片段 |

所有算法为确定性实现：同一资料、同一参数重复生成结构与布局完全一致（`repeat_consistency = 1.0`），评测结果可复核。任务、参数、结构、参考链接与运行日志落 SQLite（`backend/data/tasks.db`），掌握度落 `backend/data/mastery.db`。
