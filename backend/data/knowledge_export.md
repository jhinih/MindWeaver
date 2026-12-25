# AI 知识点导览（含参考链接）

## AI智能体与智能工作流
涉及技术：大语言模型API、Agent开发框架、工具调用、MCP、工作流编排、多智能体协作。参考场景：个人智能助理、科研助手、智能办公、业务流程自动化。
### 大语言模型推理与提示工程（K01，难度 2）
利用思维链与 ReAct 范式让模型显式给出推理步骤与行动决策，是智能体任务规划的基础；提示模板与上下文组织决定输出稳定性。
关键技术：Prompt 模板、Chain-of-Thought、ReAct 推理循环。
关联知识点：K02、K05。
- 参考链接：ReAct: Synergizing Reasoning and Acting in Language Models https://arxiv.org/abs/2210.03629
- 参考链接：Chain-of-Thought Prompting https://arxiv.org/abs/2201.11903

### Function Calling 与工具调用（K02，难度 2）
模型按结构化参数声明选择并调用外部工具，把自然语言意图转成可执行动作；需要参数校验、超时与失败兜底，避免静默出错。
关键技术：工具注册表、JSON Schema 参数、调用失败降级。
前置知识点：K01。
关联知识点：K03、K04。
- 参考链接：OpenAI Function Calling 指南 https://platform.openai.com/docs/guides/function-calling
- 参考链接：DebateForge：按意图注册工具与 BYOK https://github.com/bingqilin456/DebateForge

### MCP 工具协议（K03，难度 3）
Model Context Protocol 以统一协议把外部数据源与工具接入智能体，使能力扩展不必改动核心代码；本地进程与远程服务两类传输方式。
关键技术：MCP Server/Client、资源与工具描述、协议化插件接入。
前置知识点：K02。
关联知识点：K05。
- 参考链接：Model Context Protocol 官方文档 https://modelcontextprotocol.io/
- 参考链接：MCP 规范仓库 https://github.com/modelcontextprotocol/specification

### 工作流编排与 DAG 调度（K04，难度 3）
把多步骤任务建模为有向无环图，节点为工具或模型调用，边为数据依赖；需处理状态持久化、分支与失败重试，保证流程可复现。
关键技术：DAG 拓扑排序、状态机持久化、参数化运行。
前置知识点：K02。
关联知识点：K03、K17。
- 参考链接：LangGraph 工作流编排文档 https://langchain-ai.github.io/langgraph/
- 参考链接：Airflow DAG 概念 https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/dags.html

### 多智能体协作与角色分工（K05，难度 3）
为不同智能体设定角色、流派与发言顺序，通过消息总线与回合制推进协作；需处理抢拍、预算控制与观点冲突下的收敛。
关键技术：角色画像、回合制消息总线、预算与限流。
前置知识点：K01、K04。
关联知识点：K39、K41。
- 参考链接：Lyceum：8 席 AI 辩手与 18 步赛制 https://github.com/skwdng/Lyceum
- 参考链接：DebateForge：AI 教练与裁判团 https://github.com/bingqilin456/DebateForge

### 智能体记忆与上下文管理（K06，难度 3）
区分短期会话上下文与长期记忆，通过摘要、检索与淘汰策略控制上下文窗口；记忆写入与读取需要可追溯，避免跨任务信息丢失。
关键技术：会话摘要、记忆检索、上下文窗口控制。
前置知识点：K01、K10。
关联知识点：K08。
- 参考链接：MemGPT / 分层记忆思路 https://arxiv.org/abs/2310.08560
- 参考链接：genai-mindmap：个性化偏好记忆 https://github.com/c3502419401-chen/genai-mindmap

### 接口遍历改名（K43，难度 3）
仅用于全量接口遍历，遍历后删除
关键技术：T1。
- 参考链接：遍历收藏资料 https://example.com/collect
- 参考链接：遍历链接改 https://example.com/check2

### 接口遍历新增知识点（K44，难度 2）
遍历产生的临时条目
关键技术：T2。

