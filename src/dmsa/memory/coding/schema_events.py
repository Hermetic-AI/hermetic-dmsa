"""状态事件表结构: 事实与观测的只追加决定账本及其旧库回填语句.

从 :mod:`dmsa.memory.coding.schema` 拆出（该文件超过 300 行的硬规范上限）.
每张状态表都配套一张事件表: 状态表只存当前决定、会被后续决定覆盖, 事件表
逐条追加、供按版本回放历史. ``event_seq`` 是同一键的决定追加顺序（回看排序键）,
``decided_revision`` 是决定归属的写入版本（回看过滤键）, ``actor_kind`` 区分
``system``（自动归位/传播）/ ``explicit``（显式决定）/ ``backfill``（旧库回填）.

回填语义: 既有状态行只证明「自 decided_revision 起状态如此」, 更早区间属于
历史未知, 仅在有原始事件时重建.
"""

FACT_STATUS_EVENTS_SCHEMA = """
            CREATE TABLE IF NOT EXISTS fact_status_events(
              user_id TEXT NOT NULL, mid TEXT NOT NULL, body TEXT NOT NULL,
              event_seq INTEGER NOT NULL, decided_revision INTEGER NOT NULL,
              state TEXT NOT NULL, decided_by TEXT NOT NULL, actor_kind TEXT NOT NULL,
              PRIMARY KEY(user_id, mid, body, event_seq));
            CREATE INDEX IF NOT EXISTS fact_status_events_lookup
              ON fact_status_events(user_id, mid, body, decided_revision, event_seq);
"""

FACT_STATUS_EVENTS_BACKFILL = """
            INSERT INTO fact_status_events(
              user_id, mid, body, event_seq, decided_revision, state, decided_by, actor_kind)
            SELECT s.user_id, s.mid, s.body, 0, s.decided_revision, s.state,
              s.decided_by, 'backfill'
            FROM fact_status s WHERE NOT EXISTS (
              SELECT 1 FROM fact_status_events e WHERE e.user_id=s.user_id
              AND e.mid=s.mid AND e.body=s.body);
"""

OBSERVATION_STATUS_EVENTS_SCHEMA = """
            CREATE TABLE IF NOT EXISTS observation_status_events(
              user_id TEXT NOT NULL, session_id TEXT NOT NULL, mid TEXT NOT NULL,
              quote TEXT NOT NULL, metric TEXT NOT NULL, cond_key TEXT NOT NULL,
              event_seq INTEGER NOT NULL, decided_revision INTEGER NOT NULL,
              state TEXT NOT NULL, decided_by TEXT NOT NULL, actor_kind TEXT NOT NULL,
              PRIMARY KEY(user_id, session_id, mid, quote, metric, cond_key, event_seq));
            CREATE INDEX IF NOT EXISTS observation_status_events_lookup
              ON observation_status_events(
                user_id, session_id, mid, quote, metric, cond_key, decided_revision, event_seq);
"""

OBSERVATION_STATUS_EVENTS_BACKFILL = """
            INSERT INTO observation_status_events(
              user_id, session_id, mid, quote, metric, cond_key,
              event_seq, decided_revision, state, decided_by, actor_kind)
            SELECT s.user_id, s.session_id, s.mid, s.quote, s.metric, s.cond_key,
              0, s.decided_revision, s.state, s.decided_by, 'backfill'
            FROM observation_status s WHERE NOT EXISTS (
              SELECT 1 FROM observation_status_events e
              WHERE e.user_id=s.user_id AND e.session_id=s.session_id
              AND e.mid=s.mid AND e.quote=s.quote AND e.metric=s.metric
              AND e.cond_key=s.cond_key);
"""
