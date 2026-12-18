"""E 批以手写素材构成的十二个独立反事实题族。"""

FAMILIES = [
    ("corrected_copy", "history", "new_record"),
    ("blank_archive", "invariance", "known_at_revision"),
    ("draft_signature", "support_added", "signed_record"),
    ("transfer_chain", "invariance", "departed_reviewer"),
    ("namesake_branches", "support_added", "withdrawal_target"),
    ("personal_record", "change", "personal_selection"),
    ("parallel_books", "invariance", "external_book_value"),
    ("effective_date", "support_added", "valid_at"),
    ("expiry_date", "support_added", "valid_at"),
    ("notice_and_exception", "invariance", "top_k"),
    ("joint_evidence", "support_added", "second_record"),
    ("unauthorized_objection", "invariance", "extra_opinion"),
]

BANK = [
    "风琴装订课|先排在鹤鸣阁|教室调整到锡兰厅|现在确认用葡萄院|上课的屋子",
    "高坪夜市|散场时播松风|收摊曲改成剪影|散场音乐再改为铜锣巷|收摊放的曲子",
    "飞泉木偶戏|绳线先订浅灰|线色改选月白|定稿选了枣红色的提线|提线的颜色",
    "白露面坊|头锅定在清晨六点|第一锅推迟到七点|首锅出炉改到七点半|第一锅出炉时间",
    "竹岭写生|交通费先交给乔深|改由喻陶收路费|由杭茹接管收款|收车费的人",
    (
        "the reed basket order|we picked a round base|"
        "we switched to oval bases|we settled on square bottoms|the shape of the base"
    ),
    (
        "the Bluebell audio tour|we hired Neil to narrate|"
        "we replaced Neil with Joy|our new narrator is Aziz|the narrator"
    ),
    (
        "the Moraine field trip|we booked a minivan|"
        "we changed to a coach|we switched to a tram|our means of transport"
    ),
    (
        "the basement mural|we sketched a desert|we revised the scene to a meadow|"
        "the final subject is a glacier|what belongs on the wall"
    ),
    (
        "the Lantern Room clock|we requested brass hands|we revised the order to steel hands|"
        "we finalized black walnut hands|the material for the clock hands"
    ),
    "轨头小吃节|展架尺寸|桌布花色|细格子|我想确认摆摊用什么桌布。",
    "风筝坡放映队|片单顺序|投影师|尹北|谁来放片？",
    "稻乡图案征集|交稿格式|颁奖地址|柳音堂|奖在哪里领？",
    "白桦结业照|到场人数|摄影师|何策|毕业照找谁拍？",
    "星湾演讲会|赞助名单|主持人|索茵|现场由谁主持？",
    "Sugarloaf Jam|the stage plot|the sound engineer|Tilly Wood|Who is at the mixing desk?",
    "Harrier Lodge|the hiking map|the locksmith|Bruno Kemp|Who can cut us another key?",
    "Claret Sports Day|the course length|the relay captain|Pat Holt|Who captains the relay?",
    "Cedarcone Wedding|the seating plan|the florist|Rana Ward|Who is doing the flowers?",
    "Waterline Games|the start list|the referee|Toni Dale|Who officiates the match?",
    "云尾合唱团|试演曲目暂拟《河涧》|首演改唱《落棋》|合唱团这次到底唱哪首？",
    "旗石书店|建议提供蜂蜜水|饮品选定橙汁|读书会要准备什么喝的？",
    "杉籽印刷社|计划用深绿墨|主色指定为靛青|给排版师确认下印刷用墨。",
    "瓦檐艺术节|建议设置许愿墙|互动展项定为拼图台|现场的互动环节定了什么？",
    "红雀面包房|初稿想送姜饼|赠品核定为蛋卷|开业那天发什么赠品？",
    "Northmere Reading Room|hang a portrait|install a relief map|What goes above the mantel?",
    ("Rosewater Records|use a photograph|use a charcoal drawing|Which artwork goes on the sleeve?"),
    "Turnip Field Club|rent benches|reserve folding chairs|What seating should we order?",
    "Blue Horn Dairy|pack in waxed paper|use returnable jars|What packaging did we approve?",
    "Cloudline Players|open with a soliloquy|open with a dance|How will the play begin?",
    "芦花艇队旗号|李韵|卢修|双燕|梅枝|荷叶|四叶草",
    "响杏舞社制服|朱亭|舒洛|背带裤|宽袖衫|长马甲|燕尾裙",
    "桔灯会场指引|彭朔|尹歌|墙贴|落地牌|灯箱|吊旗",
    "壁谷琴行琴凳|楚川|阿淳|矮方凳|软皮凳|鼓形凳|木条凳",
    "菜园志愿队工牌|史慧|曲延|挂牌|袖标|刺绣贴|胸针",
    "the Salty Fox logo|Aileen|Maynard|fox print|ship wheel|sand dune|spray of kelp",
    "the Mothlight invitation|Jake|Henry|linen card|vellum|hemp paper|thin cork",
    "the Candleberry shop bell|Margo|Jess|silver bell|copper chime|glass beads|wooden clapper",
    "the Ashbridge trail sign|Marlo|Niles|blue triangle|gold circle|grey star|pink arrow",
    "the Rhinestone stage floor|Willow|Paolo|oak boards|mirror tiles|brown felt|slate panels",
    "露青|北廊|南廊|领物日|周二|周六",
    "石花站|新馆|旧馆|饮水区|云池边|皮影厅",
    "石羊美术馆|城内馆|城外馆|讲解员|池蓉|乐野",
    "琴海小馆|楼上店|楼下店|招牌菜|荷叶鸡|笋尖鱼",
    "松石茶会|日场|夜场|领票台|青石台|燕尾台",
    "Ropewalk Cinema|main screen|side screen|feature|Inkwell|Twin Herons",
    "Coal Wharf|downstream dock|upstream dock|boat rental desk|Silver Hut|West Shed",
    "Clockwork Circus|school show|public show|opening act|juggling|unicycling",
    "Flour Garden|market stall|farm stall|sample|cherry bar|grain loaf",
    "Briar Chapel|garden wing|chapel wing|curtain color|peach|navy",
    "霞叶沙龙|我订的课是|扎染|丝印|微雕|帮我找一下自己的选课记录。",
    "艾草旅行团|我的铺位靠|过道|窗户|端门|我订的铺位在哪边？",
    "龟背竹画室|我挑了一套|珐琅笔|炭条|粉彩棒|翻一下我自己选的画材。",
    "晨钟培训|我报的方向是|和声|配器|视唱|我到底报了哪一门？",
    "旅鸥餐车|我点的是|咖喱饭|海鲜粥|米粉汤|我的午餐订了什么？",
    (
        "Wintergrape Exchange|I ordered|sunflower seeds|"
        "rye seeds|turnip seeds|Which seeds are on my own order?"
    ),
    "Moss Cabins|I booked|Pippin|Juneberry|Lupine|Which cabin is mine?",
    "Springwood Pottery|I chose|a teapot|a handled cup|a butter dish|What am I making?",
    "Bent Pine Camp|My bunk is in|Hut K|Hut G|Hut V|Which hut am I sleeping in?",
    (
        "Chestnut Fair|I signed up for|dance lessons|"
        "reed weaving|sheep painting|What activity did I pick?"
    ),
    "雁门产品册|印章|瓦当章|绣球章|鸳鸯章|这本册子上的印章是什么样？",
    "苇梢筹备表|主宾|邵涓|殷彦|傅威|主宾一栏填的是谁？",
    "雨田工坊|除尘工具|鸡毛掸|长刷|短扫把|工作台用什么清灰？",
    "晨铃轮船|送餐点|秋枫舱|夏荷舱|冬雪舱|我该去哪里送饭？",
    "冰镇剧团|首席舞者|周妙|罗军|鲁珣|这次谁领舞？",
    (
        "Waffle League|plaque metal|bronze|"
        "silver|pewter|Which metal did we settle on for the plaque?"
    ),
    "Blossom Band|drummer|Mo West|Kate Reed|Fritz Way|Who plays drums?",
    "Red Sand Lodge|winter menu|roasted roots|smoked trout|cheese pie|What is the winter dish?",
    "Monarch Barn|dining table style|round|oblong|square|What shape are the dining tables?",
    "Herring Sale|billing desk|Tin Hall|Pear Court|Mint Lane|Where do I pay?",
    "晨云阅报室|开门时间改成午后两点|2028-01-01|新开放时间",
    "蓝溪招待所|新的早餐地点是三楼露台|2027-06-01|改后的早餐地点",
    "陶铃车行|租车赠送护腕|2028-03-01|新的租车赠品",
    "扇贝市集|清扫由林风负责|2029-02-04|接管清扫的人",
    "海岸小剧社|演出票改由东窗发放|2027-09-17|改后的领票点",
    (
        "the Clover Trail|the visitor check-in moves to Rowan Bluff|"
        "2027-02-01|our new check-in point"
    ),
    "the Loon Library|Lottie is taking over the help desk|2028-02-29|the new desk attendant",
    "Thorn Cottage|we will provide a waffle maker|2028-10-12|the new appliance",
    "Golden Eagle Hockey|our home rink moves to Dove Court|2029-03-01|the replacement rink",
    "Turtle Bay|kayak rental includes a rain cape|2027-11-22|the new rental extra",
    "糖罐餐馆|炒面送酸奶|2027-12-31|这天点面还有什么送的？",
    "落梅研究营|夜读可用紫杉阁|2028-02-29|这天晚上能去哪儿看书？",
    "客鹿俱乐部|午间有指弹表演|2028-06-30|中午能听什么演出？",
    "石角小站|小件行李免费寄放|2029-01-31|小包有寄存优惠吗？",
    "山湖校车|绕行鹿角山|2027-05-16|这天校车走哪条绕行线路？",
    "Cinnamon Barn|cakes come with plum sauce|2028-03-31|What comes with the cake that day?",
    (
        "Oar Row|visitors can borrow ear defenders|"
        "2027-07-31|What equipment can visitors borrow then?"
    ),
    (
        "Little Ovens|the morning stall accepts meal vouchers|"
        "2029-08-12|Which vouchers are accepted that morning?"
    ),
    (
        "the Gray Seal shuttle|the temporary stop is Oak Lane|"
        "2028-12-31|Where is the stop on that date?"
    ),
    (
        "the Mulberry concert|children get a song sheet|"
        "2027-09-30|What can I pick up for my child that evening?"
    ),
    "绣峰缆车|随车能带折叠车|只限早班|车轮要套袋|雨天暂停载车|带车要注意什么？",
    "泠泉画廊|讲解器在侧门借|每证限借一台|凭号牌归还|当天闭馆前交回|想借讲解器需要怎么做？",
    "青篱市民菜园|菜籽到温室领取|每户一袋|空袋可以退换|只在周末受理|领种子和换袋有什么规定？",
    "拱廊夜校|可以补上录播课|不含实操课|回放申请交班长|每人仅能申请一次|错过上课了还能补吗？",
    "花岗车棚|储物箱可过夜|仅供月卡使用|钥匙交给值守人员|须在次日中午前取走物品|我想把东西放一夜，怎么办手续？",
    (
        "Icefern Theatre|Borrow a booster at the cloakroom|one per family|"
        "Return it to the usher|before the last train|How do I borrow a booster and hand it back?"
    ),
    (
        "Rupert Creek|Collect a picnic blanket at reception|members only|"
        "Wash it at the taps|use plain water only|How do we pick up and clean a blanket?"
    ),
    (
        "Seedbank Club|Order cuttings at the desk|spring orders only|Collect the box by the gate|"
        "no collection on holidays|What are the rules for ordering and collecting cuttings?"
    ),
    (
        "Hummingbird Hall|Book the keyboard through the office|residents only|Take the "
        "key to the porter|return it by dusk|What do I need to know about using the keyboard?"
    ),
    (
        "Bredon College|Get meal tokens from a tutor|two per student|"
        "Redeem them in the kitchen|not valid for guests|How do we get and spend our meal tokens?"
    ),
    "北蒲剧场试镜|剧本|霜夜|试镜场地|柳梢间|今天试哪出戏，去哪儿试？",
    "桥林画报|内页纸张|云皮纸|印制厂|星烁厂|内页用哪种纸，由谁印刷？",
    "柴丘航模|机翼材料|软木片|展示日|周四|翅膀用什么做，哪天展出？",
    "春庭园艺|栽种花种|月见草|负责浇水的师傅|花叔|我们种了什么，谁来浇水？",
    "苏堤寄宿社|房型|阁楼间|早餐|奶油卷|我住哪种房间，早饭吃什么？",
    (
        "Inkcap Studio|backdrop|foam cliffs|flooring|"
        "gold canvas|What do I need behind the actors and underfoot?"
    ),
    (
        "Bumblebee Express|assembly point|"
        "Green Nook|driver|Nova Kitt|Where do we meet and who is driving?"
    ),
    "Thistle Mill|fabric|denim|seam finish|binding|Which cloth and seam finish did we choose?",
    (
        "the Egret lunch|main dish|truffle risotto|"
        "dessert|parsnip cake|What follows the starter and what is for dessert?"
    ),
    (
        "Canopy Farm|tour topic|composting|guide|"
        "John Dale|What are we learning about and who shows us around?"
    ),
    "南石马术会|训练时间|范澄|钟瑶|下午四点|上午十点",
    "石松乐团|独奏曲|乔虞|柯翰|青玉引|白河调",
    "细雨巷口|招牌字体|秦歌|林真|楷书|隶书",
    "雾杉步道|集合地|楼茜|杨玲|槐安桥|米仓桥",
    "红围巾俱乐部|统一帽型|郑子岚|胡茗|贝雷帽|鸭舌帽",
    "Harper Lake|picnic site|Sita|Carl|Opal Hill|Emerald Glen",
    "Silkworm House|hallway tiles|Isa|Dara|terracotta|porcelain",
    "Mint Point|featured poet|Lara|Ivan|Ewan Lee|Tim Drew",
    "Lotus Bend|harvest shift|Amos|Mira|dawn|midday",
    "the Swallow dinner|salad dressing|Abel|Yona|balsamic|sesame",
]