## 智能知识库与信息处理
涉及技术：RAG、文档解析、向量数据库、语义检索、信息抽取、知识图谱。参考场景：课程知识问答、科研论文阅读与分析、智能文档处理、自动化报告生成。
### 文档解析与结构化中间表示（K07，难度 2）
把 PDF/Word/Markdown/HTML/图片统一解析为带位置信息的中间块，保留标题级别、页码与字符区间，为结构抽取和溯源提供统一输入。
关键技术：版面与标题层级识别、中间表示 Block、位置信息保留。
关联知识点：K08、K12、K35。
- 参考链接：PyMuPDF 文档 https://pymupdf.readthedocs.io/
- 参考链接：python-docx 文档 https://python-docx.readthedocs.io/

### 文本切分与 TF-IDF / BM25 检索（K08，难度 2）
按章节或固定窗口切分文本，用词频-逆文档频率或 BM25 做离线相关性打分；无需向量模型即可实现稳定、可复现的稀疏检索。
关键技术：分块与去停用词、TF-IDF 余弦、BM25 排序。
前置知识点：K07。
关联知识点：K09、K10。
- 参考链接：scikit-learn 文本特征提取 https://scikit-learn.org/stable/modules/feature_extraction.html
- 参考链接：Okapi BM25 https://en.wikipedia.org/wiki/Okapi_BM25

### 向量嵌入与语义检索（K09，难度 3）
把文本映射为向量并用近似最近邻检索语义相近片段，弥补关键词检索的同义与改写盲区；需权衡嵌入维度、索引与本地算力。
关键技术：嵌入模型、向量库、近似最近邻。
前置知识点：K08。
关联知识点：K10、K34。
- 参考链接：Sentence-BERT https://arxiv.org/abs/1908.10084
- 参考链接：FAISS 向量检索库 https://github.com/facebookresearch/faiss

### RAG 检索增强生成（K10，难度 3）
先检索资料再把命中片段连同问题交给模型，使回答有据可依并降低幻觉；关键是检索质量、片段去重、引用标注与无模型时的兜底。
关键技术：检索—重排—生成链路、引用标注、无模型降级。
前置知识点：K08、K09。
关联知识点：K12、K38。
- 参考链接：RAG 原始论文（Lewis et al.） https://arxiv.org/abs/2005.11401
- 参考链接：Labor-Law：法条检索增强问答 https://github.com/0623som7/Labor-Law-AI-Advisory-System

### 信息抽取与知识图谱（K11，难度 3）
从非结构化文本中抽取实体、关系与层级，构建无环节点树或图结构；涉及相似度去重、冲突消解与增量更新，是导图生成的核心。
关键技术：关键短语抽取、相似度去重、无环树构建。
前置知识点：K07、K08。
关联知识点：K12、K31。
- 参考链接：RDF 1.1 概念与抽象语法 https://www.w3.org/TR/rdf11-concepts/
- 参考链接：NetworkX 图算法文档 https://networkx.org/documentation/stable/

### 引用溯源与可核验生成（K12，难度 2）
为每个生成节点挂 source_refs（来源+引文+页码或字符区间），点开可跳回原文并高亮；用引用覆盖率、引文逐字一致率量化可信度。
关键技术：source_refs 数据结构、字符区间定位、引用覆盖率指标。
前置知识点：K07。
关联知识点：K10、K42。
- 参考链接：genai-mindmap：节点引用覆盖率 69.6%–86% https://github.com/c3502419401-chen/genai-mindmap
- 参考链接：Lyceum：AI 引用护栏与假引用拦截 https://github.com/skwdng/Lyceum

## AI赋能软件工程
涉及技术：代码理解与生成、静态代码分析、自动化测试、日志分析、工具集成。参考场景：代码仓库分析、智能代码审查、测试用例生成、软件故障诊断。
### 代码静态分析与 AST（K13，难度 2）
在不执行代码的前提下解析抽象语法树，检查语法、依赖导入与结构特征；是轻量仓库体检与冒烟检查的确定性手段。
关键技术：ast.parse、依赖导入探测、语法与结构校验。
关联知识点：K16、K18。
- 参考链接：Python ast 模块文档 https://docs.python.org/3/library/ast.html

