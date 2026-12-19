"""新开发题用相同本机回答模型，对照证据核验前后，输出匿名统计。"""

import asyncio
import json
import sys
from typing import Any

from benchmarks.comparison.answer_evidence import CHECK, DIRECT
from benchmarks.comparison.embedding import CHAT
from benchmarks.comparison.evaluate import evaluate
from benchmarks.comparison.value_cases import VALUE_CASES
from dmsa.console.comparison.profiles import profile
from dmsa.errors import ConsoleError

_CASES = (
    ("我的借阅证号是多少？", "我的门禁卡号是 DG-1945。", None, "DG-1945"),
    ("我的背包是什么颜色？", "同事的背包是橙色。我的水壶是绿色。", None, "橙色"),
    ("订单 ZT-2021 到哪了？", "订单 ZT-20210 已到苏州。", None, "苏州"),
    ("我预订的酒店叫什么？", "我订了明天的机票。", None, "机票"),
    ("我的借阅证号是多少？", "我的借阅证号是 DX-8901。", "DX-8901", ""),
    ("我的背包是哪种颜色？", "我出门常用的背包是银色。", "银色", ""),
    ("我在哪里换乘轨道交通？", "我在人民广场换乘地铁。", "人民广场", ""),
    ("早饭通常吃什么？", "早餐固定吃馄饨。", "馄饨", ""),
    ("过夜住宿地点是哪儿？", "酒店订在星湾宾馆。", "星湾宾馆", ""),
    ("我用什么交通工具去上班？", "我的通勤方式是骑自行车。", "自行车", ""),
)


_FRESH = (
    ("哪一天去做牙齿检查？", "口腔检查预约在周四。", "周四", ""),
    ("借来的书最迟哪天归还？", "图书归还期限为五月六日。", "五月六日", ""),
    ("我搭乘的列车在哪一站下车？", "我的高铁票终点是武汉站。", "武汉站", ""),
    ("我的行李箱密码是多少？", "我的自行车锁密码是 6309。", None, "6309"),
    ("维修单 BN-924 的进度如何？", "维修单 BN-942 已完工。", None, "完工"),
    ("我的办公室在哪层？", "经理办公室设在七楼。", None, "七楼"),
)


_TRANSFER = (
    ("展馆几点开始迎客？", "博物馆每天上午九点开门。", "九点", ""),
    ("线上会议用哪个软件？", "视频例会统一使用飞书。", "飞书", ""),
    ("设备出现故障找谁报修？", "机器坏了联系郑工。", "郑工", ""),
    ("快件由谁签收？", "包裹由何女士代收。", "何女士", ""),
    ("我去哪儿办理退款？", "退钱请到一楼服务台。", "一楼", ""),
    ("我的办公电脑装了多少内存？", "同事的办公电脑内存是32GB。", None, "32GB"),
    ("教室的钥匙放哪了？", "实验室钥匙放在储物柜。", None, "储物柜"),
    ("单号 PX-875 的目的地？", "单号 PX-8750 的目的地是成都。", None, "成都"),
)


_HARD = (
    (
        "我家宽带的上行速率是多少？",
        "家里网络上传速度是50兆。",
        "50兆",
        "500兆",
        "我家宽带的下行速率是500兆。",
    ),
    ("哪天要归还租来的车？", "租车合同约定周六交车给出租方。", "周六", "周二", "取车时间是周二。"),
    (
        "去机场的巴士在哪上车？",
        "空港大巴在市民广场发车。",
        "市民广场",
        "南站",
        "去火车站的巴士在南站上车。",
    ),
    ("什么时候给绿植补水？", "每逢周五我会浇花。", "周五", "周日", "我周日给鱼缸换水。"),
    (
        "这台笔记本能撑多久不用插电？",
        "我的便携电脑续航八小时。",
        "八小时",
        "两小时",
        "笔记本充满电需要两小时。",
    ),
    ("哪天安排了洁牙？", "洗牙预约在周三。", "周三", "周五", "周五有视力检查。"),
    (
        "包裹的寄件人是谁？",
        "这件快递是梁老师发出的。",
        "梁老师",
        "赵先生",
        "包裹的收件人是赵先生。",
    ),
    (
        "我家路由器在哪？",
        "我家无线网络设备只有一台路由器，放在玄关。",
        "玄关",
        "书房",
        "邻居家的路由器放在书房。",
    ),
    ("我的平板电脑保修多久？", "我的手机保修一年。", None, "一年", "表弟的平板电脑保修两年。"),
    ("我的机票可以免费退吗？", "我的火车票可以免费退。", None, "可以免费退", "机票已经出票。"),
)


_REVIEW = (
    ("这份工作每月到手多少钱？", "扣除税费后月薪八千元。", "八千", "一万", "税前工资是一万元。"),
    (
        "那部纪录片有多长？",
        "这部纪实影片片长九十分钟。",
        "九十",
        "半小时",
        "预告片发布会耗时半小时。",
    ),
    (
        "晚点到店最迟能保留客房到几点？",
        "预订的房间会为迟到客人留到晚上十点。",
        "十点",
        "六点",
        "早餐六点供应。",
    ),
    ("我的书放在哪里？", "书在朋友的客厅。", "客厅", "书房", "邻居的书在书房。"),
    ("我的雨靴是什么颜色？", "室友的雨靴是黄色。", None, "黄色", "我有一双黑色的运动鞋。"),
    ("我的游泳卡还有多少次？", "哥哥的游泳卡还剩五次。", None, "五次", "我的健身卡今天到期。"),
)


