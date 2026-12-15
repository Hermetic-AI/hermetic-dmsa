"""证据状态层的表结构: 依赖组、显式决定账本与增量累加器.

本模块不 import 任何 dmsa 模块, 以便 :mod:`dmsa.memory.coding.schema` 在建库脚本里
直接拼接 (拆分方式与 ``coding/schema_events.py`` 相同)。``user_id`` 列沿用了库内
其余表的约定, 实际存放的是作用域键 (用户或 ``用户#仓库``)。

- ``support_groups`` / ``support_members``: 一条完整理由是一个组, 组内成员全部必需,
  组间任选一组完整。边带写入版本: ``known_rev`` 起可见, ``revoked_rev`` 起不可见
  (左闭右开, ``-1`` 表示尚未撤销)。
- ``support_decisions``: 只追加的显式撤销 / 恢复账本, 决定带版本。
- ``support_current`` / ``support_progress``: 增量累加器在「当前坐标」下的结果与
  进度水位, 只是可随时重建的缓存, 不是事实来源。
- ``support_status`` / ``support_provisions``: 使用者消息里「某主体已被取消 / 恢复」的
  状态行, 与「某主体允许 / 要求 …」的条款行, 按写入版本登记 (``effective`` 是原文写明
  的生效日, 没写则为空串); 主体最新的状态决定它规定的条款是否仍然有效。
- ``support_properties``: 使用者消息里「某主体的某项单值属性是多少」的陈述行, 按写入版本
  登记 (``effective`` 是句首写明的生效日, 没写则为空串); 同一 (主体, 属性) 只保留最新
  一档取值 (见 :mod:`support_properties`)。
- ``support_edits``: 依赖组与成员的结构变更日志, 由触发器维护 —— 新增、改撤销版本、
  删除都会记下组号。增量同步据此只重看变了的那几组; 任何写入路径 (别的进程、直接改库)
  都逃不过触发器, 所以不需要写入钩子。
- ``support_shadow``: 05E 影子实验的记录 (拟变更、拒绝与丢弃的原因); 只是实验记录, 不是
  事实来源, 随作用域清理一并删除。
- ``support_roots``: 来源根 → 组号的反查表 (前提之外的那些根), 由同步按组维护, 让
  「根失效传到结论」的下游查找走索引。

按版本范围查账的索引 (``*_revision``) 让「自上次同步以来新增了哪些账行」的查询成本
只与新增行数有关; 其中三张建在本层之外的事实与统计表上 (只加索引, 不改表)。
"""