### 自动化测试用例生成（K14，难度 2）
由需求、错题或知识点模板批量生成测试用例与同类练习，配合参数化运行和断言，降低人工编写成本并支持回归验证。
关键技术：用例模板、参数化测试、回归验证。
前置知识点：K13。
关联知识点：K37、K42。
- 参考链接：unittest 官方文档 https://docs.python.org/3/library/unittest.html
- 参考链接：Bababoi：一道错题变三道同类题 https://github.com/plmt3742/Bababoi-Learning-Machine

### 日志分析与异常诊断（K15，难度 2）
结构化记录任务轨迹、工具调用与异常分类，按失败类型做归因与止损；日志既是调试依据，也是评测与审计的数据来源。
关键技术：结构化日志、失败分类、重试与止损。
前置知识点：K13。
关联知识点：K18。
- 参考链接：Python logging 文档 https://docs.python.org/3/library/logging.html

### 代码仓库体检与依赖探测（K16，难度 3）
识别项目语言、目录形态、依赖清单与测试入口，自动执行静态与冒烟检查；对无测试仓库给出明确的降级体检结论。
关键技术：目录与依赖探测、冒烟检查、重型依赖熔断。
前置知识点：K13。
关联知识点：K17。
- 参考链接：Git 官方文档 https://git-scm.com/doc
- 参考链接：TOML 解析 tomllib https://docs.python.org/3/library/tomllib.html

### 接口契约与 OpenAPI 快照（K17，难度 2）
以机器可读契约约束前后端字段，导出接口快照并做版本差异检查；契约变更需同步生成类型定义，避免文档与实现漂移。
关键技术：OpenAPI/Swagger、Pydantic 模型、类型生成。
前置知识点：K04。
关联知识点：K18。
- 参考链接：FastAPI 官方文档 https://fastapi.tiangolo.com/
- 参考链接：OpenAPI 规范 https://spec.openapis.org/oas/latest.html

### CI/CD 与文档断言一致性（K18，难度 3）
把 lint、测试、构建、文档断言与接口快照检查串进持续集成，发现「文档说的事」与「代码做的事」矛盾时立即失败。
关键技术：流水线门禁、文档—代码对表、构建产物校验。
前置知识点：K14、K17。
关联知识点：K42。
- 参考链接：GitHub Actions 文档 https://docs.github.com/en/actions
- 参考链接：genai-mindmap：check_doc_claims.py 文档断言门禁 https://github.com/c3502419401-chen/genai-mindmap

## 计算机视觉与智能感知
涉及技术：数字图像处理、深度学习、目标检测与跟踪、特征提取与匹配、模型部署。参考场景：体育运动目标检测与跟踪、人体姿态估计、工业缺陷检测。
### 数字图像处理基础（K19，难度 1）
掌握色彩空间、滤波、几何变换、阈值与形态学操作；是视频抽帧、图像去噪、透视标定与可视化渲染的公共基础。
关键技术：OpenCV、图像变换、阈值与形态学。
关联知识点：K22、K35。
- 参考链接：OpenCV 官方文档 https://docs.opencv.org/

### 目标检测（YOLO 系列）（K20，难度 3）
以单阶段检测网络输出目标框与置信度，轻量模型可在 CPU 上做批量帧推理；场景微调与阈值调节决定小目标与遮挡下的召回。
关键技术：检测框与置信度、场景微调、mAP / 召回率。
前置知识点：K19。
关联知识点：K21、K24。
- 参考链接：Ultralytics YOLO 文档 https://docs.ultralytics.com/
- 参考链接：YOLO 仓库 https://github.com/ultralytics/ultralytics

### 多目标跟踪与 ID 保持（K21，难度 3）
以卡尔曼运动预测加匈牙利匹配关联跨帧检测框，处理遮挡、交错与短时漏检；ID 生命周期管理与轨迹插值保证持续标记稳定。
关键技术：卡尔曼预测、匈牙利匹配、ID Switch 指标。
前置知识点：K20。
关联知识点：K22。
- 参考链接：ByteTrack 论文 https://arxiv.org/abs/2110.06868
- 参考链接：SORT: Simple Online and Realtime Tracking https://arxiv.org/abs/1602.00763

