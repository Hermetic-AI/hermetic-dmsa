"""跨片读取只接受 Add 绑定且同一快照全部授权的原件。"""

from __future__ import annotations

from collections.abc import Mapping

from dmsa.memory.coding.ids import chunk_id, message_id
from dmsa.memory.coding.read_frame import ReadFrame
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.kernel.source_span import bound_digest, span_choices
from dmsa.memory.kernel.span_types import SpanChoices, SpanPart, SpanSource
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_policy_gate import policy_gate
from dmsa.memory.kernel.verbatim_intent import active_intent

DENIED = SpanChoices("unauthorized")


class SourceChoices:
    """按装包实际访问的切片核准，扩展前提与首轮走同一入口。"""

    def __init__(self, store: CodingStore, frame: ReadFrame) -> None:
        """每次装包单独缓存，禁止跨请求复用。"""
        self.store = store
        self.frame = frame
        self.preserve_row: set[str] = set()
        self.cache: dict[str, SpanChoices] = {}

    def resolve(
        self, rows: Mapping[str, Mapping[str, object]], gate: GateResult | None
    ) -> dict[str, SpanChoices]:
        """只处理已过装包闸门的原件。"""
        self.frame.verify(rows)
        for cid in rows:
            if cid in self.frame and cid not in self.cache:
                self._load(cid, rows[cid], gate)
        self.frame.choices = {
            cid: self.cache.get(cid, DENIED) for cid in rows if cid not in self.preserve_row
        }
        return self.frame.choices

    def _load(self, cid: str, row_data: Mapping[str, object], packed: GateResult | None) -> None:
        db = self.store.db
        f = self.frame
        row = db.execute(
            "SELECT c.message_id,b.revision,b.digest,b.request_id,b.session_id,m.ordinal,m.role "
            "FROM chunks c JOIN source_bindings b USING(user_id,message_id,request_id,session_id) "
            "JOIN messages m ON m.user_id=c.user_id AND m.id=c.message_id "
            "AND m.request_id=c.request_id AND m.session_id=c.session_id "
            "JOIN requests r ON r.user_id=b.user_id AND r.request_id=b.request_id "
            "AND r.session_id=b.session_id AND r.revision=b.revision "
            "WHERE c.user_id=? AND c.id=? AND b.revision<=?",
            (f.scope, cid, f.known),
        ).fetchone()
        if not row:
            return
        mid, rev, digest, request, session, ordinal, role = row
        if type(rev) is not int or rev <= 0 or mid != message_id(f.scope, request, ordinal):
            return
        records = db.execute(
            "SELECT c.id,c.start,c.end,c.request_id,c.session_id,c.role,s.first_revision "
            "FROM chunks c LEFT JOIN memory_stats s ON s.user_id=c.user_id AND s.chunk_id=c.id "
            "WHERE c.user_id=? AND c.message_id=? ORDER BY c.start",
            (f.scope, mid),
        ).fetchall()
        ids = [str(r[0]) for r in records]
        self.cache.update(dict.fromkeys(ids, DENIED))
        f.verify(ids)
        if not ids or any(i not in f for i in ids):
            return
        if any(
            tuple(r[3:]) != (request, session, role, rev) or r[0] != chunk_id(mid, r[1], r[2])
            for r in records
        ):
            return
        gate = policy_gate(
            db, f.scope, ids, policy=f.policy, query=f.query, valid_at=f.day, known_rev=f.known
        )
        if gate.dropped or (len(ids) > 1 and (gate.rewrites or gate.notes)):
            return
        original = db.execute(
            "SELECT content FROM messages WHERE user_id=? AND id=?", (f.scope, mid)
        ).fetchone()
        if (
            not original
            or not original[0].strip()
            or bound_digest(f.scope, mid, rev, original[0]) != digest
        ):
            return
        source = SpanSource(f.scope, mid, rev, digest, f.epoch)
        parts = tuple(
            SpanPart(source, r[0], r[1], True)
            for r in db.execute(
                "SELECT start,text FROM chunks WHERE user_id=? AND message_id=? ORDER BY start",
                (f.scope, mid),
            )
        )
        if len(records) != len(parts):
            return
        if any(r[2] - r[1] != len(p.text) for r, p in zip(records, parts, strict=True)):
            return
        single = len(ids) == 1 and records[0][1] == 0 and parts[0].text == original[0]
        if gate.rewrites:
            # 只能沿用已核准的单片改写，禁用原文长短档。
            change = gate.rewrites.get(cid)
            if (
                single
                and change
                and packed
                and packed.rewrites.get(cid) == change
                and (row_data["start"], row_data["end"], row_data["text"]) == change
                and original[0][change[0] : change[1]] == change[2]
            ):
                self.preserve_row.add(cid)
            return
        whole = f.focus is not None and f.focus.get(cid) == row_data["text"] == original[0]
        intent = active_intent()
        literal = bool(
            intent
            and intent.original == f.query
            and intent.literal
            and row_data["text"] == original[0]
        )
        if single and (whole or literal or not f.policy.evidence_sets) and len(original[0]) <= 600:
            self.preserve_row.add(cid)
            return
        choices = span_choices(
            source, parts, f.query, scope=f.scope, epoch=f.epoch, known_rev=f.known
        )
        option = choices.short or choices.long
        if not option:
            if single and choices.reason == "anchor_missing":
                self.preserve_row.add(cid)
            return
        target = option.location.target
        for key, start, end, *_ in records:
            if len(ids) == 1 or (target and start <= target[0] < end):
                self.cache[key] = choices
