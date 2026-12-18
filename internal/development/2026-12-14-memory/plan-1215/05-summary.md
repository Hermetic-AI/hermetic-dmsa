# 05 第一阶段开发总结 · 2026-12-15

[任务书](05-state.md) · [共享接口约定](05-contract.md) · [原始反例](reproduce.md)

**结论**　E1、E2 复现后通过。起步六文件加新增测试 105 通过、0 失败。扩大到全部 support 测试和事实历史回放，隔离 05 为 168 通过、0 失败；并行工作树为 166 通过、2 失败。两条同版冲突用例待 01 处理，暂不建议启用。以上集合互相包含。没有使用真实模型、生产库、论文或封存题。没有修改默认策略、必填字段或部署配置。

## 反例与改动

|最小输入|修复前|修复后|
|---|---|---|
|test_support_proposal.world 注册 fixed(VALID,0)，task_for 后 delete_scope('u') 再 replay|scope cleared，calls=1，records=1|scope cleared，calls=0，records=0|
|空图 support_current 插入 ('u','ghost','supported','[]','supported',1)|nodes=0，extra=[]，consistent=True|nodes=0，extra=['ghost']，consistent=False|
|同一推理输入，交换两步干预、换实验版本、添加 W1|原键不含这些维度，会共用记录|1 个推理键，4 个实验键，重复同一实验仍 4 行，异常回包不改原记录|
|同一 scope 连续清除三次再重建|原算法只读 corpus，清空后可能回到 1|持久版本推进 3 次，重开同名库拒绝旧任务|

改动均在 src/dmsa/memory 下。

- coding/storage_write.py 取 corpus 与 scope_epochs 较大值再递增。coding/search_flow.py 在候选之前取代次，最终装包后复核，期间发生任何写入均返回空，避免旧候选混入新数据。对明确指定 revision 的旧库历史请求检查可信下界。
- kernel/support_shadow.py 将原先回包后才查存活且无条件落库，改为派发工作线程与删除争用 SQLite BEGIN IMMEDIATE。任务生成绑定版本和进程内授权。核对来源归属、原文、版本、授权、模型及提示版本，提交作为派发准入点，随后同一线程同步调用模拟适配器，不持数据库写锁。提交前删除先成功则调用为零。准入后视为在途，提交与 Python 回调第一条指令并非同一操作，无法保证撤回已准入请求。最终核验和写入在同一写事务及授权锁内完成。清除、过期、撤权、超时不写报告。无新增推理缓存。
- kernel/support_shadow_replay.py 用任务日期做同步、回看及检查。比较时两份副本都校验版本，双向比较历史，读报告不建表。
- kernel/support_verify.py 在同一只读快照独立枚举持久键，比较缺键、多键、状态、依据组、节点写入版本与全局日期和水位。kernel/support_rebuild.py 在不动点形成后补全较晚成立的备选证明；全量持久重建时安装 support_stamps 和三个触发器，记录节点最后实际写入版本，避免把未变化的老节点当作错误。版本凭据用于检出单独篡改 computed_rev，不能证明同时改写凭据和索引的完整性。旧库无凭据时需显式强制重建，不在自检中修复。
- kernel/support_store.py 逐句执行建表脚本，保存点保护升级和水位，清除时删除版本凭据。kernel/support_state.py 与重算及 Search 共用旧库回填下界。保守采用作用域内最大 backfill 决定版本，下界前拒绝确定结果，避免把当前值倒填到过去。可能少返回同作用域其他可知事实。
- tests/test_support_phase05.py 与 tests/test_support_phase05_cost.py 覆盖四阶段双连接屏障、排队超时、重建、跨用户、撤权重注册、异常、索引损坏、历史、水位、升级中断、向量化期间清除、模拟调用计数和分档耗时。已有测试覆盖撤根、备选、同根复制、无根环、迟到更正及重启。

## 验证命令

在 hermetic-dmsa 下执行。定向回归使用 --no-cov；初次只跑两个影子文件时全仓覆盖率 33.12%，未达到 80% 仓级门槛，且旧版错误文案断言失败，已恢复原文案。未做全仓覆盖率验收。