### 透视变换与坐标标定（K22，难度 2）
通过四点透视变换把图像像素坐标映射到平面坐标，完成像素—实际距离标定，进而计算位移、速度与排名等可核查指标。
关键技术：四点透视变换、单应性矩阵、距离标定。
前置知识点：K19。
关联知识点：K21。
- 参考链接：OpenCV 几何变换教程 https://docs.opencv.org/4.x/da/d6e/tutorial_py_geometric_transformations.html

### 人体姿态估计（K23，难度 3）
从图像或视频中定位人体关键点并连成骨架，用于动作识别、姿态评分与行为分析；需处理遮挡与关键点置信度过滤。
关键技术：关键点检测、骨架连接、时序平滑。
前置知识点：K20。
关联知识点：K26。
- 参考链接：OpenPose 论文 https://arxiv.org/abs/1812.08008

### 模型部署与推理加速（K24，难度 3）
通过模型量化、批处理、线程与内存限额把模型放进有限算力环境；部署脚本需固化依赖、端口与健康检查。
关键技术：量化与批处理、Docker 封装、资源限额。
前置知识点：K20。
关联知识点：K28。
- 参考链接：PyTorch 官方文档 https://pytorch.org/docs/stable/index.html
- 参考链接：Docker 官方文档 https://docs.docker.com/

## 智能嵌入式与物联网应用
涉及技术：C/C++、嵌入式Linux、物联网通信、音视频流处理、边缘AI。参考场景：智能家居、智能视频监控与告警、环境监测与控制。
### 嵌入式 Linux 与 C/C++（K25，难度 3）
在资源受限设备上做交叉编译、外设驱动与进程管理，强调内存、实时性与稳定性；是边缘侧软件的基础能力。
关键技术：交叉编译、外设驱动、资源受限编程。
关联知识点：K28。
- 参考链接：Raspberry Pi 官方文档 https://www.raspberrypi.com/documentation/

### 传感器采集与数字信号处理（K26，难度 2）
按采样率读取传感器时序数据，做去噪、滤波、滑动平均与特征提取，把原始信号转为可用于判断的指标。
关键技术：采样与去噪、滑动平均 / Savitzky–Golay、特征提取。
前置知识点：K19。
关联知识点：K23、K30。
- 参考链接：NumPy 官方文档 https://numpy.org/doc/stable/
- 参考链接：SciPy 信号处理 https://docs.scipy.org/doc/scipy/reference/signal.html

### MQTT 与物联网通信（K27，难度 2）
以发布/订阅模型在设备与服务端之间传递状态与指令，支持主题分级、QoS 与断线重连，适合低带宽不稳定网络。
关键技术：发布/订阅、QoS 等级、断线重连。
前置知识点：K25。
关联知识点：K30。
- 参考链接：MQTT 官方站点 https://mqtt.org/

### 边缘 AI 推理（K28，难度 3）
把轻量模型放在设备侧推理，仅上传结论与告警，降低带宽与隐私风险；需做模型裁剪、缓存与降级策略。
关键技术：端侧推理、模型裁剪、本地降级。
前置知识点：K24、K25。
关联知识点：K27。
- 参考链接：TensorFlow Lite 指南 https://www.tensorflow.org/lite/guide
- 参考链接：ONNX Runtime 文档 https://onnxruntime.ai/docs/

### 音视频流处理（K29，难度 2）
完成视频解码、抽帧、编码与推流，按关键帧或固定间隔取样供后续分析；需要考虑缓冲、时间戳与格式兼容。
关键技术：解码与抽帧、时间戳同步、格式兼容。
前置知识点：K19。
关联知识点：K30。
- 参考链接：FFmpeg 官方文档 https://ffmpeg.org/documentation.html

### 实时监测与告警闭环（K30，难度 2）
把采集、判定、告警与处置记录串成闭环，规则判定与证据留痕分离，保证结论可复核、可回放。
关键技术：规则引擎、证据留痕、告警分级。
前置知识点：K27、K29。
关联知识点：K15。
- 参考链接：WebSocket API（MDN） https://developer.mozilla.org/en-US/docs/Web/API/WebSockets_API

