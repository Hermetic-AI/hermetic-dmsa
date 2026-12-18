# 接口参考：路由、请求字段与策略默认值

下表在建站时读取当前工作树中的 HTTP 路由、请求模型和 `SearchPolicy`。它反映源码声明，运行中的服务还可能叠加环境变量与已激活的策略。排查具体实例请先看 `GET /status`。

## HTTP 路由

除了 `GET /health`，下表中的路由都需要服务密钥。注入 RSI 才会注册反馈和策略接口。调用示例见[快速开始](../guides/quickstart.md)，SDK 行为见 [API 详解](api-reference.md)。

- `Parts` 接受有序的文本和内联图片。图片使用 `{"type":"image_url","image_url":{"url":"data:image/png;base64,…"}}` 结构，省略号需替换为实际内容。远程图片地址会被拒绝。
- `Field(...)` 是校验声明。没有默认值或默认工厂时必填，`ge=1` 表示至少为 1。额外字段会被拒绝。
- `repo` 默认为空，写入和读取应保持一致。`valid_at` 限定事实生效时间，`known_at_revision` 限定当时已经知道的版本。
- `options` 接受字符串列表，当前处理函数没有用它切换召回通道。建议省略。
- `/search` 优先尝试专项视图，再依次考虑指定版本、RSI 和普通检索。消费方应先检查是否返回了 `trace_id`。

<!-- reference -->

## 实验开关

<!-- experiment-switches -->

未显式传入策略时，服务读取环境变量。值 0 关闭，1 开启，2 的行为按方向区分。显式给出完整策略时优先使用它。运行值以 `GET /status` 为准。

第一项的第二档会在写入提交后回放影子提案。第五项的第二档在相关读取前同步支持信息。使用更高档位并不保证检索效果提升。写入时即使记录了断言，查询也可能没有开启局部更新。

## 对应源码

路由来自 `src/dmsa/mcp_server/http/app.py` 和 `feedback.py`，请求定义来自同目录的 `contracts.py`。策略来自 `src/dmsa/memory/coding/models.py`。实验项的解释见[六个研究方向](../algorithms/research.md)。
