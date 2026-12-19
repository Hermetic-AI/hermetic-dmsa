# Agent 接入：共用服务与本地实验

你在编辑器里记下了一次缓存修复，另一个 Agent 却搜不到。先检查下面三处，尤其是第一处。两边即使用了相同的项目名，也可能各自存了一份数据。

<ol class="steps">
<li><strong>同一份数据</strong>两端连接同一台记忆服务。只改服务地址不会自动搬走本机的旧记录。</li>
<li><strong>同一个分区</strong>把 MCP 的 <code>scope</code> 对齐到写入时的 <code>user_id</code>。如果指定过 <code>repo</code>，也要保持一致。</li>
<li><strong>同一条记录</strong>用写入时的关键词 <code>load_cache</code> 试查。核对原文里有没有“替换缓存前先检查版本号”这层意思。</li>
</ol>

| 使用场景 | 入口 | 记忆存在哪里 |
|---|---|---|
| 应用已经能发送 HTTP 请求 | `POST /add`、`POST /search` | HTTP 服务的数据库 |
| 客户端支持 stdio MCP | `dmsa-coding-memory-mcp` | 默认本机 SQLite，设置 URL 后走 HTTP |
| Python 脚本或离线实验 | `CodingMemory` | 由程序指定 |
| 需要 PMD 版本图、梯度或 ToolBP | [通用 MCP](../api/api-reference.md#stdio-mcp-工具清单) | 独立的 MemoryLayer 数据库 |

如果只需要当前项目里仍有效的字段，可在 HTTP 检索中显式选择[项目状态实验](../api/api-reference.md#task-state)。请检查待核实项，再决定是否行动。如果需要区分重复转发和单独确认，可以沿用相同请求，按[原件与转发示例](../api/api-reference.md#task-lineage)在消息里注明引用关系。

## 本机配置：统一修改默认值

源码目录中的 `dmsa.toml` 是统一入口，每个设置旁都有中文说明。平时只需看 `[memory]` 和 `[features]`。做项目对比时，`[comparison]` 只需写与普通记忆库不同的策略。五项开关中，随附的横评配置单独开启了局部更新和失效传播。

- 修改普通库设置后重启相应服务。显式传入的 Python 策略、命令行参数或环境变量优先。
- 修改横评后，Windows 可双击 `sync-switches.cmd` 更新「DMSA 通用配置」，再刷新「评测 → 记忆项目」。其他项目与已完成的实验保留原设置。
- 从不同目录启动时，可用 `DMSA_CONFIG_FILE` 指向同一份文件。运行 `python scripts/dmsa_switches.py` 能核对配置路径和默认值，无需启动评测。

## 通过 MCP 共用服务

使用[源码安装](quickstart.md)的环境。将下面的启动项放进客户端的 MCP 配置。进程要能找到可执行文件，可改成虚拟环境中的绝对路径。让客户端从本机环境继承 `DMSA_MEMORY_API_KEY`，不要把实际值提交到仓库。

```json
{
  "mcpServers": {
    "dmsa-coding-memory": {
      "command": "dmsa-coding-memory-mcp",
      "args": [],
      "env": {
        "DMSA_CODING_MEMORY_URL": "http://127.0.0.1:8000",
        "DMSA_CODING_MEMORY_SCOPE": "demo-repo"
      }
    }
  }
}
```

1. 重启客户端，调用 `dmsa_coding_memory_status`，确认服务可达。
2. 用 `dmsa_coding_memory_search` 查询快速开始里的 `load_cache`。scope 对应 HTTP 的 `user_id`。如果写入时带了 `repo`，检索也要带相同的值。
3. 验证过修复后，用 `dmsa_coding_memory_record` 写入 `request_id`、`session_id` 和 `content`。新事件使用新请求号，重试保留原号。
4. 只有结果包含 `trace_id` 时，才用它关联反馈。远程桥处理 status、search、record、feedback 和 task_result，后两项依赖服务端 RSI。

不设 URL 时，stdio 默认使用 `~/.dmsa/coding-memory.sqlite`，可通过 `DMSA_CODING_MEMORY_PATH` 指定。`[memory].scope` 留空时采用启动目录名。切换到远程服务不会搬运旧数据。

## 用 Python 做一次最小实验

```python
from dmsa.memory import CodingMemory, SourceMessage

memory = CodingMemory(":memory:")
try:
    memory.add("demo-1", "demo-repo", "session-1", [
        SourceMessage("user", "src/cache.py load_cache 返回过期缓存"),
        SourceMessage("assistant", "替换缓存前先检查版本号"),
    ])
    hits = memory.search("load_cache 过期缓存", "demo-repo", 5)
    assert hits and any("load_cache" in hit.content for hit in hits)
finally:
    memory.close()
```

这个例子关闭后就会清空。需要长期使用时，传入数据库路径。继续阅读[部署与配置](deployment.md)和[接口表](../api/reference.md)。
