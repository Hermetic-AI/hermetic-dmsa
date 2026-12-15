"""索引延迟: 累加器落后于账本、甚至被写坏时, 读取路径与统一核验照常给出正确结论.

累加器只是可随时重建的缓存, 读取从不消费它 (任务书: 「延迟更新的缓存按版本隔离」)。
这条不变量是「多条读取路径、多个进程、重启前后一致」与「不在写入路径上维护索引」两个
设计结论的前提, 所以单独守住。
"""

from __future__ import annotations

from pathlib import Path

from tests.support_state_support import CONCLUSION, QUERY, find
from tests.test_support_propagation import Chain, both_groups_fail


def test_reads_do_not_depend_on_the_index(tmp_path: Path) -> None:
    """正常路径: 决定之后索引尚未同步时, 读取已经是新状态; 索引被写坏也不受影响."""
    chain = Chain(tmp_path / "a")
    chain.mem.sync_support("u")
    conclusion = chain.conclusion
    assert any(text.startswith(CONCLUSION) for text in find(chain.mem, QUERY))

    # 两组依据都不完整 (只撤销出差安排时特批那一组仍完整, 结论仍有效)。
    both_groups_fail(chain)

    # 索引还停在撤销之前。
    assert chain.indexed()[conclusion] == "supported"
    assert chain.replay()[conclusion] == "pending"
    assert not any(text.startswith(CONCLUSION) for text in find(chain.mem, QUERY))

    chain.db.execute(
        "UPDATE support_current SET state='supported' WHERE user_id='u' AND node=?",
        (conclusion,),
    )
    assert chain.replay()[conclusion] == "pending"
    assert not any(text.startswith(CONCLUSION) for text in find(chain.mem, QUERY))

    # 同步之后索引追上账本, 三处实现一致。
    chain.mem.sync_support("u")
    assert chain.indexed() == chain.rebuilt() == chain.replay()
    assert chain.mem.verify_support_index("u")["consistent"] is True
    chain.mem.close()