## 多模态智能与生成式应用
涉及技术：多模态大模型、语音识别与合成、扩散模型、图像与视频生成。参考场景：视觉与语音交互助手、AI图像生成与编辑、视频内容理解与检索。
### Transformer 与注意力机制（K31，难度 3）
自注意力按相关性加权聚合序列信息，是当代语言与多模态模型的共同骨架；理解它有助于把握长上下文与生成结构的技术边界。
关键技术：自注意力、位置编码、上下文窗口。
关联知识点：K34、K06。
- 参考链接：Attention Is All You Need https://arxiv.org/abs/1706.03762
- 参考链接：BERT 论文 https://arxiv.org/abs/1810.04805

### 语音识别与合成（K32，难度 3）
ASR 把语音转写为可编辑文本，TTS 反向合成；语音输入需支持转写校对与不支持时的键盘回退，并对语音回合单独标记。
关键技术：ASR 转写、TTS 合成、能力回退。
关联知识点：K35、K36。
- 参考链接：OpenAI Whisper https://github.com/openai/whisper
- 参考链接：Lyceum：语音输入与转写校对 https://github.com/skwdng/Lyceum

### 扩散模型与图像生成（K33，难度 3）
通过逐步去噪从噪声生成图像，支持文生图与图生图；工程侧关注采样步数、显存与生成结果的可复现参数。
关键技术：去噪扩散、采样调度、种子复现。
前置知识点：K31。
关联知识点：K34。
- 参考链接：Denoising Diffusion Probabilistic Models https://arxiv.org/abs/2006.11239
- 参考链接：Latent Diffusion Models https://arxiv.org/abs/2112.10752

### 图文对齐与 CLIP（K34，难度 3）
把图像与文本映射到同一语义空间，支持以文搜图与跨模态匹配；可作为语义去重、多模态检索的可选增强层。
关键技术：对比学习、共享嵌入空间、跨模态检索。
前置知识点：K09、K31。
关联知识点：K09。
- 参考链接：CLIP 论文 https://arxiv.org/abs/2103.00020

### 多模态文档解析与 OCR（K35，难度 2）
对扫描件与图片做文字识别、版面分析与题目切分，再并入统一材料；图片录入常需裁剪、多题提取与逐条确认。
关键技术：OCR 识别、版面分析、逐条确认。
前置知识点：K07、K19。
关联知识点：K07。
- 参考链接：Tesseract OCR https://github.com/tesseract-ocr/tesseract
- 参考链接：Bababoi：图片识题与逐条确认 https://github.com/plmt3742/Bababoi-Learning-Machine

### 实时流式交互（SSE / WebSocket）（K36，难度 2）
以服务端推送或全双工通道把中间结果逐帧送达界面，需处理断流回退、版本广播与排队提示，避免长时间白屏。
关键技术：SSE 流式帧、WebSocket、断流回退。
前置知识点：K17。
关联知识点：K30。
- 参考链接：Server-sent events（MDN） https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events
- 参考链接：DebateForge：SSE 流式交锋 https://github.com/bingqilin456/DebateForge

## AI+行业与创意应用
涉及技术：个性化学习辅助、智能问答、数据分析、量化评测。参考场景：个性化学习辅助、智能求职与模拟面试、AI游戏角色与剧情生成。
### 个性化学习与掌握度追踪（K37，难度 2）
把知识点拆成可练习单元，记录作答与掌握状态，生成同类巩固题并给出掌握度曲线；偏好与拆解方式可记忆复用。
关键技术：知识点画像、同类题生成、掌握度统计。
前置知识点：K14。
关联知识点：K39、K42。
- 参考链接：Bababoi：掌握度追踪与统计 https://github.com/plmt3742/Bababoi-Learning-Machine
- 参考链接：genai-mindmap：个性化拆解与偏好记忆 https://github.com/c3502419401-chen/genai-mindmap

### 智能问答与资料咨询（K38，难度 2）
面向专业知识或多源资料提供问答与摘要，回答需附出处并支持多轮会话；无模型配置时用检索与规则结果兜底。
关键技术：检索增强问答、出处引用、离线兜底。
前置知识点：K10。
关联知识点：K12。
- 参考链接：Labor-Law-AI-Advisory-System https://github.com/0623som7/Labor-Law-AI-Advisory-System

