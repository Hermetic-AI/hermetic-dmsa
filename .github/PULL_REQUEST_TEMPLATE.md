# Pull Request

## 描述
说明这次 PR 改了什么、为什么改。

## 关联 Issue
关联的 issue 编号（用 `Fixes #123` / `Closes #123` 关键字）。

## 改动类型
- [ ] Bug fix（非破坏性）
- [ ] New feature（非破坏性）
- [ ] Breaking change（破坏性 API 改动）
- [ ] Documentation update
- [ ] Performance improvement
- [ ] Refactor

## 改动清单
- 文件 / 模块 1: ...
- 文件 / 模块 2: ...

## 测试
- [ ] 新增单元测试
- [ ] 新增 integration test
- [ ] 新增属性测试
- [ ] 手动测试通过
- [ ] 覆盖率 ≥ 80%
- [ ] Benchmark 数字有可复现 run artifact，且正确区分本地自测与外部评测成绩
- [ ] agent-reported test claims 与独立执行的测试结果分开标记

## CI
- [ ] `make lint` 通过
- [ ] `make type` 通过
- [ ] `make ci` 通过

## 文档
- [ ] 已按 [文档规则](../docs/AGENTS.md) 更新受影响的指南、技术博客和研究进展，逐篇核实代码与证据
- [ ] 已检查在线及离线严格构建，研发记录与备份未进入发布目录
- [ ] 公共 API 改动已更新 docs/api/api-reference.md
- [ ] 论文相关改动已更新 docs/evaluation/paper-mapping.md
- [ ] CHANGELOG.md 已更新

## 截图 / 录屏
如适用，添加截图或录屏。

## Checklist
- [ ] 我已阅读 [CONTRIBUTING.md](../CONTRIBUTING.md)
- [ ] 我已阅读 [AGENTS.md](../AGENTS.md)
- [ ] 我遵守项目代码规范
- [ ] 我未引入未讨论的破坏性 API 改动
- [ ] 未提交密钥、私有任务数据或未经授权的历史消息
