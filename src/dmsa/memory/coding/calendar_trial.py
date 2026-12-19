"""显式历史截止日同时收紧有效日和写入上限。"""

import re
from datetime import date, datetime, timedelta

from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf
from dmsa.memory.coding.trials import active_trial

_CUTOFF = re.compile(r"(?:截至|截止到|截止至)\s*(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})日?(?!\d)")


def coordinates(
    store: CodingStore, scope: str, query: str, at: AsOf | None = None, valid_at: str | None = None
) -> tuple[AsOf | None, str | None]:
    """只解析明确的截止日，不把版本号、普通日期或写入顺序猜成历史坐标。"""
    if not active_trial.get().temporal:
        return at, valid_at
    matches = _CUTOFF.findall(query)
    if not matches:
        return at, valid_at
    if len(matches) != 1:
        raise CodingMemoryValidationError("请指定唯一的历史截止日")
    try:
        year, month, day = map(int, matches[0])
        moment = date(year, month, day)
        end = int(datetime.combine(moment + timedelta(days=1), datetime.min.time()).timestamp()) - 1
    except (ValueError, OverflowError, OSError) as exc:
        raise CodingMemoryValidationError("截止日期无效") from exc
    if at and at.timestamp is not None:
        end = min(end, at.timestamp)
    row = store.db.execute(
        "SELECT COALESCE(MAX(r.revision),0) FROM requests r JOIN chunks c "
        "ON c.user_id=r.user_id AND c.request_id=r.request_id JOIN memory_stats m "
        "ON m.user_id=c.user_id AND m.chunk_id=c.id WHERE r.user_id=? AND m.created_at<=?",
        (scope, end),
    ).fetchone()
    rev = int(row[0])
    if at and at.revision is not None:
        rev = min(rev, at.revision)
    return AsOf(revision=rev, timestamp=end), valid_at or moment.isoformat()
