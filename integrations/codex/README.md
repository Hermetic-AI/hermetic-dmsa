# Codex 验证后写回试点

Codex 整理一条短经验后，先调用 `stage`。它运行试点配置中登记的检查，并核对检查前后工作树的指纹。Codex 的 Stop Hook 再核对一次当前工作树，通过现有 MCP `dmsa_coding_memory_record` 投递。候选和投递状态放在用户目录，可用 `--state` 指定独立测试目录。

## 在一个 Git 仓库启用

1. 在试点仓库之外保存登记文件。用真实仓库根路径、MCP 的 repo 名称、固定检查命令和该检查覆盖的变更路径替换下例。命令直接执行 argv，无需 shell。建议固定 Python 的绝对路径。
2. 在试点仓库的 `.codex/hooks.json` 配置 Stop Hook。在 Codex 中用 `/hooks` 查看并信任该项目 Hook。将 `python` 和脚本路径改为本机实际路径。Hook 启动 MCP 时沿用当前的 `DMSA_CODING_MEMORY_SCOPE`、`DMSA_CODING_MEMORY_PATH` 和 Python 配置。
3. 在试点仓库的 AGENTS.md 约定，完成可复用的修复后，只在仓库外写短候选 JSON，然后运行文末的 stage 命令。默认用 Codex 的 `CODEX_THREAD_ID`。若客户端没有该值，传入实际会话 ID。IO 失败时 Hook 放行原任务。

登记文件示例

```json
{
  "workspace": "F:/work/price-app",
  "repo": "price-app",
  "checks": {
    "test-default-price": {
      "argv": ["python", "-B", "-m", "unittest", "test_price"],
      "paths": ["app.py"]
    }
  }
}
```

项目 Hook 配置示例

```json
{
  "hooks": {
    "Stop": [{
      "hooks": [{
        "type": "command",
        "command": "python F:/Jensen/code/agent-memory/hermetic-dmsa/integrations/codex/verified_writeback.py stop",
        "timeout": 35
      }]
    }]
  }
}
```

短候选示例

```json
{
  "check": "test-default-price",
  "symptom": "目录页的默认价格读成一。",
  "condition": "商品缺少单独配置且走默认值。",
  "lesson": "该目录的默认价格应为二，读取时保留单独配置的优先级。"
}
```

```powershell
python F:/Jensen/code/agent-memory/hermetic-dmsa/integrations/codex/verified_writeback.py stage --enrollment F:/pilot-settings/price-app.json --candidate F:/pilot-settings/candidate.json
```

登记的路径集给出检查范围。维护者需要确保检查真正覆盖这一范围。只有所有当前改动均在该范围内且检查成功时，才可能正式写入。Stop Hook 无法自行验证任意日志里的测试结果，使用此试点的固定检查才能形成可复查证据。候选只用三个短字段，避免附上密钥、命令输出、对话或代码。手动 MCP record 仍可独立使用。

## 原生会话复验

在独立数据库中复验时，给 Codex 的 MCP 服务显式传入与 Stop Hook 相同的库路径和
scope。仅在验收命令中启用搜索工具。PowerShell 示例中的变量分别指向解释器、试点仓库
和隔离数据库，路径使用正斜杠。

```powershell
codex exec --json -C $pilot `
  -c "mcp_servers.dmsa_pilot.command='$python'" `
  -c "mcp_servers.dmsa_pilot.args=['-m','dmsa.mcp_server.coding_memory']" `
  -c "mcp_servers.dmsa_pilot.env={DMSA_CODING_MEMORY_PATH='$db',DMSA_CODING_MEMORY_SCOPE='dmsa-native-pilot'}" `
  -c "mcp_servers.dmsa_pilot.enabled_tools=['dmsa_coding_memory_search']" `
  -c "mcp_servers.dmsa_pilot.tools.dmsa_coding_memory_search.approval_mode='approve'" `
  '在试点仓库和无关仓库分别调用 dmsa_pilot 搜索相同的测试经验。'
```

2026-12-04 在 Windows 上复验。试点变更 `app.py` 通过登记的 `default-price` 检查，
原生 Codex Stop 写入独立 SQLite 库并生成 `stored` 回执。后续原生会话通过
MCP 在 `price-app` 召回 1 条含验证结果与来源的经验，在 `unrelated-app` 召回 0 条。
模型连接从 WebSocket 回退到 HTTPS 后完成；Windows 本地 shell 服务的启动错误
未影响这两次 MCP 搜索。
