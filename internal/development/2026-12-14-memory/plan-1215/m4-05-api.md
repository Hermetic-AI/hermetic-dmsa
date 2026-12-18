# M4 共享读写接口

Add/Search 的对外请求、返回字段和默认开关保持原样。以下约定只在进程内使用。配套见 m4-02.md、m4-03.md、m4-04.md。

## 写入与升级

05 在 Add 同一事务内写 source_bindings(user_id, message_id, request_id, session_id, revision, digest)，主键为 (user_id, message_id)，digest 取 bound_digest(scope, message_id, revision, message.content)。旧库开库只补结构，重复 Add 不补造摘要，清除同事务删除。新增表须在开库迁移中创建，禁止在 Add 途中以 executescript 隐式提交。

## 同一请求的读边界

- 05 对 recheck、source_span、evidence_sets 任一开启的通用检索创建一次 ReadFrame。沿用分区、查询主体、valid_at、as_of 和已知版本。epoch 取当前分区版本，与历史已知版本分开。
- 02 recheck_stage 接收 allowed_ids、epoch、budget。None 在本分区内不另设白名单，显式空集拒绝全部。绝不能以首轮候选充当授权全集。RecheckBudget.deadline 使用 monotonic 绝对秒，05 当前分配 1 秒给补查。复用返回的剩余额度和 DeliveryLimits.excluded，不能由稠密或前提扩展复活。
- 03 build_hits 的可选 allowed_ids 使用容器成员检查，按需核验实际新增 ID。receipts 是本次调用独享的列表，choices 是 SourceChoices.resolve。03 在裁剪前传已核准行与 GateResult。明确拒绝的档位不能回填。05 在 merge_fact_hits 后只保留装包原项，再用 Delivery.revalidate 核整组、整段预算，最后复查权限和 epoch。
- 04 span_choices 只接收原件身份、版本、摘要、坐标和全体分片权限都通过的材料。拒绝档和省略档不同。省略档只允许保留已核准行。单片改写须同时匹配两次闸门、已排序行和原件切片，禁止回填失效行。跨片有改写时保守拒绝。

## 已复核

中文数字日期曾在 03 装包被拒。修复后 1、101、501 片的四种策略均召回正确正文。混合行回归见 tests/test_m4_05.py 的 test_mixed_date_rewrite。

## 第二次接线确认

2026-12-15 按协调方直接交接合入。两个原文件均与 sandbox/snapshot.json 的 SHA-256 一致，合入后逐文件复核与指定副本相同。

- search_flow._gated_candidates 在 support_state 开启且存在 ReadFrame 时，对 gate.dropped 调用 remember_revocations，随后仍从排名删除原条款。
- ReadFrame 先校验权限，按同分区和快照读取用户来源。03 的 relevant_revocations 按查询、主体、日期和已知版本关联当前撤销状态。仅通过 build_hits 的可选 notices: frozenset[str] 传状态节点 ID，默认空集。03 对已入选的同原件完整单行核对节点。标记不授予读取权，不增加候选，不恢复被过滤正文。
