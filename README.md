# 馆语 GUANYU

> **大连博物馆 · 智慧导览原型**  
> 2026 大连 AIGC 创新应用大赛 · 赛道二 D1（华为昇腾智能体孵化）

「馆语」是一个**多智能体协作博物馆导览系统**。它不是传统的问答机器人——四位独立智能体在同一推理链上协作：观众画像、知识问答、导览编排、科普创作。

知识库依据 **大连博物馆**（国家一级博物馆，前身为大连现代博物馆）官网及公开资料整理，覆盖 4 个楼层、基本陈列《近代大连》七个单元与多个专题 / 原创展览，共 18 条展项档案。

---

## 知识库覆盖的展览与展项

| 楼层 / 展厅 | 对应展项 |
|------|----------|
| 一层 · 大厅序厅 | E01 大连博物馆·场馆概览 |
| 二层 · 近代大连展厅 | E02 基本陈列《近代大连》总览、E10 刘长春参加第十届奥运会使用的皮箱、E11 大连天德寺铁钟、E12 俄国海军水雷与旅顺要塞遗物、E13 别克牌箱式汽车、E14 焦裕禄干部履历表、E15 瓦房店金刚石与礼品精品 |
| 二层 · 第一单元 | E03 旅大的开发与海防建设（1840—1894） |
| 二层 · 第二单元 | E04 中日甲午战争中的旅大（1894—1895） |
| 二层 · 第三单元 | E05 俄国租借旅大与达里尼市的形成（1896—1904） |
| 二层 · 第四单元 | E06 日俄战争与日本对大连的统治（1904—1945） |
| 二层 · 第五单元 | E07 近代大连中外文化的交流与融合 |
| 二层 · 第六单元 | E08 近代大连人民的反抗斗争 |
| 二层 · 第七单元 | E09 大连解放与人民政权的建立（1945—1949） |
| 三层 · 专题展厅 | E17 时光圆舞曲——大连博物馆藏古董钟表展 |
| 四层 · D展厅 | E16 雕光镂影——大连博物馆藏皮影艺术展 |
| 馆内原创展览 | E18 原创展览与城市文化研究（圆梦·那年系列等） |

---

## 功能特性

| 功能 | 说明 |
|------|------|
| 知识问答 | 自然语言提问，馆藏档案 + Bing 联网双路检索，交叉核验并标注出处 |
| 导览编排 | 根据兴趣和时间预算自动规划参观路线，按厅展览推荐展项 |
| 分龄科普 | 自动识别观众年龄，切换儿童/青少年/成人三种语言风格 |
| 识图导览 | 拍照识别展品：本地色感匹配（离线可用）或接入视觉模型（VL） |
| 深度推演 | 推理链全程可视化，每一步有据可查，出处可回溯 |
| SSE 流式 | Server-Sent Events 实时推送推理过程，打字机效果输出 |
| TTS 朗读 | 浏览器内置语音合成，中文朗读讲解内容 |
| 消息操作 | 每条讲解可复制 / 朗读 / 重新生成 / 点赞点踩，反馈写入 `data/feedback.jsonl` |
| 追问推荐 | 每次回答后附 2–3 个可点击的继续追问，串联参观动线 |
| 展签抽屉 | 点击出处或路线站点弹出侧滑展签：故事、标签、事实清单，可一键「请馆语讲解」 |
| 路线卡 | 导览编排结果以编号站点卡片展示，每站标注展厅与预计时长 |
| 历史会话 | 对话自动保存在浏览器本地（localStorage），可回看、删除、继续追问 |
| 随时停止 | 流式生成中可一键中止（AbortController） |
| 导出笔记 | 一键把当前对话导出为 Markdown 参观笔记 |
| 移动适配 | 窄屏下左侧目录变为抽屉，顶部出现目录按钮 |

---

## 项目结构

```
├── agents.py           # 核心：4 智能体编排、意图识别、画像分析、识图引擎
├── app.py              # HTTP 服务入口（stdlib ThreadingHTTPServer）
├── llm.py              # LLM 调用层（DeepSeek/OpenAI 兼容 API）
├── rag.py              # 检索增强：CJK bigram 分词 + 馆藏向量匹配
├── search.py           # 联网检索：Bing HTML 爬取 + 缓存 + 域名过滤
├── eval.py             # 检索评测：Hit@1 / Hit@3 / MRR
├── tests/test_core.py  # 核心回归测试（标准库 unittest）
├── start.bat           # 一键启动脚本（默认离线模式）
├── data/
│   ├── exhibits.json   # 18 条大连博物馆展项档案
│   ├── qa_eval.json    # 检索评测集（12 题）
│   └── feedback.jsonl  # 点赞/点踩反馈（运行时生成，不提交仓库）
└── web/
    └── index.html      # 完整前端（零依赖，单文件 1900+ 行）
```

### 四位智能体

```
观众画像 (01 PROFILE)   → 识别年龄、兴趣、时间预算
知识问答 (02 RETRIEVAL)  → 馆藏检索 + 联网核验 + 出处标注
导览编排 (03 ROUTE)      → 兴趣匹配 + 时间约束 → 参观路线
科普创作 (04 CREATE)     → 分龄改写 + 研学任务单生成
```

