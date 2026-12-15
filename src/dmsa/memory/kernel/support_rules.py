"""原文行里的规则条款与主体状态: 识别文法与状态行索引.

事实索引只收录几种固定句式 (住在 / 搬到 / 喜欢 …), 而「依据失效」最常见的形态是:

    The employee policy allows business class for senior employees.   ← 条款: 主体允许什么
    The employee policy was cancelled last week.                      ← 状态: 同一主体已被取消

两句以同一个主体为主语, 原文明确表达了「这条允许来自这份政策」, 所以这是有出处的依赖,
不是模型猜测。本模块用确定性文法识别两类行:

- **条款行**: ``<主体> <允许 / 要求 / 涵盖 …>``。主体在该版本、该有效日下的最新状态是
  「已取消」时, 这一行不再有效 (判定见 :mod:`support_lines`);
- **状态行**: ``<主体> <已被取消 / 已恢复 …>``。同一主体只保留最新一条, 更早的状态行
  被取代 (与同键事实的「现行断言」同一口径)。

状态行与条款行在扫描显式引用的同一趟里按写入版本物化进 ``support_status`` 与
``support_provisions``, 所以回看更早的版本时, 后来才写入的取消不会倒流; 增量同步也靠条款索引找出
「某主体新出了一条状态」时该重判哪些条款行。没写日期的状态行与无日期事实同口径: 在所有有效日
都成立; 写了日期 (``on 2025-05-01`` / ``自 2025-05-01 起``) 的从该日起生效。既不是条款
也不是状态的原文行不受本规则影响; 两段文字只是相似不构成依赖。
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import date

from dmsa.memory.kernel.support_nodes import Node

STATUS_REVOKED = "revoked"
STATUS_RESTORED = "restored"

# 主语: 1–8 个不含标点的英文词, 或 1–30 个不含标点空白的中文字符; 首词不能是疑问、
# 条件连词或代词 (「If the policy was cancelled」说的是假设, 不是状态)。英文主语取
# 最短匹配, 让最左边的谓词决定主语到哪里为止。
_EN_HEAD = (
    r"(?!(?:was|were|is|are|has|have|had|did|does|do|will|can|could|should|shall|may|might|"
    r"if|when|unless|although|though|because|since|i|we|you|he|she|they|it)\b)"
    r"[A-Za-z0-9][\w'’\-]*(?:\s+[A-Za-z0-9][\w'’\-]*){0,7}?"
)
_ZH_HEAD = "(?!(?:因为|由于|如果|既然|虽然|但是|所以|而且|并且|我|我们|你|您|他|她|它|它们))"
_ZH_SUBJECT = rf"{_ZH_HEAD}[^\s，。！？,;:；：]{{1,30}}?"
_EN_LINK = r"(?:was|were|is|are|has been|have been|had been|got|gets|became|becomes)"
_EN_STOPPING = (
    r"cancelled|canceled|revoked|withdrawn|terminated|discontinued|deprecated|repealed|"
    r"abolished|voided|rescinded|suspended|expired|lapsed|dropped|scrapped|phased out|shut down"
)
_EN_RESTORING = (
    r"reinstated|restored|renewed|reactivated|re-?established|reintroduced|reissued|extended|"
    r"revived|re-?enabled|(?:back )?in effect again|back in effect|valid again"
)
_EN_NOT_IN_FORCE = (
    r"no longer (?:in effect|valid|available|active|offered|required|accepted|applicable)"
)
# 不带系动词的现状: 「X no longer applies」「X does not apply anymore」「X expired」。
_EN_STOPPED = (
    r"no longer (?:applies|stands|holds)|(?:does not|doesn't)\s+apply\b|expired|lapsed|ended"
)

_EN_STATUS = re.compile(
    rf"^(?P<subject>{_EN_HEAD})\s+(?:{_EN_LINK}\s+(?:\w+ly\s+)?"
    rf"(?P<predicate>{_EN_RESTORING}|{_EN_STOPPING}|{_EN_NOT_IN_FORCE})"
    rf"|(?P<plain>{_EN_STOPPED}))(?P<tail>[^?？]*)$",
    re.I,
)
_ZH_STATUS = re.compile(
    rf"^(?P<subject>{_ZH_SUBJECT})(?:(?:自|从)(?P<since>\d{{4}}-\d{{1,2}}-\d{{1,2}})\s*起?)?"
    r"(?:已经|已|被|现已|如今|现在|目前)?(?:正式|永久|暂时|全部)?"
    r"(?P<predicate>取消|撤销|作废|废止|废除|终止|解除|失效|过期|吊销|注销|停用|不再适用|"
    r"不再有效|不再执行|恢复生效|恢复|重新生效|续期|重新启用|延长)"
    r"(?P<tail>了?(?:自?\d{4}-\d{1,2}-\d{1,2}\s*起?|上周|昨天|上个月|去年)?)?[。.]?$"
)
_ZH_RESTORED = re.compile(r"恢复生效|恢复|重新生效|续期|重新启用|延长")
_EN_PREDS = (
    "allows?|allowed|permits?|permitted|authori[sz]es?|authori[sz]ed|approves?|approved|",
    "requires?|required|needs?|needed|demands?|demanded|mandates?|mandated|entitles?|entitled|",
    "covers?|covered|includes?|included|provides?|provided|offers?|offered|forbids?|forbade|",
    "forbidden|prohibits?|prohibited|bans?|banned|restricts?|restricted|limits?|limited|",
    "exempts?|exempted|grants?|granted|guarantees?|guaranteed|promises?|promised|says|said|",
    "states?|stated|specifies?|specified|stipulates?|stipulated|prescribes?|prescribed|",
    "applies to|pays?|paid|reimburses?|reimbursed|funds?|funded|is limited to|is capped at|",
    r"is valid (?:for|until|from)|must|can only|only (?:allows?|covers?|permits?|applies)|",
    r"(?:does not|doesn't|do not|don't) (?:allow|cover|permit|require|apply|include|"
    r"reimburse|pay)|",
    r"will (?:cover|pay|reimburse|allow|include)",
)
_EN_PREDICATE = "".join(_EN_PREDS)
_EN_PROVISION = re.compile(
    rf"^(?P<subject>{_EN_HEAD})\s+(?P<predicate>{_EN_PREDICATE})\b",
    re.I,
)
_ZH_PROVISION = re.compile(
    rf"^(?P<subject>{_ZH_SUBJECT})"
    r"(?:允许|准许|许可|要求|需要|规定|禁止|不得|涵盖|包含|包括|提供|给予|授予|限制|限于|"
    r"上限为|不得超过|免除|豁免|保障|承诺|适用于|报销|支付|承担)"
)
_ISO_DATE = re.compile(r"\d{4}-\d{1,2}-\d{1,2}")
_DETERMINERS = ("the ", "a ", "an ", "this ", "that ", "these ", "those ")


@dataclass(frozen=True)
class Status:
    """一条状态行识别出的内容; ``effective`` 是原文写明的生效日 (没写则为空串)."""

    subject: str
    action: str
    effective: str = ""


def line_offsets(text: str) -> list[tuple[int, int, str]]:
    """返回文本里每一行的 (起始, 正文结束, 去空白后的文字), 不含行尾换行."""
    offset, found = 0, []
    for line in text.splitlines(keepends=True):
        start, offset = offset, offset + len(line)
        found.append((start, start + len(line.rstrip("\r\n")), line.strip()))
    return found


def normalize_subject(text: str) -> str:
    """统一大小写与空白, 去掉冠词与指示词, 让「The policy」与「this policy」指同一主体."""
    words = " ".join(text.casefold().split())
    stripped = True
    while stripped:
        stripped = False
        for determiner in _DETERMINERS:
            if words.startswith(determiner):
                words, stripped = words[len(determiner) :], True
    return words


def _effective(tail: str) -> str:
    """取状态行里写明的第一个日期; 不是合法日历日期时按没写处理."""
    found = _ISO_DATE.search(tail)
    if not found:
        return ""
    year, month, day = (int(part) for part in found[0].split("-"))
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return ""


# 代码行几乎必含的字符, 以及代码行几乎必有的起首词: 命中其一就不做文法识别。
_CODE_CHARS = frozenset("{};=<>|\\`")
_CODE_HEADS = (
    "def ",
    "class ",
    "import ",
    "return ",
    "async ",
    "await ",
    "yield ",
    "raise ",
    "if ",
    "for ",
    "while ",
    "try:",
    "except",
    "with ",
    "lambda ",
    "#",
    "@",
    "```",
    ">>>",
)
_BULLET = re.compile(r"^(?:[-*•·]|\d+[.)])\s+")


def is_prose(text: str) -> bool:
    """粗筛: 像自然语言陈述句的行才值得做文法识别, 代码行直接跳过."""
    if any(ch in text for ch in _CODE_CHARS) or "()" in text or "->" in text:
        return False
    return not text.startswith(_CODE_HEADS)


def plain(text: str) -> str:
    """去掉列表项目符号, 让「- The policy allows …」也能按条款行识别."""
    return _BULLET.sub("", text.strip(), count=1)


def provision(text: str) -> str | None:
    """条款行返回它的主体 (规范化后), 否则返回 None."""
    body = plain(text)
    found = _EN_PROVISION.match(body) or _ZH_PROVISION.match(body)
    return normalize_subject(found["subject"]) if found else None


def status_statement(text: str) -> Status | None:
    """状态行返回 (主体, 已取消 / 已恢复, 生效日), 否则返回 None."""
    body = plain(text)
    found = _EN_STATUS.match(body)
    if found:
        predicate = (found["predicate"] or found["plain"] or "").casefold()
        restoring = found["plain"] is None and re.search(_EN_RESTORING, predicate, re.I)
        action = STATUS_RESTORED if restoring else STATUS_REVOKED
        return Status(normalize_subject(found["subject"]), action, _effective(found["tail"]))
    found = _ZH_STATUS.match(body)
    if found:
        restored = _ZH_RESTORED.fullmatch(found["predicate"]) is not None
        action = STATUS_RESTORED if restored else STATUS_REVOKED
        effective = _effective(f"{found['since'] or ''} {found['tail'] or ''}")
        return Status(normalize_subject(found["subject"]), action, effective)
    return None


def index_status(
    db: sqlite3.Connection, scope: str, mid: str, content: str, revision: int
) -> int:
    """把一条使用者消息里的状态行登记进索引, 返回新增行数 (重复扫描幂等)."""
    added = 0
    for line in content.splitlines():
        text = line.strip()
        status = status_statement(text)
        if status is None:
            continue
        node = Node.line(scope, mid, text).id
        cursor = db.execute(
            "INSERT OR IGNORE INTO support_status VALUES(?,?,?,?,?,?)",
            (scope, node, status.subject, status.action, revision, status.effective),
        )
        added += cursor.rowcount > 0
    return added


def index_provisions(
    db: sqlite3.Connection, scope: str, mid: str, content: str, revision: int
) -> int:
    """把一条使用者消息里的条款行登记进索引 (主体 → 条款行), 返回新增行数 (重复扫描幂等)."""
    added = 0
    for line in content.splitlines():
        text = line.strip()
        subject = provision(text)
        if subject is None:
            continue
        cursor = db.execute(
            "INSERT OR IGNORE INTO support_provisions VALUES(?,?,?,?)",
            (scope, Node.line(scope, mid, text).id, subject, revision),
        )
        added += cursor.rowcount > 0
    return added


@dataclass(frozen=True)
class Latest:
    """主体在一个版本与有效日下的最新状态."""

    action: str
    node: str
    revision: int


def latest_status(
    db: sqlite3.Connection, scope: str, subject: str, day: str, rev: int
) -> Latest | None:
    """返回主体在该版本、该有效日下的最新状态 (没写日期的状态行在任何有效日都成立)."""
    row = db.execute(
        "SELECT action,node,revision FROM support_status WHERE user_id=? AND subject=? "
        "AND revision<=? AND (effective='' OR effective<=?) ORDER BY revision DESC,node DESC "
        "LIMIT 1",
        (scope, subject, rev, day),
    ).fetchone()
    return Latest(str(row[0]), str(row[1]), int(row[2])) if row else None


__all__ = [
    "STATUS_RESTORED",
    "STATUS_REVOKED",
    "Latest",
    "Status",
    "index_provisions",
    "index_status",
    "is_prose",
    "latest_status",
    "line_offsets",
    "normalize_subject",
    "plain",
    "provision",
    "status_statement",
]
