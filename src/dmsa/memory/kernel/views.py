"""跨模态检索视图，所有指针在读取时复核用户和仓库作用域。"""

from datetime import date
from typing import Any

from dmsa.memory.adapters.media import DETAIL, ImagePart, ocr_hits, render_event, visual_hits
from dmsa.memory.adapters.text import fact_hits, valid_date
from dmsa.memory.coding.ids import scope_key
from dmsa.memory.coding.models import SearchHit, require_identifier
from dmsa.memory.coding.storage import CodingStore


class EvidenceViews:
    """按需解析事实和资产，不向通用索引注入图像字节。"""

    def __init__(self, store: CodingStore) -> None:
        """复用写入事务所用的作用域存储。"""
        self.store = store

    def resolve(
        self,
        query: str,
        user: str,
        repo: str,
        k: int,
        images: tuple[ImagePart, ...],
        valid_at: str | None,
        revision: int | None,
    ) -> list[SearchHit] | None:
        """返回匹配的专项证据；未命中由通用检索继续处理。"""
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
            return fact_hits(self.store.db, scope, query, k, day, revision)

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
