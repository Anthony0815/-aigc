# 馆语 GUANYU

> **大连博物馆 · 智慧导览原型**  
> 2026 大连 AIGC 创新应用大赛 · 赛道二 D1（华为昇腾智能体孵化）

「馆语」是一个**多智能体协作博物馆导览系统**。它不是传统的问答机器人——四位独立智能体在同一推理链上协作：观众画像、知识问答、导览编排、科普创作。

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

---

## 项目结构

```
├── agents.py           # 核心：4 智能体编排、意图识别、画像分析、识图引擎
├── app.py              # HTTP 服务入口（stdlib ThreadingHTTPServer）
├── llm.py              # LLM 调用层（DeepSeek/OpenAI 兼容 API）
├── rag.py              # 检索增强：CJK bigram 分词 + 馆藏向量匹配
├── search.py           # 联网检索：Bing HTML 爬取 + 缓存 + 域名过滤
├── eval.py             # 检索评测：Hit@1 / Hit@3 / MRR
├── start.bat           # 一键启动脚本（默认离线模式）
├── data/
│   ├── exhibits.json   # 10 件示例馆藏档案（待替换为馆方授权资料）
│   └── qa_eval.json    # 检索评测集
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

- 回答基于内置示例馆藏档案
- 联网检索不可用（但仍展示规则兜底回答）
- 识图使用本地色感匹配算法
- 参观须知（开闭馆时间、票价、预约、停车等）未接入馆方权威公告时明确提示无法核实，不拿无关展品资料作答；一般问答或科普检索不足时提示补充展品名称。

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
- **检索算法**：CJK 字符 + bigram 分词，加权匹配展品名、标签、事实句
- **联网检索**：Bing 搜索结果页 HTML 解析，白名单域名加权，10 分钟缓存
- **识图算法（离线）**：前端 Canvas 提取 12-bin 色相直方图、饱和度、亮度、边缘密度、暖色比例 → 后端加权评分 + softmax 置信度 → 匹配馆藏视觉档案
- **识图算法（在线）**：Base64 Data URL 发送视觉语言模型 → 模型直接识别展品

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
git clone git@github.com:Anthony0815/huawei-aigc.git
cd huawei-aigc
```

### 分支规范

- `main` — 稳定可演示版本
- `dev` — 开发合并分支
- `feature/xxx` — 功能分支

### 提交前检查

- 确认 `secret.local.bat` 不在变更中：`git status`
- 确认没有硬编码 API Key：`grep -r "sk-" --include="*.py"`
- 运行检索评测：`py eval.py`
- 运行标准库回归测试：`py -m unittest discover -s tests -v`（不调用实际大模型或网络搜索，覆盖访客问题、无匹配、正常问答、导览、科普、识图及 HTTP/SSE 接口）

---

## 参赛信息

- **赛事**：2026 大连 AIGC 创新应用大赛
- **赛道**：赛道二 D1 · 华为昇腾智能体孵化
- **部署目标**：华为云 ModelArts / MindIE / vLLM-Ascend
- **示例数据**：当前使用示例自然博物馆数据，正式参赛需替换为馆方授权讲解词、展品档案与平面图；图片素材需另附授权说明

---

## License

待定（参赛作品）
