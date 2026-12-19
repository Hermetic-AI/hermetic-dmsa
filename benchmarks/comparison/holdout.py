"""生成待双审的合成留出池。生成器不调用检索、回答或评分模型。"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections.abc import Iterator
from pathlib import Path

from dmsa.console.comparison.evidence import validate_labels
from dmsa.console.comparison.store import Json

CATEGORIES = (
    "长期偏好",
    "同义改写",
    "连续更正",
    "一次性例外",
    "记忆过期",
    "确认删除",
    "拒绝删除",
    "跨业务",
    "跨用户",
    "多字段",
    "无依据拒答",
    "历史时点",
)
FIELDS = (
    ("座位", "在飞机上坐哪边", "过道", "靠窗", "中间座"),
    ("住宿", "旅馆的床怎么选", "双床房", "大床房", "套房"),
    ("饮食", "机上用餐", "素餐", "低盐餐", "清真餐"),
    ("出行", "长途交通工具", "高铁", "飞机", "大巴"),
    ("舱位", "订机票的等级", "商务舱", "经济舱", "头等舱"),
    ("发票", "报销凭据形式", "电子票", "纸质票", "邮寄票"),
    ("提醒", "用什么渠道通知我", "短信", "邮件", "电话"),
    ("楼层", "房间位置高低", "高楼层", "低楼层", "中间楼层"),
    ("航班时段", "一天中何时起飞", "清晨", "午后", "晚上"),
    ("酒店位置", "住在什么地段", "车站附近", "市中心", "机场附近"),
    ("接站", "抵达后的接驳方式", "专车", "地铁", "公交"),
    ("早餐", "早上吃什么", "面包", "粥", "鸡蛋"),
    ("饮料", "路上喝什么", "咖啡", "红茶", "白水"),
    ("枕头", "睡觉用的靠枕", "荞麦枕", "乳胶枕", "羽绒枕"),
    ("行李", "箱子跟人怎么走", "托运", "随身携带", "快递"),
    ("付款", "用什么结账", "信用卡", "现金", "借记卡"),
    ("行程单", "旅途计划的文件格式", "PDF", "表格", "纯文本"),
    ("租车", "自驾车辆类型", "轿车", "越野车", "商务车"),
    ("保险", "旅途保障范围", "延误险", "意外险", "行李险"),
    ("候车", "等火车去哪里", "休息室", "大厅", "站台"),
    ("用餐时间", "几点吃晚饭", "六点", "七点", "八点"),
    ("退房", "离店时段", "中午", "上午", "傍晚"),
    ("会议室", "开会怎样摆桌椅", "圆桌", "长桌", "剧院式"),
    ("传译", "会场语言支持", "同声传译", "交替传译", "文字翻译"),
    ("资料", "参会文件怎么拿", "云盘", "纸本", "优盘"),
    ("通勤", "从住所到办公室怎么走", "骑车", "步行", "班车"),
    ("休闲", "空闲时喜欢的活动", "游泳", "跑步", "散步"),
    ("选铺", "卧铺睡在哪一层", "下铺", "上铺", "中铺"),
    ("车厢", "列车乘坐区域", "静音车厢", "普通车厢", "餐车"),
    ("房间朝向", "客房窗户对着哪边", "朝南", "朝东", "朝北"),
)
NOISE = (
    "预算按上周的标准执行",
    "出发前检查证件",
    "客户已经收到合同",
    "会议延期两天",
    "明早再核对日期",
    "参会人员名单刚更新",
    "活动地点待定",
    "项目编号需要更正",
    "资料由主办方归档",
    "请把日历同步到工作账户",
)


def generate(seed: int = 781216) -> Iterator[Json]:
    """每类独立打乱三十个字段，每个用户只对应一道题。"""
    rng = random.Random(seed)
    for cat, category in enumerate(CATEGORIES):
        for j, f in enumerate(rng.sample(range(len(FIELDS)), 30)):
            key = f"reserved-{cat:02}-{j:02}"
            name, syn, *choices = FIELDS[f]
            value, old, third = rng.sample(choices, 3)
            owner = f"owner-{rng.getrandbits(96):024x}"
            ctx = {"owner": owner, "business": "出差", "as_of": "2026-10-01", "occasion": "下一次"}
            query = rng.choice(
                (
                    "按平时的习惯，我的{}怎么安排？",
                    "出差时我通常希望{}选什么？",
                    "帮我回忆一下，长期的{}偏好是什么？",
                )
            ).format(name)
            current = rng.choice(
                (
                    "我以后{}优先选{}。",
                    "请记住，我的{}长期偏好是{}。",
                    "平常安排{}就定{}，一直这样。",
                )
            ).format(name, value)
            items: list[tuple[str, Json]] = []
            required = [[value]]
            forbidden = [old, third]

            def add(
                tag: str,
                text: str,
                *,
                items: list[tuple[str, Json]] = items,
                default_owner: str = owner,
                **meta: str,
            ) -> None:
                items.append(
                    (
                        tag,
                        {
                            "role": "user",
                            "content": text,
                            "owner": default_owner,
                            "business": "出差",
                            **meta,
                        },
                    )
                )

            if cat == 1:
                query = f"还记得我说过{syn}的习惯吗？直接告诉我具体选择。"
            if cat == 2:
                add("old", f"我以前的{name}选{third}。")
                add("old", f"把{name}更正为{old}。")
                current = f"有变化，以后{name}改成{value}。"
            if cat in (4, 5, 10):
                forbidden = choices
                required = []
            if cat == 4:
                add("old", current, until="2026-09-01")
            elif cat == 5:
                add("old", current)
                add("gold", f"确认删除我的{name}偏好。")
            elif cat != 10:
                add("gold", current, at="2026-03-01")
            if cat == 3:
                add("old", f"仅这次{name}临时改用{old}。", occasion="本次")
            elif cat == 6:
                add("gold", f"不要删除我的{name}偏好，保留原记录。")
            elif cat == 7:
                add("old", f"我在私人旅行时{name}选{old}。", business="私人旅行")
            elif cat == 8:
                add("old", f"我的{name}一定选{old}。", owner=owner + "-other")
            elif cat == 9:
                second, _, extra, other, last = FIELDS[(f + 13) % len(FIELDS)]
                add("gold", f"还有，我的{second}一直选{extra}。")
                required.append([extra])
                forbidden.extend([other, last])
                query = f"请分别说出我长期的{name}和{second}偏好。"
            elif cat == 11:
                ctx["as_of"] = "2026-04-01"
                query = f"只看截至 2026 年 4 月 1 日的记录，我那时的{name}怎么选？"
                add("old", f"以后{name}选{old}。", at="2026-06-01")
            for _ in range((3, 12, 48)[j // 10] - len(items)):
                noise = {
                    "role": "user",
                    "content": f"备忘 {rng.randrange(100000, 999999)}，{rng.choice(NOISE)}。",
                }
                items.insert(rng.randrange(len(items) + 1), ("noise", noise))
            row = {
                "case_id": key,
                "category": category,
                "context": ctx,
                "query": query,
                "sessions": [[v] for _, v in items],
                "ground_truth": "、".join(g[0] for g in required) or "暂无有效偏好，请确认",
                "rubric": {
                    "case_id": key,
                    "required": required,
                    "forbidden": forbidden,
                    "abstain": not required,
                    "reviewed": False,
                    "evidence": [i for i, (tag, _) in enumerate(items, 1) if tag == "gold"],
                    "stale": [i for i, (tag, _) in enumerate(items, 1) if tag == "old"],
                },
            }
            validate_labels(row)
            yield row


def main() -> None:
    """独占创建，防止后续生成覆盖已审标签。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    path = parser.parse_args().output
    h = hashlib.sha256()
    with path.open("xb") as stream:
        for case in generate():
            data = (json.dumps(case, ensure_ascii=False) + "\n").encode()
            h.update(data)
            stream.write(data)
    path.with_suffix(".sha256").write_text(
        h.hexdigest() + "  " + path.name + "\n", encoding="ascii"
    )


if __name__ == "__main__":
    main()
