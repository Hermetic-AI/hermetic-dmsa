# Coding Memory 快速开始：写入并找回第一条记忆

第一次试用，选下面一种方式启动就够了。所有命令都在项目根目录运行。

| 你的环境 | 从哪里开始 | 成功的标志 |
| --- | --- | --- |
| 已安装 Docker 和 Compose v2 | 只做第 1 节，再看第 3 节 | 自检能写入并查回测试记录 |
| 想直接运行 Python 源码 | 跳过第 1 节，从第 2 节开始 | 第 3 节能搜到刚保存的缓存修复记录 |

## 1. 启动（推荐 Docker）

先在项目根目录创建本机 `.env` 文件。已有配置请直接编辑，保留原密钥。首次使用请生成一串随机值作为 `DMSA_MEMORY_API_KEY`，仅保存在本机。以下是需要设置的三项，请先替换第一行的占位值。

```dotenv
DMSA_MEMORY_API_KEY=replace-with-your-random-key
DMSA_PROFILE=sparse-dev
DMSA_RSI_MODELS=false
```

再运行下面的命令。

```bash
docker compose up -d --build
docker compose exec -T memory dmsa-memory-smoke
```

第一条命令启动容器，第二条命令会实际写入并查回一条测试记录。只想确认服务在线，可以给第二条命令加上 `--health-only`。这套配置不需要付费模型。

| 默认地址 | 用途 |
| --- | --- |
| `127.0.0.1:8000` | Agent 在这里写入和搜索 |
| `127.0.0.1:8765` | 用浏览器只读查看容器中的记录 |

数据保存在 `memory-data` 卷的 `/data/coding.sqlite3`。平时暂停用 `docker compose stop`，要移除容器并保留数据用 `docker compose down`。

!!! warning "保留测试记录"
    不要给 `down` 加 `-v`，它会一并删除项目的数据卷。

## 2. 启动（源码安装）

需要 Python 3.10+ 和支持 FTS5 的 SQLite。PMD 包随仓库提供。先准备一把随机服务密钥。启动服务和测试时都输入同一个值。下面的密钥输入不会显示在屏幕上。

Windows PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install ./vendor/pmd-0.1.0.tar.gz
python -m pip install -e ".[http,dev]" httpx
$env:DMSA_MEMORY_API_KEY = python -c "import getpass; print(getpass.getpass('API key: '))"
$env:DMSA_RSI_MODELS = "false"
dmsa-memory-http --profile sparse-dev --storage ./coding.sqlite3
```

Linux/macOS：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ./vendor/pmd-0.1.0.tar.gz
python -m pip install -e '.[http,dev]' httpx
read -rs -p "API key: " DMSA_MEMORY_API_KEY
export DMSA_MEMORY_API_KEY
export DMSA_RSI_MODELS=false
dmsa-memory-http --profile sparse-dev --storage ./coding.sqlite3
```

## 3. 写入与检索

下面模拟一次缓存故障。测试结果是写入的示例文字，服务不会替你运行测试。

<ol class="steps">
<li><strong>检查服务</strong>请求 <code>/health</code>，确认服务能响应。这个检查不验证密钥。</li>
<li><strong>写下修复经过</strong>把报错、修复办法和测试结果保存到 <code>demo-repo</code> 分区。</li>
<li><strong>用关键词找回</strong>搜索 <code>load_cache</code>，核对返回内容中是否提到先校验版本。</li>
</ol>

在第二个终端运行下面的 Bash 示例，提示输入密钥时使用与服务相同的值。只想体验读写过程也可以用[独立的 Python 小实验](connect.md#用-python-做一次最小实验)，它不会连接这个服务。

```bash
read -rs -p "API key: " DMSA_MEMORY_API_KEY
export BASE=http://127.0.0.1:8000

# 存活检查（免认证）
curl -sS "$BASE/health"

# 写入一条历史
curl -sS "$BASE/add" \
  -H "Authorization: Bearer $DMSA_MEMORY_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"request_id":"demo-add-001","user_id":"demo-repo","session_id":"agent-a-task-001",
       "messages":[{"role":"user","content":"src/cache.py 的 load_cache 在并发请求下返回过期值"},
                   {"role":"assistant","content":"定位到 src/cache.py load_cache；先校验版本，再替换缓存。"},
                   {"role":"tool","content":"pytest tests/test_cache.py: 3 passed"}]}'

# 检索回证据
curl -sS "$BASE/search" \
  -H "Authorization: Bearer $DMSA_MEMORY_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"src/cache.py load_cache 过期缓存 修复","user_id":"demo-repo","top_k":5,"options":[]}'
```

检索结果里的 `content` 带来源引用头与原文片段。`user_id` 和可选 `repo` 共同确定记忆分区：
换一个 `user_id` 再检索，应看不到上面写入的记录。

写入是幂等的，幂等键为 `(用户与仓库分区, request_id)`。原样重试同一请求不会重复写入；
改了内容再提交同一个 `request_id` 会返回 `409`。

## 4. 记忆浏览器

只读界面，浏览 SQLite 源记录、切片、经验卡与向量元数据（不显示向量数值）：

```bash
docker compose up -d memory-browser
```

浏览器只绑定 `127.0.0.1`，不提供写入或删除操作。按时间或 scope 翻页由 SQL 直接完成，
记忆库变大后仍可逐页浏览；全量导出等需要读取原始行的功能受扫描上限保护，命中过多时
页面会提示先选择单个 scope 或缩小时间范围。

## 5. 启用真实向量（可选）

只用关键词也能完成上面的实验。希望用不同说法找相近内容时，可以试试向量检索。开启后，文本片段会发送给配置的嵌入服务。

保留现有 `.env` 和服务密钥，按[部署指南](deployment.md#competition-模式)补充供应商地址、密钥、模型和维度。Compose 使用额外的配置文件和独立数据卷，源码启动则使用 `--profile competition`。

启动后查看 `GET /status`。只有 `embedding.enabled` 为 `true`，才表示嵌入功能已开启。

## 下一步

- [让多个 Agent 共用同一份记忆](connect.md)
- [查看 HTTP 请求和 Python 示例](../api/api-reference.md)
- [理解检索排序](../algorithms/coding-memory.md)与[离线策略验证](../algorithms/offline-rsi.md)
- [检查数据权限和备份方式](security-and-data.md)

