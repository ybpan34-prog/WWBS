"""Game-knowledge, weather-rule engine, calibrated policy profiles, and loadout planner
for Wuthering Waves 「方块对决·命运博弈」.

Clean-room WWBS module encoding factual 4.0 event rules, opponent metadata, OCR aliases,
weather modifiers, and self-play-calibrated Bellman continuation policy profiles.
Design inspired by the pathfinding and strategy concepts explored in WuwaSquareUp-Assistant.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
import re
import unicodedata


@dataclass(frozen=True)
class WeatherModifiers:
    code: int = 0
    note: str = "有稳定斩杀就收手"
    min_select_count: int = 1
    max_select_count: int = 8
    prefer_single_die: bool = False
    no_hot_dice_penalty_pct: float = 0.0
    require_hot_dice_to_kill: bool = False
    damage_cap_active: bool = False
    damage_limit: int = 999999
    disable_badges: bool = False
    high_bust_penalty: bool = False
    last_round_all_in: bool = False
    reroll_halve_risk: bool = False
    min_settle_score: int = 0
    select_self_damage: bool = False
    avoid_select_one: bool = False
    avoid_even_select: bool = False
    single_die_extra_pips: tuple[int, ...] = ()
    penalized_pips: tuple[int, ...] = ()
    penalized_mult: float = 1.0
    avoid_pair_triple_damage: bool = False
    odd_turn_penalty_pct: float = 0.0
    early_turns_penalty_pct: float = 0.0
    anti_revive_round3: bool = False
    prefer_hot_dice: bool = False
    hot_dice_heal: int = 0
    extra_die_count: int = 0


WEATHER_NOTES: dict[int, str] = {
    0: "有稳定斩杀就收手",
    40101: "单颗1和5翻倍，组合减半，优先保留单颗得分",
    40102: "双方行动结束各损一成血，残血争取当回合结束",
    40103: "第5回合起总分增加三成",
    40104: "开局重分非传说方块，以实掷结果为准",
    40105: "治疗改为伤害，优先可触发治疗的组合",
    40106: "至少选两颗，避免只剩一颗重投",
    40107: "5变6，优先1或多颗同点",
    40108: "每次至多选四颗，留可计分的1或5",
    40109: "第三轮优先压低血量避开半血复活，第四轮起争取斩杀",
    40110: "无连击时结算打六折，优先连击",
    40111: "奇数回合防空掷，偶数回合有一次补投",
    40112: "本回合连击后才能击败，收尾前清盘重投",
    40113: "按选中点数回血，残血优先高点数组合",
    40114: "单次伤害上限为阶段生命四分之一，到上限就收手",
    40115: "保留两成以上生命，落后时争取提前斩杀",
    40116: "我方回血也会治疗对手，优先直接伤害",
    40117: "禁用收藏品，仅看方块效果与当前血量决策",
    40118: "开场交换一颗非传说方块，依据实际点数决策",
    40201: "空掷另扣500血，剩一两颗尽量止盈",
    40203: "限四回合，最后一回合不够斩杀就追分",
    40204: "重投有三成概率折半，已有高分就收手",
    40205: "尽量避开本回合被削弱的方块",
    40206: "低于500分不能有效结算",
    40207: "每选一次扣200血，用大组合减少选取次数",
    40208: "每投出一个1扣150血，避免低收益重投",
    40209: "单选扣300血，优先多颗得分",
    40210: "选偶数颗扣444血，优先奇数颗",
    40301: "首次对子、三对或同点额外加200分",
    40302: "首次顺子额外加200分",
    40303: "不足300分时结算额外加300分",
    40304: "最后一颗2或6可零分保住连击",
    40305: "双方多一颗苍白方块，按实际可选数量计算",
    40306: "三次选取后结算可回血，低血优先凑三次",
    40307: "用最后一颗触发连击可增骰，本回合最多八颗",
    40308: "伤害反弹200，低血时合并伤害",
    40401: "首掷有额外5，优先清盘连击",
    40402: "首组对子或同点额外得分，第二阶段争取连击",
    40404: "1、5基础分下调，尽量覆盖更多不同点数",
    40406: "对子/三同点反伤，达到阶段斩杀线就结算",
    40408: "奇数回合减分，聚响留暗金凑对子",
    40410: "连击可回血，第二阶段避免拖长战局",
    40412: "前两回合减分，连击回血，第三阶段能收就收",
}


def weather_modifiers_for(code: int, *, phase_hp_cap: int | None = None) -> WeatherModifiers:
    """Build exact rule modifiers for a Wuthering Waves 4.0 dice duel weather code."""
    note = WEATHER_NOTES.get(code, WEATHER_NOTES[0])
    base = WeatherModifiers(code=code, note=note)
    overrides: dict[int, dict] = {
        40101: dict(prefer_single_die=True),
        40106: dict(min_select_count=2),
        40108: dict(max_select_count=4),
        40109: dict(anti_revive_round3=True),
        40110: dict(prefer_hot_dice=True, no_hot_dice_penalty_pct=0.40),
        40112: dict(require_hot_dice_to_kill=True, prefer_hot_dice=True),
        40114: dict(
            damage_cap_active=True,
            damage_limit=max(1, (phase_hp_cap // 4) if phase_hp_cap else 850),
        ),
        40117: dict(disable_badges=True),
        40201: dict(high_bust_penalty=True),
        40203: dict(last_round_all_in=True),
        40204: dict(reroll_halve_risk=True),
        40206: dict(min_settle_score=500),
        40207: dict(select_self_damage=True),
        40209: dict(avoid_select_one=True),
        40210: dict(avoid_even_select=True),
        40304: dict(single_die_extra_pips=(2, 6)),
        40305: dict(extra_die_count=1),
        40307: dict(prefer_hot_dice=True),
        40401: dict(prefer_hot_dice=True),
        40402: dict(prefer_hot_dice=True),
        40404: dict(penalized_pips=(1, 5), penalized_mult=0.80),
        40406: dict(avoid_pair_triple_damage=True),
        40408: dict(odd_turn_penalty_pct=0.15),
        40410: dict(prefer_hot_dice=True, hot_dice_heal=300),
        40412: dict(early_turns_penalty_pct=0.30, prefer_hot_dice=True, hot_dice_heal=500),
    }
    opts = overrides.get(code)
    return replace(base, **opts) if opts else base


@dataclass(frozen=True)
class PolicyProfile:
    name: str
    label: str
    risk_mult: float
    stop_cost: float
    hot_bonus: float
    low_pool_penalty: float = 0.0
    high_pool_bonus: float = 0.0
    heal_weight: float = 0.7


# Calibrated against WWBS's true continuation R(k, s) Bellman DP table (not V(k, s)).
POLICIES: dict[str, PolicyProfile] = {
    "conservative": PolicyProfile("conservative", "保守", 0.94, 25.0, 20.0, low_pool_penalty=65.0),
    "balanced": PolicyProfile("balanced", "均衡", 1.00, 0.0, 40.0),
    "aggressive": PolicyProfile("aggressive", "激进", 1.05, 0.0, 120.0, high_pool_bonus=55.0),
    "fast": PolicyProfile("fast", "速结", 0.98, 45.0, 10.0, low_pool_penalty=55.0),
    "chase": PolicyProfile("chase", "追分", 1.09, 0.0, 180.0, high_pool_bonus=85.0),
    "combo_hold": PolicyProfile("combo_hold", "保留连击", 1.025, 0.0, 150.0, high_pool_bonus=60.0),
    "steady_combo": PolicyProfile("steady_combo", "稳健连击", 0.99, 10.0, 90.0, low_pool_penalty=55.0),
    "breaker": PolicyProfile("breaker", "抢先破段", 1.06, 0.0, 130.0, low_pool_penalty=45.0, high_pool_bonus=65.0),
    "comeback": PolicyProfile("comeback", "保命反打", 1.02, 0.0, 140.0, high_pool_bonus=75.0, heal_weight=1.1),
    "sprint_combo": PolicyProfile("sprint_combo", "冲刺连击", 1.08, 0.0, 210.0, high_pool_bonus=95.0),
}


def resolve_policy(policy: str | PolicyProfile | None) -> PolicyProfile:
    if isinstance(policy, PolicyProfile):
        return policy
    if isinstance(policy, str) and policy in POLICIES:
        return POLICIES[policy]
    return POLICIES["combo_hold"]


CORE_ARCHETYPES: dict[str, str] = {
    "命运徽记": "fate",
    "深岩徽记": "deep_rock",
    "灵药徽记": "elixir",
    "聚响徽记": "resonance",
    "共舞徽记": "dance",
    "烈焰徽记": "flame",
    "不夜徽记": "sleepless",
    "始源徽记": "origin",
}


def detect_core_archetype(text: str) -> str:
    """Detect equipped core emblem archetype from OCR text."""
    for name, arch in CORE_ARCHETYPES.items():
        if name in text or name[:2] + "徽记" in text:
            return arch
    return ""


@dataclass(frozen=True)
class RivalInfo:
    name: str
    page: int
    order: int
    normal_level: int
    hard_level: int
    is_boss: bool


# Factual 4.0 roster grouped by chapter page (last entry per page is Rank-Up Boss).
_ROSTER_PAGES: tuple[tuple[tuple[str, int, int], ...], ...] = (
    (("米米", 1, 4), ("塞维尼", 1, 4), ("怀亚特", 2, 5), ("艾莉盖特", 2, 0)),
    (("马仪", 2, 5), ("迪伦", 2, 5), ("威吉老妈", 3, 6), ("布里吉特", 3, 0)),
    (("文森特琼斯", 3, 6), ("杰西卡", 3, 6), ("德雷斯", 4, 7), ("文崔斯", 3, 6), ("安布罗司", 4, 0)),
    (("布朗特", 4, 7), ("荒野行者", 4, 7), ("弗朗索瓦兹", 4, 7), ("乌鸫", 5, 8), ("热心的机械师", 4, 7), ("逆刃", 4, 7), ("布兰登", 5, 0)),
    (("淘金客猎手", 5, 8), ("雷迪欧", 5, 8), ("灰脚", 5, 8), ("认真的淘金客", 5, 8), ("芙蕾雅", 6, 0), ("锯齿", 5, 8), ("乔伊斯", 6, 0)),
    (("活泼的淘金客", 6, 0), ("群山", 6, 0), ("沉默的男人", 6, 0), ("格里宾", 6, 0), ("短刀", 7, 0), ("耶格尔", 6, 0), ("梅尔", 6, 0), ("华宴侍者", 7, 0)),
    (("精明的女士", 7, 0), ("乔瓦娜", 7, 0), ("贝拉克", 7, 0), ("米耶尔", 7, 0), ("塔希娅", 7, 0), ("威吉老爹", 7, 0), ("憨厚的淘金客", 7, 0), ("曼弗雷德", 8, 0)),
)

ROSTER: dict[str, RivalInfo] = {
    name: RivalInfo(name, page_idx, row_idx, norm_lv, hard_lv, row_idx == len(rows) - 1)
    for page_idx, rows in enumerate(_ROSTER_PAGES, start=1)
    for row_idx, (name, norm_lv, hard_lv) in enumerate(rows)
}

BOSS_NAMES: frozenset[str] = frozenset(r.name for r in ROSTER.values() if r.is_boss)

_OCR_ALIASES: dict[str, str] = {
    "巧手": "塞维尼",
    "瘦子": "怀亚特",
    "艾利盖特": "艾莉盖特",
    "绝境反击": "布里吉特",
    "安布罗斯": "安布罗司",
    "文森特": "文森特琼斯",
    "十分钟快修": "德雷斯",
    "磐石": "布朗特",
    "弗朗索瓦": "弗朗索瓦兹",
    "热心机械师": "热心的机械师",
    "追猎命运": "布兰登",
    "乱投一气": "乔伊斯",
    "致命精准": "芙蕾雅",
    "开心的雷迪": "雷迪欧",
    "乌鸠": "乌鸫",
    "鸟鸫": "乌鸫",
    "乌鸦": "乌鸫",
    "齿轮": "耶格尔",
    "华宴待者": "华宴侍者",
}

_NAME_TOKENS: dict[str, str] = {**{name: name for name in ROSTER}, **_OCR_ALIASES}


def _normalize_text(text: str) -> str:
    return re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", unicodedata.normalize("NFKC", text or ""))


def match_opponent_name(text: str) -> str:
    """Return canonical rival name if text uniquely matches one opponent or OCR alias."""
    cleaned = _normalize_text(text)
    if len(cleaned) < 2 or len(cleaned) > 28:
        return ""
    hits = {canon for token, canon in _NAME_TOKENS.items() if token in cleaned}
    return next(iter(hits)) if len(hits) == 1 else ""


def detect_match_mode(text: str, rival_name: str = "") -> str:
    """Infer duel mode ('简单' | '困难' | '挑战赛') from detail/map OCR text."""
    if "困难" in text:
        return "困难"
    if "挑战赛" in text or (rival_name and rival_name in BOSS_NAMES):
        return "挑战赛"
    return "简单"


@dataclass(frozen=True)
class MatchStrategy:
    name: str
    mode: str
    page: int
    weather_code: int
    phase_hps: tuple[int, ...]
    recommended_core: str
    policy: str
    retry_policy: str

    @property
    def core_archetype(self) -> str:
        return CORE_ARCHETYPES.get(self.recommended_core, "")

    @property
    def pair_mode(self) -> bool:
        return self.core_archetype == "resonance"


# Factual weather codes, phase HPs, and WWBS-calibrated policy assignments for all 64 encounters.
# tuple: (name, mode, weather_code, phase_hps, core_name, policy, retry_policy)
_MATCH_ROWS: tuple[tuple[str, str, int, tuple[int, ...], str, str, str], ...] = (
    ("米米", "简单", 0, (1600,), "深岩徽记", "combo_hold", "conservative"),
    ("米米", "困难", 0, (3400,), "聚响徽记", "steady_combo", "steady_combo"),
    ("塞维尼", "简单", 40305, (1600,), "深岩徽记", "conservative", "fast"),
    ("塞维尼", "困难", 40305, (3400,), "聚响徽记", "steady_combo", "steady_combo"),
    ("怀亚特", "简单", 40201, (2200,), "聚响徽记", "conservative", "fast"),
    ("怀亚特", "困难", 40201, (4000,), "聚响徽记", "steady_combo", "conservative"),
    ("艾莉盖特", "挑战赛", 40401, (2000,), "命运徽记", "breaker", "sprint_combo"),
    ("马仪", "简单", 40210, (2200,), "聚响徽记", "steady_combo", "conservative"),
    ("马仪", "困难", 40210, (4000,), "聚响徽记", "steady_combo", "conservative"),
    ("迪伦", "简单", 40206, (2200,), "灵药徽记", "steady_combo", "combo_hold"),
    ("迪伦", "困难", 40206, (4000,), "聚响徽记", "steady_combo", "steady_combo"),
    ("威吉老妈", "简单", 40107, (2800,), "聚响徽记", "conservative", "fast"),
    ("威吉老妈", "困难", 40107, (4600,), "聚响徽记", "steady_combo", "comeback"),
    ("布里吉特", "挑战赛", 40402, (1100, 1100), "命运徽记", "sprint_combo", "sprint_combo"),
    ("文森特琼斯", "简单", 40106, (2800,), "聚响徽记", "steady_combo", "combo_hold"),
    ("文森特琼斯", "困难", 40106, (4600,), "聚响徽记", "steady_combo", "steady_combo"),
    ("杰西卡", "简单", 40209, (2800,), "聚响徽记", "steady_combo", "combo_hold"),
    ("杰西卡", "困难", 40209, (4600,), "聚响徽记", "steady_combo", "comeback"),
    ("德雷斯", "简单", 40109, (3400,), "聚响徽记", "steady_combo", "comeback"),
    ("德雷斯", "困难", 40109, (5200,), "聚响徽记", "steady_combo", "steady_combo"),
    ("文崔斯", "简单", 40203, (2800,), "聚响徽记", "chase", "sprint_combo"),
    ("文崔斯", "困难", 40203, (4600,), "聚响徽记", "chase", "sprint_combo"),
    ("安布罗司", "挑战赛", 40404, (1700, 1700), "深岩徽记", "steady_combo", "comeback"),
    ("布朗特", "简单", 40114, (3400,), "聚响徽记", "combo_hold", "steady_combo"),
    ("布朗特", "困难", 40114, (5200,), "聚响徽记", "steady_combo", "comeback"),
    ("荒野行者", "简单", 40108, (3400,), "聚响徽记", "combo_hold", "steady_combo"),
    ("荒野行者", "困难", 40108, (5200,), "聚响徽记", "steady_combo", "steady_combo"),
    ("弗朗索瓦兹", "简单", 40102, (3400,), "聚响徽记", "steady_combo", "combo_hold"),
    ("弗朗索瓦兹", "困难", 40102, (5200,), "聚响徽记", "comeback", "sprint_combo"),
    ("乌鸫", "简单", 40104, (4000,), "聚响徽记", "steady_combo", "combo_hold"),
    ("乌鸫", "困难", 40104, (5800,), "聚响徽记", "steady_combo", "combo_hold"),
    ("热心的机械师", "简单", 40301, (3400,), "聚响徽记", "steady_combo", "combo_hold"),
    ("热心的机械师", "困难", 40301, (5200,), "聚响徽记", "steady_combo", "combo_hold"),
    ("逆刃", "简单", 40205, (3400,), "聚响徽记", "steady_combo", "combo_hold"),
    ("逆刃", "困难", 40205, (5200,), "聚响徽记", "combo_hold", "combo_hold"),
    ("布兰登", "挑战赛", 40406, (1900, 1900), "灵药徽记", "breaker", "breaker"),
    ("淘金客猎手", "简单", 40302, (4000,), "聚响徽记", "combo_hold", "steady_combo"),
    ("淘金客猎手", "困难", 40302, (5800,), "聚响徽记", "steady_combo", "comeback"),
    ("雷迪欧", "简单", 40204, (4000,), "聚响徽记", "conservative", "steady_combo"),
    ("雷迪欧", "困难", 40204, (5800,), "聚响徽记", "conservative", "steady_combo"),
    ("灰脚", "简单", 40207, (4000,), "聚响徽记", "steady_combo", "comeback"),
    ("灰脚", "困难", 40207, (5800,), "聚响徽记", "comeback", "steady_combo"),
    ("认真的淘金客", "简单", 40208, (4000,), "聚响徽记", "combo_hold", "steady_combo"),
    ("认真的淘金客", "困难", 40208, (5800,), "聚响徽记", "steady_combo", "steady_combo"),
    ("芙蕾雅", "简单", 40113, (4600,), "聚响徽记", "comeback", "comeback"),
    ("锯齿", "简单", 40308, (4000,), "聚响徽记", "steady_combo", "combo_hold"),
    ("锯齿", "困难", 40308, (5800,), "聚响徽记", "comeback", "comeback"),
    ("乔伊斯", "挑战赛", 40408, (2100, 2100), "聚响徽记", "combo_hold", "breaker"),
    ("活泼的淘金客", "简单", 40306, (4600,), "聚响徽记", "steady_combo", "steady_combo"),
    ("群山", "简单", 40118, (4600,), "聚响徽记", "steady_combo", "combo_hold"),
    ("沉默的男人", "简单", 40111, (4600,), "聚响徽记", "combo_hold", "steady_combo"),
    ("格里宾", "简单", 40105, (4600,), "聚响徽记", "combo_hold", "combo_hold"),
    ("短刀", "简单", 40303, (5200,), "聚响徽记", "comeback", "steady_combo"),
    ("耶格尔", "简单", 40115, (4600,), "聚响徽记", "steady_combo", "combo_hold"),
    ("梅尔", "简单", 40101, (4600,), "聚响徽记", "combo_hold", "comeback"),
    ("华宴侍者", "挑战赛", 40410, (2400, 2400), "聚响徽记", "comeback", "comeback"),
    ("精明的女士", "简单", 40304, (5200,), "聚响徽记", "combo_hold", "steady_combo"),
    ("乔瓦娜", "简单", 40112, (5200,), "聚响徽记", "sprint_combo", "combo_hold"),
    ("贝拉克", "简单", 40307, (5200,), "聚响徽记", "combo_hold", "comeback"),
    ("米耶尔", "简单", 40110, (5200,), "聚响徽记", "sprint_combo", "combo_hold"),
    ("塔希娅", "简单", 40117, (5200,), "聚响徽记", "steady_combo", "steady_combo"),
    ("威吉老爹", "简单", 40116, (5200,), "聚响徽记", "comeback", "steady_combo"),
    ("憨厚的淘金客", "简单", 40103, (5200,), "聚响徽记", "steady_combo", "steady_combo"),
    ("曼弗雷德", "挑战赛", 40412, (1800, 1800, 1800), "聚响徽记", "combo_hold", "steady_combo"),
)

MATCH_STRATEGIES: dict[tuple[str, str], MatchStrategy] = {
    (name, mode): MatchStrategy(
        name=name,
        mode=mode,
        page=ROSTER[name].page,
        weather_code=w_code,
        phase_hps=hps,
        recommended_core=core,
        policy=pol,
        retry_policy=rpol,
    )
    for name, mode, w_code, hps, core, pol, rpol in _MATCH_ROWS
}


def lookup_match_strategy(name: str, mode: str = "简单") -> MatchStrategy | None:
    """Look up encounter strategy by opponent name (or OCR alias) and mode."""
    canon = ROSTER[name].name if name in ROSTER else match_opponent_name(name)
    if not canon:
        return None
    if (canon, mode) in MATCH_STRATEGIES:
        return MATCH_STRATEGIES[(canon, mode)]
    rival = ROSTER[canon]
    fallback_mode = "挑战赛" if rival.is_boss else "简单"
    return MATCH_STRATEGIES.get((canon, fallback_mode))


# Synergy-aware dice & curio priority order (replaces pure rarity-only sorting when names are known).
DICE_PRIORITY: tuple[str, ...] = (
    "暗金方块", "黑曜方块", "暗绿方块", "翠蓝方块", "翡翠方块·一", "瑰盐方块·一", "青金方块·一",
    "铸铁方块·一", "铸铁方块·二", "瑰盐方块·二", "乌木方块", "深空方块", "靛青方块", "青金方块·二",
    "橙红方块", "桂冠方块", "翡翠方块·二", "紫晶方块·二", "紫晶方块·一", "铅灰方块", "深紫方块",
    "浅绿方块", "深黄方块", "星痕方块", "钻石方块·一", "钻石方块·二", "黄玉方块·一", "黄玉方块·二",
    "卵石方块·一", "卵石方块·二", "变彩方块·一", "变彩方块·二", "灰岩方块·一", "灰岩方块·二",
    "玛瑙方块·一", "玛瑙方块·二", "熔浆方块", "纯金方块", "烟色方块", "苍白方块",
)

LEGENDARY_DICE: frozenset[str] = frozenset({"桂冠方块", "暗金方块", "星痕方块", "熔浆方块", "纯金方块"})
PAIR_SYNERGY_DICE: frozenset[str] = frozenset({"黑曜方块", "紫晶方块·一", "紫晶方块·二", "烟色方块"})
_SINGLE_COPY_DICE: frozenset[str] = LEGENDARY_DICE | frozenset({
    "翡翠方块·一", "青金方块·一", "变彩方块·一", "玛瑙方块·一", "灰岩方块·一",
    "钻石方块·一", "黄玉方块·一", "卵石方块·一", "铸铁方块·一", "瑰盐方块·一", "深空方块",
})
DICE_MAX_COUNT: dict[str, int] = {
    name: (6 if name == "苍白方块" else (1 if name in _SINGLE_COPY_DICE else 2))
    for name in DICE_PRIORITY
}

CURIO_PRIORITY: tuple[str, ...] = (
    "机兵模型", "旧闹钟", "气泡陷阱", "仿制长剑", "微缩世界", "口袋相机", "棱镜碎片", "虹色糖果",
    "赤红钥匙", "含虫琥珀", "晶体阵列", "单车模型", "愚人之船", "萃能晶体", "便携燃料", "不稳节律",
    "激励之手", "未成熟的炸药苞", "便携炊具", "多功能刀具", "噩梦泳圈", "收录仪", "移动电话", "随身听",
)


def choose_synergy_dice(owned_names: list[str] | tuple[str, ...]) -> list[str]:
    """Select 6 optimal dice respecting legendary 1-copy cap, per-die limits, and pair synergies."""
    owned = Counter(owned_names)
    selected: list[str] = []
    deferred: list[str] = []
    for name in DICE_PRIORITY:
        if owned[name] <= 0:
            continue
        if name in LEGENDARY_DICE and any(d in LEGENDARY_DICE for d in selected):
            continue
        cap = min(owned[name], DICE_MAX_COUNT.get(name, 2))
        if name in PAIR_SYNERGY_DICE and (cap < 2 or len(selected) > 4):
            deferred.extend([name] * cap)
        else:
            selected.extend([name] * cap)
        if len(selected) >= 6:
            break
    return (selected + deferred)[:6]


def choose_synergy_curios(owned_names: list[str] | tuple[str, ...], max_slots: int = 3) -> list[str]:
    """Select highest-synergy unique curios up to `max_slots`."""
    owned = set(owned_names)
    slots = max(0, min(3, int(max_slots)))
    return [name for name in CURIO_PRIORITY if name in owned][:slots]


__all__ = [
    "BOSS_NAMES",
    "CORE_ARCHETYPES",
    "CURIO_PRIORITY",
    "DICE_MAX_COUNT",
    "DICE_PRIORITY",
    "LEGENDARY_DICE",
    "MATCH_STRATEGIES",
    "MatchStrategy",
    "PAIR_SYNERGY_DICE",
    "POLICIES",
    "PolicyProfile",
    "ROSTER",
    "RivalInfo",
    "WEATHER_NOTES",
    "WeatherModifiers",
    "choose_synergy_curios",
    "choose_synergy_dice",
    "detect_core_archetype",
    "detect_match_mode",
    "lookup_match_strategy",
    "match_opponent_name",
    "resolve_policy",
    "weather_modifiers_for",
]