SUPPORT_SCHEMA = """
            CREATE TABLE IF NOT EXISTS support_groups(
              user_id TEXT NOT NULL, group_id TEXT NOT NULL,
              conclusion TEXT NOT NULL, origin TEXT NOT NULL,
              root TEXT NOT NULL, evidence TEXT NOT NULL,
              known_rev INTEGER NOT NULL, revoked_rev INTEGER NOT NULL,
              PRIMARY KEY(user_id, group_id));
            CREATE INDEX IF NOT EXISTS support_groups_conclusion
              ON support_groups(user_id, conclusion);
            CREATE TABLE IF NOT EXISTS support_members(
              user_id TEXT NOT NULL, group_id TEXT NOT NULL,
              premise TEXT NOT NULL, ordinal INTEGER NOT NULL,
              PRIMARY KEY(user_id, group_id, premise));
            CREATE INDEX IF NOT EXISTS support_members_premise
              ON support_members(user_id, premise);
            CREATE INDEX IF NOT EXISTS support_members_lookup
              ON support_members(user_id, premise, group_id);
            CREATE TABLE IF NOT EXISTS support_decisions(
              user_id TEXT NOT NULL, node TEXT NOT NULL, event_seq INTEGER NOT NULL,
              revision INTEGER NOT NULL, action TEXT NOT NULL,
              decided_by TEXT NOT NULL, actor TEXT NOT NULL,
              PRIMARY KEY(user_id, node, event_seq));
            CREATE INDEX IF NOT EXISTS support_decisions_node
              ON support_decisions(user_id, node, revision, event_seq);
            CREATE INDEX IF NOT EXISTS support_decisions_revision
              ON support_decisions(user_id, revision);
            CREATE TABLE IF NOT EXISTS support_current(
              user_id TEXT NOT NULL, node TEXT NOT NULL,
              state TEXT NOT NULL, groups TEXT NOT NULL, intrinsic TEXT NOT NULL,
              computed_rev INTEGER NOT NULL,
              PRIMARY KEY(user_id, node));
            CREATE TABLE IF NOT EXISTS support_progress(
              user_id TEXT PRIMARY KEY, scanned_rev INTEGER NOT NULL,
              synced_rev INTEGER NOT NULL, synced_day TEXT NOT NULL,
              graph_hash TEXT NOT NULL DEFAULT '',
              trust_at INTEGER NOT NULL DEFAULT 0,
              node_count INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS support_status(
              user_id TEXT NOT NULL, node TEXT NOT NULL, subject TEXT NOT NULL,
              action TEXT NOT NULL, revision INTEGER NOT NULL, effective TEXT NOT NULL,
              PRIMARY KEY(user_id, node));
            CREATE INDEX IF NOT EXISTS support_status_subject
              ON support_status(user_id, subject, revision);
            CREATE INDEX IF NOT EXISTS support_status_revision
              ON support_status(user_id, revision);
            CREATE TABLE IF NOT EXISTS support_provisions(
              user_id TEXT NOT NULL, node TEXT NOT NULL, subject TEXT NOT NULL,
              revision INTEGER NOT NULL,
              PRIMARY KEY(user_id, node));
            CREATE INDEX IF NOT EXISTS support_provisions_subject
              ON support_provisions(user_id, subject);
            CREATE TABLE IF NOT EXISTS support_properties(
              user_id TEXT NOT NULL, node TEXT NOT NULL, subject TEXT NOT NULL,
              relation TEXT NOT NULL, value TEXT NOT NULL, revision INTEGER NOT NULL,
              effective TEXT NOT NULL DEFAULT '',
              PRIMARY KEY(user_id, node));
            CREATE INDEX IF NOT EXISTS support_properties_key
              ON support_properties(user_id, subject, relation, revision);
            CREATE INDEX IF NOT EXISTS support_properties_revision
              ON support_properties(user_id, revision);
            CREATE TABLE IF NOT EXISTS support_edits(
              user_id TEXT NOT NULL, group_id TEXT NOT NULL,
              PRIMARY KEY(user_id, group_id)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS support_roots(
              user_id TEXT NOT NULL, root TEXT NOT NULL, group_id TEXT NOT NULL,
              PRIMARY KEY(user_id, root, group_id)) WITHOUT ROWID;
            CREATE TRIGGER IF NOT EXISTS support_groups_added AFTER INSERT ON support_groups
              BEGIN INSERT OR IGNORE INTO support_edits VALUES(NEW.user_id, NEW.group_id); END;
            CREATE TRIGGER IF NOT EXISTS support_groups_changed AFTER UPDATE ON support_groups
              BEGIN INSERT OR IGNORE INTO support_edits VALUES(NEW.user_id, NEW.group_id); END;
            CREATE TRIGGER IF NOT EXISTS support_groups_removed AFTER DELETE ON support_groups
              BEGIN INSERT OR IGNORE INTO support_edits VALUES(OLD.user_id, OLD.group_id); END;
            CREATE TRIGGER IF NOT EXISTS support_members_added AFTER INSERT ON support_members
              BEGIN INSERT OR IGNORE INTO support_edits VALUES(NEW.user_id, NEW.group_id); END;
            CREATE TRIGGER IF NOT EXISTS support_members_changed AFTER UPDATE ON support_members
              BEGIN INSERT OR IGNORE INTO support_edits VALUES(NEW.user_id, NEW.group_id); END;
            CREATE TRIGGER IF NOT EXISTS support_members_removed AFTER DELETE ON support_members
              BEGIN INSERT OR IGNORE INTO support_edits VALUES(OLD.user_id, OLD.group_id); END;
            CREATE INDEX IF NOT EXISTS fact_status_events_revision
              ON fact_status_events(user_id, decided_revision);
            CREATE INDEX IF NOT EXISTS temporal_facts_revision
              ON temporal_facts(user_id, revision);
            CREATE INDEX IF NOT EXISTS memory_stats_updated
              ON memory_stats(user_id, updated_at);
"""

# 按 scope 清理时一并删除的表: 本层各表, 加上事实状态与依赖相关、此前漏登记的两张表
# (``fact_support`` 的边与 ``fact_status_events`` 的事件都以消息 ID 定位, 清理作用域后
# 若残留, 同一请求 ID 重新写入时会继承旧状态)。结构变更日志排在最后: 删依赖组时
# 触发器还会往日志里记一笔, 清理它必须在删完之后。
SUPPORT_SCOPE_TABLES = (
    "support_groups",
    "support_members",
    "support_decisions",
    "support_current",
    "support_progress",
    "support_status",
    "support_provisions",
    "support_properties",
    "support_roots",
    "support_shadow",
    "fact_support",
    "fact_status_events",
    "support_edits",
)
