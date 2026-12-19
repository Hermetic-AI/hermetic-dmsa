"""四域合成材料。每行一个来源，后四行只用于确认，全族同组。"""

from dataclasses import dataclass

# 主体 属性 旧值 新值 维度1 内 外 维度2 内 外
SOURCES = {
    "chat": """晨会 提醒方式 邮件 短信 城市 南京 杭州 班次 早班 夜班
小林 字体 黑体 宋体 场景 会议 课堂 终端 平板 手机
读书会 通知时间 八点 九点 星期 周六 周日 角色 讲师 学员
社区群 昵称 星星 月亮 频道 闲聊 公告 身份 访客 会员
相册 分享权限 私密 公开 设备 相机 手机 地点 家里 公司
外卖 配送方式 到店 自提 区域 北区 南区 时段 午间 晚间
阿文 回复语言 英语 中文 群组 设计组 开发组 渠道 邮件 短信
直播 弹幕 开启 关闭 星期 周三 周四 终端 电脑 平板
瑜伽课 签到方式 刷卡 扫码 分店 新街口 五道口 会员级别 银卡 金卡
小雨 主题 浅色 深色 模式 阅读 游戏 系统 安卓 苹果
校车 上车点 南门 正门 路线 东线 西线 年级 初二 初三
摄影社 水印 右下角 左上角 活动 春游 秋游 作品类别 人像 风景""",
    "code": """parser 缓存 off on 分支 dev main 平台 Linux Windows
网关 超时 10s 30s 环境 预发 生产 协议 grpc http
编译器 优化级别 O1 O2 架构 arm64 x86 分支 release stable
worker 并发数 4 8 队列 slow fast 环境 staging prod
render 后端 cpu cuda 平台 Ubuntu Debian 运行版本 3.12 3.11
支付服务 重试次数 2 5 机房 华南 华北 环境 测试 正式
loader 校验 宽松 严格 分支 beta main 格式 csv json
runner 镜像 alpine slim 架构 x64 arm64 阶段 build test
索引器 压缩算法 gzip zstd 存储类型 SSD HDD 租户 蓝组 绿组
codec 解码器 软件 硬件 视频格式 HEVC AVC 驱动版本 5.2 5.3
审计服务 日志级别 warn debug 部署区 西欧 东亚 集群 gray stable
scheduler 策略 FIFO LIFO 任务类型 batch stream 资源池 low high""",
    "table": """餐券表 面额 30元 45元 行号 R1 R2 列名 午餐 晚餐
价目表 折扣 九折 八折 区域 东区 西区 等级 普通 高级
展会图 展位 A3 B5 图层 家居 服饰 场馆 一号馆 二号馆
排班表 值班人 老刘 老孙 星期 周一 周二 班次 夜班 早班
仓储图 库位 K1 K9 楼层 三楼 一楼 货类 纸品 木材
票务表 票价 50元 70元 座区 看台 内场 场次 日场 夜场
课程表 教室 D2 D6 班级 甲班 乙班 科目 物理 数学
物流表 运费 6元 9元 目的地 成都 重庆 渠道 航空 陆运
色卡 色号 Y3 Y8 材质 陶瓷 玻璃 系列 春季 冬季
站点图 出口 东门 北门 线路 绿线 黄线 方向 上行 下行
账单 手续费 20元 25元 币种 人民币 美元 项目 汇款 取现
奖项表 奖品 书包 相机 组别 成人组 少儿组 名次 冠军 亚军""",
    "device": """水泵 巡检周期 七天 三天 批次 P7 P8 工况 高负载 空载
风机 转速 800rpm 900rpm 型号 F2 F3 模式 排风 送风
传感器 采样间隔 60秒 30秒 固件版本 2.4 2.5 车间 东厂 西厂
机械臂 润滑剂 甲油 乙油 产线 L2 L3 部位 轴承 导轨
冰柜 温控档位 低档 中档 季节 夏季 冬季 区域 沿海 内陆
打印机 清洁周期 每周 每月 机型 Z8 Z9 耗材 彩墨 黑墨
滤芯 更换周期 90天 60天 水质 硬水 软水 批号 H4 H5
起重机 点检方式 人工 自动 场地 室内 室外 班次 中班 晚班
烘箱 预热时间 10分钟 15分钟 材料 树脂 塑料 规格 大号 小号
包装机 封口方式 热封 冷封 包材 铝箔 牛皮纸 订单类型 加急 常规
扫码枪 蜂鸣音 长鸣 短鸣 工作站 西站 东站 接口 蓝牙 USB
清扫车 维护频率 每年 每季 路面 石板 沥青 使用区 园区 厂区""",
}