### ELO 评分与能力画像雷达（K39，难度 2）
用 ELO 动态匹配难度、用多维雷达呈现能力分布，并给出「分数+权重+命中依据+原话证据」的可解释评分口径。
关键技术：ELO 分级、多维雷达、评分口径可解释。
前置知识点：K42。
关联知识点：K05、K37。
- 参考链接：Elo rating system https://en.wikipedia.org/wiki/Elo_rating_system
- 参考链接：Apache ECharts 雷达图 https://echarts.apache.org/

### 推荐系统与个性化排序（K40，难度 2）
基于内容相似度、热度与用户偏好对候选项排序，冷启动阶段可用规则与分档策略，避免依赖大量行为数据。
关键技术：内容相似度、冷启动规则、分档推荐。
前置知识点：K08。
关联知识点：K37。
- 参考链接：scikit-learn 余弦相似度 https://scikit-learn.org/stable/modules/metrics.html

### AI 角色、辩论与剧情生成（K41，难度 3）
为角色设定立场与流派，按赛制或剧本推进回合，生成发言、点评与改写建议；需护栏避免虚构引用与超预算。
关键技术：角色流派、回合赛制、引用护栏。
前置知识点：K05、K12。
关联知识点：K05。
- 参考链接：Lyceum：18 步赛制与引用护栏 https://github.com/skwdng/Lyceum
- 参考链接：DebateForge：深度复盘与逐句诊断 https://github.com/bingqilin456/DebateForge

### 评测集与量化有效性验证（K42，难度 2）
构建人工标注小样本与盲评表，用准确率、一致率、覆盖率、漂移等指标验证系统有效性，并让报告结论可复核、可复现。
关键技术：人工标注评测集、一致率与漂移、报告导出。
前置知识点：K14。
关联知识点：K18、K39。
- 参考链接：Lyceum：评分有效性评测报告（pairwise 1.000） https://github.com/skwdng/Lyceum
- 参考链接：DebateForge：五维雷达与复盘评测 https://github.com/bingqilin456/DebateForge

## 课程参考项目
- DebateForge：https://github.com/bingqilin456/DebateForge（Go + Gin + Eino + Vue 3）
  - 可借鉴：BYOK 自带模型密钥与加密存储
  - 可借鉴：SSE 流式输出
  - 可借鉴：五维雷达与深度复盘报告
  - 可借鉴：评测集量化评分有效性
  - 可借鉴：ELO 难度匹配
- Bababoi-Learning-Machine：https://github.com/plmt3742/Bababoi-Learning-Machine（FastAPI + Vue 3 + SQLite/MySQL）
  - 可借鉴：错题转同类题三段生成
  - 可借鉴：掌握度追踪与统计
  - 可借鉴：图片识题与草稿
  - 可借鉴：LLM_MOCK 离线兜底
- Lyceum：https://github.com/skwdng/Lyceum（Java 17 + Spring Boot 3.3 + Vue 3）
  - 可借鉴：评分口径可解释（分数/权重/命中依据/原话证据）
  - 可借鉴：AI 引用护栏与假引用拦截
  - 可借鉴：盲评表与人工标注回收脚本
  - 可借鉴：六维能力雷达
  - 可借鉴：单场 token 预算与模板兜底
- Labor-Law-AI-Advisory-System：https://github.com/0623som7/Labor-Law-AI-Advisory-System（FastAPI + 检索增强问答）
  - 可借鉴：法条/资料检索增强问答（RAG）
  - 可借鉴：回答附出处引用与来源溯源
  - 可借鉴：多轮会话与配置分档
  - 可借鉴：Docker Compose 部署
- genai-mindmap：https://github.com/c3502419401-chen/genai-mindmap（FastAPI + PostgreSQL + Vue 3 + @vue-flow）
  - 可借鉴：每个节点带 source_refs 引用角标、可点回原文并高亮
  - 可借鉴：节点引用覆盖率量化（69.6%–86%）
  - 可借鉴：三段式生成（骨架→结构→说明）
  - 可借鉴：思维导图/流程图/鱼骨图三种图型
  - 可借鉴：撤销栈 50 步与画布内建树
  - 可借鉴：个性化拆解方式与偏好记忆
