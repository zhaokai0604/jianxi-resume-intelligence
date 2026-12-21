# 职途智诊——面向职业院校技能型岗位求职的AI简历诊断与精准就业指导平台

[简体中文](README.md) | [English](README_EN.md)

[![CI](https://github.com/zhaokai0604/jianxi-resume-intelligence/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zhaokai0604/jianxi-resume-intelligence/actions/workflows/ci.yml) [![CodeQL](https://github.com/zhaokai0604/jianxi-resume-intelligence/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/zhaokai0604/jianxi-resume-intelligence/actions/workflows/codeql.yml) [![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

> 2026 大学生数据要素素质大赛国赛晋级作品。现以完整软件项目方式开源维护。

职途智诊面向职业院校学生与就业指导教师，提供简历文档识别、结构化解析、技能型岗位匹配、证据诊断和诊断建议导出。

### 就业对话工作台

- 首页左侧支持新建、切换和搜索对话，手机端可从顶部展开历史面板。会话、消息、所用技能版本、岗位和简历记录编号保存在现有数据库。刷新后可查看处理进度并重试中断的消息。
- 历史菜单可重命名或删除对话。删除时可选择同时删除由该对话确认保存的求职记忆，独立保存的简历和报告仍可查看。已删除的对话无法接受迟到的回复。
- 求职记忆可在侧栏或「平台工具」查看和管理。在对话里说「记住目标岗位：软件测试」会收到确认卡，确认后才跨对话引用。记忆按账号和组织隔离，当前对话明确填写的岗位优先。关闭会停止使用和添加，清空会删除已保存条目。
- 登录弹窗支持显示或隐藏密码，当前身份面板集中显示用户名和角色。求职记忆弹窗内可切换启用状态、管理已保存的条目。
- 「小智」是就业对话助手。可将最多 3 份材料拖入输入框，也可通过「添加附件」选择文件。确认材料已公开或脱敏后发送，小智可在同一对话里引用最近 3 份附件。真实简历通过「上传简历」走本地分析。
- 上传简历、选技能、设置岗位或关联已有简历均在输入区。顶部「平台工具」集中提供已有分析、岗位库、报告和角色管理入口。
- 「平台工具」与功能页侧栏共用分组和角色权限配置。打开历史会话时独立加载正文，简历、技能和记忆等配套数据的单项失败不会阻断对话加载。
- 岗位库首页可直接查看公开岗位，推荐模板和个人保存的岗位在同页分区切换。
- 生产就业对话由千问理解问题和历史、选择 MCP 工具并根据工具结果答复。可在同一条消息里阅读附件、查岗位库、联网、对照简历并导出 Word。对话显示实际调用的工具及搜索来源。千问调用失败时可重试。
- 可在会话中选择任意岗位、关联已有简历或上传简历。就业工具通过 Python MCP SDK 的进程内客户端和服务端调用，复用诊断、版本比较、报告及面试练习能力。诊断补充依据不会自动写回简历或改变评分。
- 公开岗位查询可使用部署方配置的 Brave Search，未配置时使用百炼联网搜索。公开资料检索使用百炼，搜索结果不会自动写入岗位库。搜索工具接收短公开主题、岗位或地区。
- 内置诊断与复评按职业任务或招聘要求显示简历原文、证据状态、追问和具体补写建议。软件测试、设备运维和电商运营提供带来源链接的任务参照，其他岗位使用招聘要求、岗位库或通用证据方法。证据状态与复评的正文比较并列展示，不参与现有评分权重，也不把学生自述认定为已核验证据。
- 关联原版简历后可从同一对话上传新版复评。系统复用现有版本链，优先固定原版保存的岗位要求和权重，在同一评分引擎中重评两份文件。对话显示分项贡献、正文改动和新版报告入口。早期记录缺少权重时，两版按同一套现行权重比较并标注。
- 管理员可从「平台工具」创建或导入 YAML、JSON 或 `SKILL.md` 指南，审核内容、绑定已注册的 MCP 工具并启用。千问可按任务读取已启用的技能，用户也可指定技能偏好。导入只读取指导文本。
- 通用技能包括文档处理、表格整理、PPT 制作和网页资料整理。千问可按任务自主选择读附件、查公开网页或导出工具。生成的 Word、Excel 和 PowerPoint 可直接在对话下载和编辑，来源链接随文件保留。公开网页正文读取支持可直接访问的 HTTPS HTML/纯文本。
- 简历原文和身份字段留在本地。千问接收经过基本联系方式过滤的会话内容、公开检索结果和简历证据状态。仅可附加已公开或脱敏的文档，用户确认后才会发送提取内容。支持 Word、文本型 PDF、UTF-8 TXT/Markdown/CSV、Excel 和 PowerPoint，每次发送的附件合计不超过 3 MB。Excel 导出为普通数据单元格，源工作簿仅提取已保存的值。

| 可选变量 | 用途 |
| --- | --- |
| `EMPLOYMENT_BRAVE_SEARCH_KEY` | 可选的 Brave Search API 密钥。留空时使用现有百炼配置，联网搜索须在对应模型及工作空间可用。 |
| `EMPLOYMENT_MODEL_AGENT` | 生产默认启用千问工具调用。开发环境可设为 `true` 体验模型流程，显式设为 `false` 可兼容本地规则流程。 |

它是**辅助分析工具**，不是自动化招聘决策系统；任何评分、匹配或生成结果均应由具备相应职责的人复核后使用。

## 评价与导出

上传 DOCX 或 PDF 后，系统先依据正文核验简历结构。疑似报告、通知或无法读取的文件会提示重新上传，并终止本次评分。

| 默认评分维度 | 权重 |
| --- | ---: |
| 岗位胜任证据 | 35% |
| 目标岗位匹配 | 35% |
| 内容完整性 | 15% |
| 语言清晰度 | 7% |
| 成果可验证性 | 5% |
| 格式规范性 | 3% |

岗位胜任证据关注实训、项目或实习中可见的操作、方法、成果，以及沟通、协作、交接等实际行动。作品、检验记录和交付结果均可作证据，数字在成果维度最多直接贡献综合分的 0.25 分（有目标岗位且使用默认权重时）。启用本地语义模型且可用时，以模型输出计算语义匹配。其余情况按岗位要求覆盖和简历证据计分，分词余弦仅作内部参考。如果没有可比对的岗位要求，系统按其余维度重新分配权重。管理员设置的权重模板可覆盖默认值。历史记录沿用其原始分值，跨版本对比分数时需要核对评分口径。

Word 评价报告与诊断报告与建议均提供「修改前的语句」「修改后的建议」对照表。建议中的待补充项须根据真实经历完善。评分规则参考了职业标准的任务与技能划分，具体权重为平台设计，尚需独立标注样本验证。参考 [国家职业标准编制技术规程](https://www.mohrss.gov.cn/xxgk2020/fdzdgknr/jcgk/zqyj/202307/W020230728592017194369.pdf) 和 [O*NET Content Model](https://www.onetcenter.org/content.html)。

诊断报告与建议提供逐句对照和实习实践量化补充方向，不生成完整简历正文。仅改变空格、标点或项目符号的内容不列为改写。任务数量、耗时、覆盖范围和成果等数据须根据实际记录填写。历史记录下载时按当前规则重新整理。

职业院校建议重点覆盖实习实训、项目经历、技能证书和岗位技能应用。已识别的经历提示补充本人任务与证据，未识别的栏目提供条件性补充方向。技能建议结合已出现的工具和操作场景。

手动填写的岗位名称和岗位要求优先。只有未提供岗位要求且岗位库命中同名职位时，系统才自动补充岗位库要求。

推荐岗位分以必备技能覆盖、加分技能覆盖、岗位名称相关性及实践证据覆盖计算。默认权重分别为 60%、10%、15%、15%，缺失的岗位要求项不参与权重分配。推荐分用于排序，需核对具体岗位要求。已保存的历史推荐结果可重新分析后更新。

## 功能概览

- Word / PDF 简历上传、文本提取与可选 OCR，支持 SSE 实时过程反馈。
- 教育、经历、技能、奖项等结构化解析，以及六维度质量分析。
- 区分“链路完成、文本可读、分析可信度”，避免把处理成功误写成结论准确。
- 基于岗位画像、规则约束与可选语义检索的岗位匹配，并展示命中和缺失依据。
- 生成可下载的诊断建议 DOCX 与逐句对照；不应编造候选人的经历或技能。
- 学生、教师和管理员角色；教师侧使用聚合信息，不以简历正文作为教学看板数据。
- 无 API Key 的本地回退模式；外部 AI 仅为可选能力，失败时回退到本地逻辑。

## 架构

```text
Vue 3 + Vite 前端
        │ HTTP / SSE
FastAPI 服务 ── SQLite（本地）/ MySQL（部署）
        ├── 文档解析、OCR、结构化抽取
        ├── 评分、可信度护栏与结果解释
        ├── 岗位画像、匹配与可选语义检索
        └── DOCX/PDF/ZIP 交付与可选 Celery 异步任务
```

## 快速开始

### 环境要求

- Windows 10/11（启动脚本优先支持 Windows）
- Python 3.10–3.12
- Node.js 18+
- Docker Desktop（可选，用于容器化运行）

### 本地开发模式

```powershell
git clone https://github.com/zhaokai0604/jianxi-resume-intelligence.git
cd jianxi-resume-intelligence
copy .env.example .env
.\start_dev.bat
```

默认使用 SQLite，本地未启用 Celery 时不依赖 Redis。启动完成后访问：

| 服务 | 默认地址 |
| --- | --- |
| 前端 | `http://127.0.0.1:5174` |
| 健康检查 | `http://127.0.0.1:8000/api/health` |

`start_dev.bat` 会在端口被占用时尝试选择可用后端端口。若需要管理员功能，请在 `.env` 中设置唯一且不少于 12 位的 `ADMIN_PASSWORD`；任何联网部署都必须重新设置 `SESSION_SECRET`。

### Docker 模式

```powershell
copy .env.example .env
# 修改 .env 中的 SESSION_SECRET、ADMIN_PASSWORD 和数据库密码
docker compose up -d --build
```

面向公网或多人使用时，请使用生产覆盖配置，并先执行严格预检：

```powershell
cd backend
python scripts/preflight.py --strict-production
cd ..
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

详细部署、反向代理、备份和恢复说明见 [部署指南](docs/部署指南.md)。

## 配置要点

真实配置只保存在本地 `.env`，不要提交到 Git。

| 配置项 | 用途 |
| --- | --- |
| `APP_ENV` | 运行环境；公网部署使用 `production`。 |
| `DATABASE_URL` | SQLite 或 MySQL 连接地址。 |
| `SESSION_SECRET` | 会话签名密钥；必须使用随机且唯一的值。 |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | 管理员账号；密码不少于 12 位且不得使用示例值。 |
| `ALLOW_REGISTER` | 公网部署建议设为 `false`。 |
| `SESSION_COOKIE_SECURE` | HTTPS 部署必须设为 `true`。 |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_API_URL` / `DEEPSEEK_MODEL` | 外部兼容接口密钥、完整聊天接口地址及模型名。变量名沿用历史配置。 |
| `EXTERNAL_AI_ENABLED` | 生产环境外部建议开关，默认关闭。 |
| `USE_CELERY` / `REDIS_URL` | 可选异步任务能力。 |

生产环境开启外部建议时，仅允许阿里云百炼北京兼容接口。仅发送固定技能词、栏目存在标志和解析质量分类，简历原文、联系方式与岗位输入留在本地。外部模型补充建议和面试题，本地评分和逐句对照保持不变。面试训练保留本地题库，千问补充题目，调用失败时使用本地题库。逐句改写在生产环境使用本地逻辑。开发环境的外部 AI 功能仅用于合成或完成脱敏审核的资料。

## 开发与质量验证

上传学籍、学历在线验证报告等明确命名的材料时，接口会立即提示上传求职简历。其他文件仍需解析正文并核对简历结构。流式连接断开后后台继续保存分析结果，生产环境定期恢复中断遗留的流式任务。

```powershell
# 后端：安装依赖后执行
.\backend\.venv\Scripts\python.exe -m ruff check backend
.\backend\.venv\Scripts\python.exe -m pytest backend\tests -q

# 前端
cd frontend
npm ci
npm run lint
npm run build

# Compose 定义
cd ..
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.yml -f docker-compose.prod.yml config --quiet
```

GitHub Actions 会在 `main` 的推送和拉取请求中执行后端 lint/测试、前端干净安装/lint/构建、Compose 校验与 CodeQL 扫描。`v*` 标签会创建 GitHub Release 并附带前端构建产物；没有配置未提供目标的自动部署。

## 目录结构

```text
backend/       FastAPI 服务、业务逻辑、任务与测试
frontend/      Vue 3 前端
data/          示例、公开岗位摘要与运行目录占位文件
deploy/        Nginx 等部署配置
docs/          使用、部署、数据安全与技术说明
scripts/       备份与恢复脚本
.github/       CI、CodeQL、发布、依赖更新与协作模板
```

## 数据、安全与使用边界

- 不提交真实简历、姓名/联系方式、`.env`、数据库、上传件、导出报告、令牌或会话密钥。
- 仓库中的岗位数据仅为脱敏公开摘要，默认不构成训练集、招聘基准或真实性保证。
- 可选语义模型的上游许可与数据来源须单独核验；默认不启用相关模型。
- 处理成功率、解析结果或匹配分数不等同于招聘适配性、就业能力或普适准确率。
- 发现漏洞、密钥或个人数据暴露时，请勿公开提交 Issue；见 [SECURITY.md](SECURITY.md)。

更多边界说明见 [数据安全说明](docs/数据安全说明.md) 与 [NOTICE.md](NOTICE.md)。

## 贡献

欢迎提交 Issue 和 Pull Request。贡献前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，并确保提交内容不含个人数据、真实简历和凭据。

## 许可证

项目自行编写的代码和文档采用 [Apache License 2.0](LICENSE)。第三方依赖、模型、数据和字体遵循各自许可，详见 [NOTICE.md](NOTICE.md)。