```powershell
$env:PYTHONPATH='src'
$env:PYTHONUTF8='1'
$py='.venv/Scripts/python.exe'
& $py -B -m pytest -q --tb=short --no-cov tests/test_support_proposal.py tests/test_support_shadow_cases.py tests/test_support_index_lag.py tests/test_support_roots.py tests/test_support_propagation.py tests/test_support_properties.py tests/test_support_phase05.py tests/test_support_phase05_cost.py
& $py -B -m pytest -q --tb=short --no-cov (Get-ChildItem tests/test_support*.py).FullName tests/test_fact_temporal_replay.py
& $py -B -m pytest -q --no-cov tests/test_support_phase05_cost.py --log-cli-level=INFO
$files=@('src/dmsa/memory/kernel/support_state.py','src/dmsa/memory/kernel/support_shadow.py','src/dmsa/memory/kernel/support_shadow_replay.py','src/dmsa/memory/kernel/support_store.py','src/dmsa/memory/kernel/support_verify.py','src/dmsa/memory/kernel/support_rebuild.py','src/dmsa/memory/coding/storage_write.py','src/dmsa/memory/coding/search_flow.py'); $testfiles=@('tests/test_support_phase05.py','tests/test_support_phase05_cost.py'); 
.venv/Scripts/ruff.exe check @files @testfiles
.venv/Scripts/mypy.exe --strict --follow-imports=silent @files
```

Ruff 10 文件通过，严格 mypy 8 个源文件通过。隔离复核用临时目录复制 src/dmsa，仅以 git show c4127c6:<路径> 替换 coding/scope_reconcile.py、coding/scope_store.py、kernel/scope_guards.py、kernel/scope_revision.py 四个文件。第二条 pytest 命令额外加 `-o "pythonpath=$临时目录/src"` 且 PYTHONPATH 指向同一目录，避免项目配置优先导入工作树。未覆盖并行改动。

**仍需交接的最小失败**　同一条用户消息含两行 `Carol lives in Lisbon.\nCarol lives in Madrid.`。期望并列 disputed/conflict 且带说明。共享工作树实际第一条 withdrawn/revoked，片段只剩 Madrid。单跑 tests/test_support_state.py::test_four_states_and_their_reasons 和 tests/test_support_rules.py::test_gate_keeps_disputed_lines_with_a_header_note 可复现。基线及仅 05 均通过。由 01 处理同一版本覆盖语义，05 待交接后复测。

## 给 06 的本地数据

每档 5 个临时库，3 条消息，第三次 Add 和首次 Search 的中位毫秒。断言维护已包含在 Add 内，索引同步与纯 solve 已包含在 Search 内。solve 不含图加载。数据只表明此夹具的调用路径和本机耗时。

|support_state|Add|其中 index_claims|Search 中同步|纯 solve|Search 总计|
|---|---:|---:|---:|---:|---:|
|0|1.548|0.430|0|0|1.180|
|1|1.545|0.424|0|0.017|3.229|
|2|1.357|0.421|2.138|0.016|4.374|

三个档位无写后 support 同步。档位 2 在候选读取前同步。HTTP CLI 默认 RSI_ENABLED=true、RSI_MODELS=false，compose.yaml 的 memory 默认二者均 true。显式关闭模型或不配置真实客户端。TestClient 与模拟决策、说明客户端下，普通 Add/Search 计数 0；两次带任务结果的 missing_context 反馈，关闭模型累计 0，开启模拟路径首轮 0，第二轮决策 1 加说明 1。未启动 Compose。未测真实网络、向量服务、多进程授权广播、跨机竞争、生产吞吐、完整降级或 D11 联调。内部夹具不代表双接口准确率。

## 回退与后续

1. 注销供给器，停止队列，保留已推进的 scope_epochs，禁止重放旧任务。运维索引异常先关闭档位 2，保留独立读时求解。若授权、历史或冲突检查失败，停用受影响的交付路径。
2. 只回退 05 文件，保留其他方向改动和当前库。不要恢复清除前备份。旧代码可忽略附加表，保留删除触发器以清理派生凭据。禁止旧版影子入口重新接入。
3. 重新升级后按 scope 执行 sync_support(user_id, force=True) 再 verify_support_index，核对水位、依据组、历史及删除后重建。未通过继续禁用。D11 依[共享接口约定](05-contract.md)复查补查、片段、整组预算及最终响应。