推理链：`profile → retrieve → web → fuse → compose → final`

识图模式额外增加前置步骤：`vision → [锁定展项] → 后续推理链`

---

## 快速开始

### 前提

- Python 3.10+（用 `py` 命令启动）
- 无需安装任何第三方 pip 包（零依赖）

### 离线模式（开箱即用）

双击 `start.bat`，浏览器自动打开 http://127.0.0.1:8765

- 回答基于内置馆藏档案
- 未配置模型时使用规则兜底回答
- 识图使用本地色感匹配算法

### 接入大模型

在项目根目录新建 `secret.local.bat`（**此文件绝对不能提交到 Git**）：

```bat
set "LLM_BASE_URL=https://api.deepseek.com/v1"
set "LLM_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
set "LLM_MODEL=deepseek-chat"
```

再次双击 `start.bat`，Header Badge 显示「模型在线」。

### 接入视觉模型（可选）

同样的文件追加：

```bat
set "LLM_VL_BASE_URL=https://api.siliconflow.cn/v1"
set "LLM_VL_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
set "LLM_VL_MODEL=Qwen/Qwen2.5-VL-72B-Instruct"
```

不配置时，识图自动回退到本地色感匹配。

### 自定义端口

```bash
py app.py --host 0.0.0.0 --port 8080
```

---

## 技术架构

```
浏览器 ──HTTP POST──► app.py (ThreadingHTTPServer)
                        │
                        ├── SSE stream ──► agents.orchestrate_stream()
                        │                    │
                        │   ┌────────────────┼────────────────┐
                        │   │                │                │
                        │   ▼                ▼                ▼
                        │  rag.retrieve()  search.search()  llm.chat()
                        │   (CJK bigram)    (Bing HTML)     (OpenAI API)
                        │   │                │                │
                        │   └────────────────┼────────────────┘
                        │                    │
                        │                    ▼
                        │            _answer_qa() / _answer_create()
                        │                    │
                        ◄── SSE events ──────┘
```

- **零第三方依赖**：仅使用 Python 标准库
- **接口**：`GET /api/exhibits` · `POST /api/chat` · `POST /api/chat/stream`（SSE）· `POST /api/feedback` · `GET /healthz`
- **检索算法**：CJK 字符 + bigram 分词，加权匹配展项名、标签、事实句
- **联网检索**：Bing 搜索结果页 HTML 解析，白名单域名加权，10 分钟缓存
- **识图算法（离线）**：前端 Canvas 提取 12-bin 色相直方图、饱和度、亮度、边缘密度、暖色比例 → 后端加权评分 + softmax 置信度 → 匹配馆藏视觉档案
- **识图算法（在线）**：Base64 Data URL 发送视觉语言模型 → 模型直接识别展品

### API 与运行诊断

服务启动后可访问 `GET /api` 查看接口清单，`GET /healthz` 返回版本、运行时长、馆藏数量、模型与视觉模型状态。
`GET /api/exhibits/{id}` 可读取单件展项，`GET /api/search?q=关键词` 返回带命中标签的可解释离线检索结果。
请求体有大小限制，错误 JSON 会返回明确的 4xx 响应；SSE 断开或模型超时会自动回退到规则回答。

### 本地检查

```bash
py -3 -m unittest discover -s tests -v
py -3 eval.py
py -3 -m py_compile app.py agents.py llm.py rag.py search.py eval.py
```

---

## 安全须知

- `secret.local.bat` 已在 `.gitignore` 中排除，**绝对不要提交到仓库**
- 提交大赛作品前删除所有 API Key
- 曾暴露的密钥应立即在对应平台吊销/重置
- `start.bat` 中仅保留注释示例，不包含实际密钥

---

## 协作开发

### 克隆仓库

```bash
git clone https://github.com/Anthony0815/-aigc.git
```

### 分支规范

- `main` — 稳定可演示版本
- `dev` — 开发合并分支
- `feature/xxx` — 功能分支

### 提交前检查

- 确认 `secret.local.bat` 不在变更中：`git status`
- 确认没有硬编码 API Key：`grep -r "sk-" --include="*.py"`
- 运行检索评测：`py eval.py`

---

## 参赛信息

- **赛事**：2026 大连 AIGC 创新应用大赛
- **赛道**：赛道二 D1 · 华为昇腾智能体孵化
- **部署目标**：华为云 ModelArts / MindIE / vLLM-Ascend
- **馆藏数据**：依据大连博物馆官网、官方公众号及公开资料整理为 18 条展项档案；展件、展期与开放信息以馆方最新公告为准，正式参赛前建议请馆方审核讲解词与图片授权
- **参观信息**：沙河口区会展路10号（星海湾广场西北侧）· 周二至周日 9:00—16:30（15:30 停止入馆），周一闭馆 · 免费预约参观 · 官网 www.dlmodernmuseum.com

---

## License

待定（参赛作品）
