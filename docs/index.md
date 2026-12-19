---
template: home.html
---

# Agent 记忆系统：技术文档与研究进展

上周修过的缓存问题，今天又出现了。hermetic-dmsa 能帮 Agent 找回当时的报错、修复办法和测试结果。你可以对照今天的代码，判断上次的办法还能不能用。

[快速开始](#quick-start) [接口与参数](#api) [算法与开关](#features) [最新验证](#validation)
{ .jump-links }

[技术博客](blog/index.md) · [数据集与评测](blog/datasets/index.md) · [Agent Memory 技术与研究](memory/index.md) · [研究进展](evaluation/progress.md) · [创新原理](algorithms/research.md)

[冲突中的确定答案](algorithms/certain-fields.md) · [多条记忆的协同贡献](algorithms/pair-utility.md) · [来源独立性](algorithms/source-lineage.md) · [增量重算](algorithms/incremental-state.md)

<!-- status -->

## 快速开始 { #quick-start }

在项目目录里配置本机服务密钥，选择 `sparse-dev`，并设置 `DMSA_RSI_MODELS=false`。这样可以先在本机验证写入和检索，无需付费模型。

```bash
docker compose up -d --build
docker compose exec -T memory dmsa-memory-smoke
```

第一条命令启动服务，第二条命令会实际写入并查回一条测试记录。只想检查服务是否启动时，加上 `--health-only`。

[安装与密钥配置](guides/quickstart.md) · [接入 Agent](guides/connect.md) · [部署与配置](guides/deployment.md) · [控制台图文手册](manual/library.md)

## 接口与参数 { #api }

| 需要做什么 | 调用方式 | 关键条件 |
| --- | --- | --- |
| 保存一段经历 | `POST /add` | 新事件使用新请求号，重试沿用原号 |
| 找回原始依据 | `POST /search` | 写入和查询使用相同的 `user_id` 与 `repo` |
| 回看过去 | `POST /search` | `valid_at` 指定生效日期，`known_at_revision` 限定已知版本 |
| 检查服务配置 | `GET /status` | 核对向量检索和策略是否生效 |
| 反馈使用结果 | `POST /feedback` | 服务启用 RSI，且本次检索返回了 `trace_id` |

写入和检索支持文本与内联图片。共用服务时，密钥可以访问整个服务，用户分区只负责隔离检索范围。

[完整接口与默认值](api/reference.md) · [Python SDK](api/api-reference.md) · [反馈与策略演进](architecture/integrated-rsi.md) · [数据与安全](guides/security-and-data.md)

## 记忆读写流程 { #flow }

<ol class="steps">
<li><strong>保存一次修复</strong>把“缓存返回旧值”、当时的处理办法和测试结果按顺序保存，留下来源。</li>
<li><strong>找回相关原文</strong>下次搜“缓存过期”，先限定项目和时间，再从记录中挑出最相关的几段。</li>
<li><strong>核对今天的情况</strong>读原话、看当时的测试，再用今天的代码验证。上次修好了，不代表这次原因相同。</li>
</ol>

[记忆读写流程](architecture/principles.md) · [检索与排序](algorithms/coding-memory.md) · [检索扩展](algorithms/coding-memory-extensions.md) · [主动检索](algorithms/active-memory-retrieval.md) · [诊断证据](algorithms/diagnostic-evidence.md) · [离线策略验证](algorithms/offline-rsi.md)

## 算法与开关 { #features }

<!-- current-features -->

[六个方向的完整案例](algorithms/research.md) · [实验开关](api/reference.md#实验开关) · [查看全部策略字段](api/reference.md#searchpolicy)

## 最新验证 { #validation }

<!-- current-checks -->

[运行评测](evaluation/evaluation-runbook.md) · [方法卡](evaluation/method-card.md) · [论文映射](evaluation/paper-mapping.md)

## 使用边界 { #status-and-limitations }

当前开发版提供检索证据。服务不会自动执行返回的修复方案，结果分数也不能证明答案正确。启用向量服务前，请确认原文是否允许发送给供应商。

[Apache 2.0](https://github.com/Hermetic-AI/hermetic-dmsa/blob/main/LICENSE)
{ #license }