# 每种材料的排版和措辞按来源拆分，留出组不用开发组句式。
STYLES = (
    ("{s}的{a}改为{v}。仅限{x}、{y}。", "只在{y}且{x}时，{s}才把{a}换成{v}。"),
    ("仅对{x}生效，{s}把{a}调整为{v}。还得是{y}。", "{s}，{y}下{a}换成{v}，范围限于{x}。"),
    ("{s} / {x} / {y} / {a}改为{v}", "{s}的{a}更新到{v}，同时要求{y}和{x}。"),
    ("{s}有变更。{a}改用{v}，只涉及{x}中的{y}。", "{y}、{x}两个条件同时满足才给{s}改{a}为{v}。"),
    ("{x}且{y}，{s}的{a}统一调整成{v}。", "把{s}的{a}调成{v}吧。{x}才行，还要{y}。"),
    ("{s}：{a}改成{v}（{x}，{y}）。", "同时符合{y}和{x}的{s}，请将{a}改用{v}。"),
    ("变更单：{s}的{a}更新为{v}。适用条件：{x}；{y}。", "只给{x}的{y}改，{s}的{a}改为{v}。"),
    ("{y}的{s}，{a}换为{v}。只在{x}执行。", "{s}这边，满足{x}和{y}就把{a}调整成{v}。"),
    ("对于{s}，限定{x}。其中只有{y}的{a}变更为{v}。", "{s}这次修订只管{y}，{a}换作{v}，另限{x}。"),
    ("{s}修订单\n{a} → {v}\n适用 {y} | {x}", "将{a}切到{v}的是{s}。范围收窄到{x}和{y}的交集。"),
    (
        "{s}里{a}今后按{v}执行，前提是{x}，也满足{y}。",
        "先确认{y}，再确认{x}，都符合就给{s}换{a}为{v}。",
    ),
    ("{x}范围内，{s}的{a}从现在起用{v}，但仅针对{y}。", "关于{s}：{y}才调{a}至{v}，且须符合{x}。"),
)


@dataclass(frozen=True)
class Case:
    """评分侧持有的独立预期。"""

    key: str
    domain: str
    split: str
    variant: str
    text: str
    subject: str
    attr: str
    old: str
    new: str
    inside: dict[str, str]
    outside: dict[str, str]


def cases() -> list[Case]:
    """缺证据仍给出拟议值，撤回只撤销该范围的旧规定。"""
    rows = []
    for domain, material in SOURCES.items():
        for i, row in enumerate(material.splitlines()):
            s, a, old, v, k, x, other, j, y, alt = row.split()
            first, second = STYLES[i]
            missing = (
                "审批还没通过。",
                "缺少必要附件，先等确认。",
                "仅为草案，尚未生效。",
                "签字页缺失，无法核实。",
            )[i % 4]
            revoke = (
                "撤回{s}的{a}规定，仅限{x}和{y}。"
                if i < 8
                else "在{y}中符合{x}的部分，取消{s}原有的{a}规定。"
            )
            for variant, fmt in zip(
                ("base", "rewrite", "switch", "pending", "retract"),
                (first, second, first, first + missing, revoke),
                strict=True,
            ):
                u, z = (other, x) if variant == "switch" else (x, other)
                left = (u, k + "为" + u, k + "=" + u, k + u)[i % 4]
                right = (y, y, j + "=" + y, j + "为" + y)[i % 4]
                text = fmt.format(s=s, a=a, v=v, x=left, y=right)
                if domain == "table":
                    text = (
                        f"[图{100 + i} 第2页 表格转写]\n"
                        if i < 8
                        else f"〔附图 {100 + i} · 识别文本〕\n"
                    ) + text
                rows.append(
                    Case(
                        f"{domain}-{i:02}-{variant}",
                        domain,
                        "dev" if i < 8 else "hold",
                        variant,
                        text,
                        s,
                        a,
                        old,
                        v,
                        {k: u, j: y},
                        {k: z, j: alt},
                    )
                )
    return rows
