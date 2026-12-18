"""跨模态检索视图，所有指针在读取时复核用户和仓库作用域。

事实视图在两个开关下的核对 (统一判定、方向 01 的可见性、候选补入与有界补位) 在
:mod:`dmsa.memory.kernel.support_policy_gate`; 这里只负责按开关分派。
"""

from datetime import date
from typing import Any

from dmsa.memory.adapters.media import DETAIL, ImagePart, ocr_hits, render_event, visual_hits
from dmsa.memory.adapters.text import fact_hits, valid_date
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.ids import scope_key
from dmsa.memory.coding.models import SearchHit, SearchPolicy, require_identifier
from dmsa.memory.coding.read_frame import authorized
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf
from dmsa.memory.kernel.evidence_render import SEPARATOR
from dmsa.memory.kernel.support_gate import segments
from dmsa.memory.kernel.support_policy_gate import current_fact_hits, visible_fact_hits
from dmsa.memory.kernel.support_store import history_floor
from dmsa.memory.kernel.task_lineage import ProjectionCache
from dmsa.memory.kernel.task_state import task_state


class EvidenceViews:
    """按需解析事实和资产，不向通用索引注入图像字节。"""

    def __init__(self, store: CodingStore) -> None:
        """复用写入事务所用的作用域存储。"""
        self.store = store
        self._task_cache = ProjectionCache()

    def task_state(
        self,
        query: str,
        user: str,
        repo: str,
        k: int,
        policy: SearchPolicy,
        revision: int | None,
        valid_at: str | None,
    ) -> dict[str, Any]:
        """按请求恢复可追溯的项目字段，未确定的字段另列。"""
        return task_state(
            self.store,
            policy,
            query,
            user,
            repo,
            k,
            revision,
            valid_date(valid_at) if valid_at is not None else None,
            self._task_cache,
        )

    def resolve(
        self,
        query: str,
        user: str,
        repo: str,
        k: int,
        images: tuple[ImagePart, ...],
        valid_at: str | None,
        revision: int | None,
        policy: SearchPolicy | None = None,
    ) -> list[SearchHit] | None:
        """返回匹配的专项证据；未命中由通用检索继续处理。

        `policy` 为空时行为与原来完全一致。证据状态开关打开时按统一判定剔除非现行
        断言; 只打开条件化更新开关时, 事实视图只按方向 01 的可见性过滤。
        """
        require_identifier(user, "user_id")
        scope = scope_key(user, repo)
        with self.store.lock:
            day = valid_date(valid_at) if valid_at else date.today().isoformat()
            if images:
                hits = visual_hits(self.store.db, scope, images, k, revision)
                if hits:
                    return hits
            if DETAIL.search(query):
                text_matches = ocr_hits(self.store.db, scope, query, revision, k)
                if text_matches:
                    return text_matches
            epoch = self.store.revision(scope)
            active = policy and (policy.recheck or policy.evidence_sets or policy.source_span)
            if active and revision is not None and revision < history_floor(self.store.db, scope):
                return []
            if policy is not None and policy.support_state:
                listed = current_fact_hits(
                    self.store.db, scope, query, k, day, revision, claims=policy.scope_revision > 0
                )
            else:
                listed = fact_hits(self.store.db, scope, query, k, day, revision)
                if listed is not None and policy is not None and policy.scope_revision:
                    listed = visible_fact_hits(
                        self.store.db,
                        scope,
                        listed,
                        valid_at=day,
                        known_rev=revision,
                        query=query,
                    )
            if listed and active and policy:
                return self._facts(listed, scope, epoch, revision, k, policy)
            return listed

    def _facts(
        self,
        hits: list[SearchHit],
        scope: str,
        epoch: int,
        revision: int | None,
        k: int,
        policy: SearchPolicy,
    ) -> list[SearchHit]:
        """专项事实视图按完整来源链授权与结算，不截断第二跳。"""
        parsed = segments(hits)
        mids = {mid for _, parts in parsed for mid, _, _ in parts}
        if not mids:
            return []
        slots = ",".join("?" for _ in mids)
        sources: dict[str, set[str]] = {}
        for mid, cid in self.store.db.execute(
            f"SELECT message_id,id FROM chunks WHERE user_id=? AND message_id IN ({slots})",
            (scope, *mids),
        ):
            sources.setdefault(mid, set()).add(cid)
        as_of = AsOf(revision=revision) if revision is not None else None
        allowed = authorized(
            self.store,
            scope,
            as_of,
            epoch if revision is None else revision,
            set().union(*sources.values()),
        )
        result: list[SearchHit] = []
        for hit, parts in parsed:
            if not parts or not all(
                sources.get(mid) and sources[mid] <= allowed for mid, _, _ in parts
            ):
                continue
            text = SEPARATOR.join([*(h.content for h in result), hit.content])
            if len(text) <= policy.max_chars and estimate_tokens(text) <= policy.max_tokens:
                result.append(hit)
            if len(result) >= k:
                break
        return result if self.store.revision(scope) == epoch else []

    def deliver(
        self, rows: list[dict[str, Any]], user: str, repo: str, query: str, requested: bool
    ) -> None:
        """只给需要视觉细节的第一条媒体证据提升保真度。"""
        if not requested and not DETAIL.search(query):
            return
        scope = scope_key(user, repo)
        with self.store.lock:
            for row in rows:
                content = render_event(
                    self.store.db, scope, SearchHit(row["id"], "", row["score"]), query
                )
                if content:
                    row["content"] = content
                    return
