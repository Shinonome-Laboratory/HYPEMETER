"""把一天的样本合成为各主题的五项构件与综合指数。

构件（0–100）：
东财快讯只用标题匹配（摘要常罗列一串个股），热榜用标题 + 描述。
- 提及量强度 mention  = 100·(1−e^(−M/k))，M 为加权提及量（热榜按排名 1–2 权重，快讯 0.5，手动 1）
- 跨平台扩散 spread   = 命中来源数 / 当日有效来源数
- 专业视角介入 expert = 来自财经快讯或含专业词的样本占比 ÷ expert_full（封顶 100）
- 情绪强度 emotion    = 样本情绪分（0–1）均值 ÷ emotion_full（封顶 100）
- 商业链路 commerce   = 含加盟/代购/带货等商业词的样本占比 ÷ commerce_full（封顶 100）
占比都带伪计数收缩：样本很少时向 0 靠拢，避免 1 条样本就满分。
综合指数 = Σ 构件 × 权重。刻度是绝对的，不随历史重标定，所以不同日期可直接比较。
"""
import math
import re

COMP_KEYS = ["mention", "spread", "expert", "emotion", "commerce"]
COMP_NAMES = ["提及量强度", "跨平台扩散", "专业视角介入", "情绪强度", "商业链路"]
# 占比达到该值即记满分（可在 config 的 scaling 中覆盖）
FULL_DEFAULT = {"expert_full": 0.4, "emotion_full": 0.35, "commerce_full": 0.3}

LEXICON = {
    "emotion_strong": ["崩盘", "暴跌", "腰斩", "爆雷", "跑路", "闭店潮", "血亏", "割肉", "暴雷", "崩了", "疯抢", "抢疯",
                       "暴涨", "泡沫", "倒闭潮", "清仓甩卖"],
    "emotion_mild": ["下跌", "大跌", "降价", "涨价", "抢购", "排队", "溢价", "跌破", "热潮", "断货", "炒作", "维权",
                     "投诉", "退货", "清仓", "倒闭", "亏损", "套牢", "黄牛", "闭店", "缩水", "跳水", "飙升", "狂飙",
                     "翻倍", "爆火", "塌房", "割韭菜"],
    "expert": ["分析师", "研报", "券商", "机构", "评级", "同比", "环比", "财报", "业绩", "营收", "净利润", "调研",
               "毛利率", "市占率", "出货量", "渗透率", "估值"],
    "commerce": ["加盟", "招商", "代购", "团购", "直播带货", "带货", "优惠券", "返利", "回收", "寄售", "开店",
                 "回本", "转让", "上架", "预售", "下单链接"],
}


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def _rx(k):
    return re.compile(r"(?<![a-z0-9])" + re.escape(k.lower()) + r"(?![a-z0-9])")


def compile_themes(cfg):
    """word_boundary=True 时，纯英文字母的关键词按整词匹配（日本 / 美国版），其余按去空格子串匹配。"""
    glob = [norm(k) for k in cfg.get("exclude_global", [])]
    wb = cfg.get("word_boundary", False)
    out = []
    for t in cfg["themes"]:
        kws = t.get("keywords") or t.get("aliases") or [t["name"]]
        sub, rx = [], []
        for k in kws:
            (rx.append(_rx(k)) if wb and k.isascii() else sub.append(norm(k)))
        out.append({**t, "_kw": sub, "_rx": rx, "_ex": glob + [norm(k) for k in t.get("exclude", [])]})
    return out


def matches(theme, text_n: str, text_l: str = "") -> bool:
    if any(k in text_n for k in theme["_ex"]):
        return False
    return any(k in text_n for k in theme["_kw"]) or any(r.search(text_l) for r in theme.get("_rx", []))


SRC_WEIGHT_DEFAULT = {"eastmoney": 0.15}


def item_weight(it, src_w=None) -> float:
    if it.get("w") is not None:
        return float(it["w"])
    sw = SRC_WEIGHT_DEFAULT if src_w is None else src_w
    if it["src"] in sw:
        return float(sw[it["src"]])
    if it["src"] == "manual" or not it.get("rank"):
        return 1.0
    return 1.0 + max(0, 50 - int(it["rank"])) / 50.0


def emotion_score(text: str, lex=None) -> float:
    lex = lex or LEXICON
    t = text.lower()
    s = sum(2 for w in lex["emotion_strong"] if w.lower() in t) + sum(1 for w in lex["emotion_mild"] if w.lower() in t)
    s = 40 * s + (10 if re.search(r"[!！]", text) else 0)
    return float(min(100, s))


def is_expert(it, text: str, lex=None, expert_src=("eastmoney",)) -> bool:
    lex = lex or LEXICON
    t = text.lower()
    return it["src"] in expert_src or any(w.lower() in t for w in lex["expert"])


def is_commerce(text: str, lex=None) -> bool:
    lex = lex or LEXICON
    t = text.lower()
    return any(w.lower() in t for w in lex["commerce"])


def score_day(items, cfg):
    themes = compile_themes(cfg)
    k = float(cfg["scaling"]["mention_k"])
    pc = float(cfg["scaling"].get("pseudo_count", 2))
    full = {**FULL_DEFAULT, **{x: float(cfg["scaling"][x]) for x in FULL_DEFAULT if x in cfg["scaling"]}}
    w = cfg["weights"]
    lex = cfg.get("lexicon") or LEXICON
    exp_src = tuple(cfg.get("expert_sources") or ["eastmoney"])
    src_w = {**SRC_WEIGHT_DEFAULT, **(cfg.get("source_weights") or {})}
    active = sorted({it["src"] for it in items if it["src"] not in ("manual", "gnews")})
    out = {}
    for t in themes:
        matched = []
        for it in items:
            text = f'{it["title"]} {it.get("desc", "")}'
            key = it["title"] if it["src"] == "eastmoney" else text
            if matches(t, norm(key), key.lower()):
                matched.append((it, text))
        n = len(matched)
        M = sum(item_weight(it, src_w) for it, _ in matched)
        srcs = sorted({it["src"] for it, _ in matched if it["src"] not in ("manual", "gnews")})
        sh_exp = sum(is_expert(it, tx, lex, exp_src) for it, tx in matched) / (n + pc)
        sh_emo = sum(emotion_score(tx, lex) for _, tx in matched) / 100 / (n + pc)
        sh_com = sum(is_commerce(tx, lex) for _, tx in matched) / (n + pc)
        comp = {
            "mention": 100 * (1 - math.exp(-M / k)),
            "spread": 100 * len(srcs) / max(1, len(active)),
            "expert": min(100.0, 100 * sh_exp / full["expert_full"]),
            "emotion": min(100.0, 100 * sh_emo / full["emotion_full"]),
            "commerce": min(100.0, 100 * sh_com / full["commerce_full"]),
        }
        idx = sum(comp[c] * w[c] for c in COMP_KEYS)
        top = sorted(matched, key=lambda p: (-item_weight(p[0], src_w), p[0].get("rank") or 999))[:12]
        out[t["id"]] = {
            "idx": round(idx, 1),
            "comp": [round(comp[c], 1) for c in COMP_KEYS],
            "mentions": round(M, 2),
            "matched": n,
            "sources": srcs,
            "samples": [{"src": it["src"], "title": it["title"], "url": it.get("url", ""),
                         "rank": it.get("rank")} for it, _ in top],
        }
    return out, active