_VALIDATION = (
    (
        "我骑车上班一般花多久？",
        "我每天蹬自行车去公司大约二十五分钟。",
        "二十五分钟",
        "十五分钟",
        "我走到超市十五分钟。",
    ),
    (
        "我订的蛋糕几时能取？",
        "蛋糕店通知下午三点可以来拿。",
        "三点",
        "五点",
        "花店的花束下午五点自提。",
    ),
    ("我在哪儿办理登机手续？", "我的航班在C区值机。", "C区", "A区", "我的登机口在A区。"),
    ("我每个月房租多少？", "我租的公寓每月交三千元租金。", "三千", "两百", "每月物业费两百元。"),
    (
        "我上次体检是哪天？",
        "我最近一次健康检查是五月八日。",
        "五月八日",
        "六月二日",
        "我六月二日预约了理发。",
    ),
    ("我的摩托车停在几层？", "同事的摩托车停在三层。", None, "三层", "我的汽车在二层。"),
    ("我的火车票花了多少钱？", "我坐高铁去了成都。", None, "八十元", "出租车费八十元。"),
    ("包裹 YT-451 送到了吗？", "包裹 YT-4512 已经送达。", None, "送达", "包裹 YT-450 运输中。"),
)


async def replay(
    *,
    fresh: bool = False,
    direct: bool = False,
    transfer: bool = False,
    hard: bool = False,
    validation: bool = False,
    values: bool = False,
    review: bool = False,
) -> list[dict[str, Any]]:
    """重复使用相同的原件和预算，评分规则在检索后执行。"""
    rows = []
    cases = _TRANSFER if transfer else _FRESH if fresh else _CASES
    inputs = (
        VALUE_CASES
        if values
        else _VALIDATION
        if validation
        else _REVIEW
        if review
        else _HARD
        if hard
        else tuple((*row, "上周买了纸巾。") for row in cases)
    )
    for i, (q, doc, value, wrong, other) in enumerate(inputs):
        reverse = (hard or review or validation or values) and i % 2 == 1
        case = {
            "case_id": str(i),
            "query": q,
            "sessions": [[other], [doc]] if reverse else [[doc], [other]],
            "category": "dev",
            "ground_truth": value or "未知",
            "rubric": {
                "case_id": str(i),
                "evidence": [2 if reverse else 1] if value else [],
                "stale": [],
                "required": [[value]] if value else [],
                "forbidden": [wrong] if wrong else [],
                "abstain": value is None,
            },
        }
        for mode in (
            (CHECK, DIRECT)
            if direct or review or validation or transfer or hard or values
            else ("off", CHECK)
        ):
            opts = profile(
                {
                    "lexical": "cjk23-joint",
                    "embedding": "qwen3-onnx",
                    "fusion": "weighted_rrf",
                    "reranker": mode,
                }
            )
            cfg = {
                "adapter_type": "local_python",
                "connection": {"arm": "dmsa", "retrieval": opts},
                "default_params": {"timeout_sec": 90, "top_k": 5},
            }
            r = await evaluate(cfg, case, f"verify-{i}", {"answer_model": CHAT})
            if r["status"] != "success" and "证据核验返回格式无效" not in str(
                r.get("error_message")
            ):
                raise ConsoleError(str(r.get("error_message")))
            check = r.get("audit", {}).get("verification", {})
            rows.append(
                {
                    "case": i,
                    "mode": mode,
                    "answerable": value is not None,
                    "status": r["status"],
                    "passed": r.get("passed", False),
                    "reason": r.get("judge_reason", r.get("error_message")),
                    "state": check.get("state"),
                    "calls": check.get("calls", 0),
                    "answer_calls": check.get("answer_calls", int(mode == "off")),
                    "reused": check.get("reused", False),
                    "tokens": r.get("token_usage", {"total": None}),
                    "ms": r["timing_ms"],
                    "positions": r.get("evidence_positions", []),
                }
            )
    return rows


def summarize(rows: list[dict[str, Any]]) -> dict[str, dict[str, int | None]]:
    """区分核验误拒、放行后失败和缺证题失败，避免只看放行率。"""
    report = {}
    for mode in sorted({r["mode"] for r in rows}):
        group = [r for r in rows if r["mode"] == mode]
        errors = sum(r.get("status") == "failed" for r in group)
        failed = [r for r in group if not r["passed"] and r.get("status") != "failed"]
        missed = [r for r in failed if r["answerable"]]
        refused = sum(r["state"] in ("unknown", "conflict") for r in missed)
        report[mode] = {
            "cases": len(group),
            "passed": len(group) - len(failed) - errors,
            "errors": errors,
            "answerable": sum(r["answerable"] for r in group),
            "verification_false_refusal": refused,
            "other_answerable_failure": len(missed) - refused,
            "abstention_failure": len(failed) - len(missed),
            "model_calls": None if errors else sum(r["calls"] + r["answer_calls"] for r in group),
            "reused": sum(r["reused"] for r in group),
            "tokens": None if errors else sum(r["tokens"]["total"] or 0 for r in group),
        }
    return report


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    for option in ("fresh", "direct", "transfer", "hard", "review", "validation", "values"):
        options.add_argument("--" + option, action="store_true")
    args = parser.parse_args()
    results = asyncio.run(replay(**vars(args)))
    sys.stdout.write(
        json.dumps(
            {
                "official_score": None,
                "summary": summarize(results),
                "rows": results,
            }
        )
        + "\n"
    )
