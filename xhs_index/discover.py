"""主题自动发现：决定每个地区“现在该监测哪些主题”。

1. 词库（config 里的 themes / extra_groups / groups）每次都全部打分，写进 daily.csv；
2. 从当天标题里抽新词（日文片假名 / 英文专有名词 / 中文里的英文品牌），统计近 7 天的热度；
   新词去 Yahoo Finance 搜索，能对上上市公司 / ETF 的变成“自动词库”；
3. 所有词库按近 7 天加权提及量排名，前 max_auto 个上线；已上线的掉出前列后保留 keep_days 天再下线。
"""
import csv
import hashlib
import logging
import re
import time
from datetime import date, timedelta
from pathlib import Path

from . import feeds
from .scoring import norm
from .util import read_json, write_json

log = logging.getLogger("xhs.discover")
DECAY = 0.85
PALETTE = ["#ff4d6d", "#ffb020", "#a06bff", "#5b7cff", "#25d0b0", "#f4a261", "#6c8cff", "#ff8fa3", "#7bd88f",
           "#c07a4a", "#4a9eff", "#e06b9a", "#5ec8d8", "#c9a227", "#8a93a5"]
SKIP_SRC = {"gnews", "manual"}
# 媒体名、网站常用词：出现在标题里但不是话题本身
MEDIA = ["NHK", "CNBC", "Reuters", "Bloomberg", "Yahoo", "Google", "BBC", "CNN", "AFP", "NYT", "WSJ", "Fox News", "MarketWatch",
         "Nikkei", "BLOG", "Tips", "Code", "Developer", "News", "NEWS", "More", "Update", "Podcast", "Newsletter", "Opinion",
         "Washington", "California", "Texas", "Florida", "New York", "Chinese", "Japanese", "Korean", "European"]


def _data(root: Path) -> Path:
    return root / "data"


# ---------- 抽词 ----------

EN_PHRASE = re.compile(r"\b[A-Z][\w&'.\-]*[A-Za-z0-9](?:\s+[A-Z][\w&'.\-]*[A-Za-z0-9]){0,2}")


def extract_terms(text: str, lang: str, stop: set):
    out = set()
    if lang == "ja":
        out |= {t for t in re.findall(r"[ァ-ヶ][ァ-ヶー・]{2,}", text) if t.strip("ー・") and t not in stop}
        out |= {t for t in re.findall(r"[A-Za-z][A-Za-z0-9&+\-]{2,}", text) if t not in stop}
    elif lang == "en":
        for m in EN_PHRASE.findall(text):
            toks = [t for t in m.split() if t not in stop]
            p = " ".join(toks)
            if len(p) >= 3 and not p.isdigit():
                out.add(p)
    else:  # zh：只抽英文品牌词，中文靠词库匹配
        out |= {t for t in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", text) if t not in stop}
    return out


def term_key(t: str, lang: str):
    return t.lower() if lang != "ja" else t


def count_terms(items, cfg, known: set):
    lang, stop = cfg.get("lang", "zh"), {str(x) for x in cfg["discovery"].get("stopwords", [])}
    stop_l = {s.lower() for s in stop}
    acc = {}
    for it in items:
        if it["src"] in SKIP_SRC:
            continue
        terms = extract_terms(it["title"], lang, stop)
        if it.get("role") == "trend" and len(it["title"]) <= 40:
            terms.add(it["title"].strip())
        w = it.get("w") or 0.5
        for t in terms:
            k = term_key(t, lang)
            nk = norm(k)
            if k in stop_l or nk in known or len(k) < 2 or any(len(a) >= 4 and a in nk for a in known):
                continue  # 已被词库覆盖（如 “bitcoin price” 含 “bitcoin”）
            a = acc.setdefault(k, {"disp": t, "c": 0.0, "n": 0, "src": set()})
            a["c"] += w
            a["n"] += 1
            a["src"].add(it["src"])
    return acc


def store_terms(root: Path, d: date, acc, keep_days=30):
    p = _data(root) / "terms.csv"
    rows = []
    if p.exists():
        with open(p, encoding="utf-8", newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["date"] != d.isoformat()
                    and date.fromisoformat(r["date"]) >= d - timedelta(days=keep_days)]
    for k, a in acc.items():
        rows.append({"date": d.isoformat(), "term": k, "disp": a["disp"], "c": round(a["c"], 3), "n": a["n"],
                     "nsrc": len(a["src"])})
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["date", "term", "disp", "c", "n", "nsrc"])
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["date"], r["term"])))
    return rows


def rank_terms(rows, today: date):
    agg = {}
    for r in rows:
        age = (today - date.fromisoformat(r["date"])).days
        if age > 6:
            continue
        a = agg.setdefault(r["term"], {"disp": r["disp"], "S": 0.0, "days": set(), "today": 0.0, "nsrc": 0,
                                       "nsrc_max": 0})
        a["S"] += float(r["c"]) * DECAY ** age
        a["days"].add(r["date"])
        a["nsrc_max"] = max(a["nsrc_max"], int(r["nsrc"]))
        if age == 0:
            a["today"] = float(r["c"])
            a["nsrc"] = int(r["nsrc"])
    return sorted(agg.items(), key=lambda kv: -kv[1]["S"])


# ---------- 新词 → 标的 ----------

def _market(q):
    sym, qt = q.get("symbol", ""), q.get("quoteType", "")
    if qt == "CRYPTOCURRENCY":
        return "加密"
    if qt == "ETF":
        return "ETF/基金"
    if sym.endswith(".T"):
        return "日股"
    if sym.endswith(".HK"):
        return "港股"
    if sym.endswith((".SS", ".SZ")):
        return "A股"
    return "美股"


def _quote_obj(q):
    sym = q.get("symbol", "")
    return {"secid": f"yf.{sym}", "name": (q.get("shortname") or q.get("longname") or sym).strip(), "market": _market(q)}


SUFFIX = re.compile(r"\b(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|holdings?|group|grp|sa|se|ag|nv|"
                    r"kk|international|intl|technologies|technology|the|class [a-z]|adr|ord|shares?)\b\.?")


def name_core(name: str) -> str:
    n = re.sub(r"[^a-z0-9& ]+", " ", name.lower())
    n = SUFFIX.sub(" ", n)
    return re.sub(r"\s+", " ", n).strip()


def pick_quotes(term, quotes, region):
    """只接受“公司名去掉 Inc / Holdings 等后缀后与该词完全一致”的标的。
    不再接受“代码与该词相同”：WEEK、TECH、DROP 这类代码会把普通英文词误配成标的。"""
    tc = name_core(term)
    local = (lambda s: s.endswith(".T")) if region == "JP" else (lambda s: "." not in s) if region == "US" else \
        (lambda s: s.endswith((".SS", ".SZ", ".HK")))
    out = []
    for q in sorted(quotes, key=lambda q: not local(q.get("symbol", ""))):
        sym, qt = q.get("symbol", ""), q.get("quoteType", "")
        if qt not in ("EQUITY", "ETF", "CRYPTOCURRENCY") or "=" in sym:
            continue
        names = {name_core(q.get("shortname") or ""), name_core(q.get("longname") or "")} - {""}
        # 名称完全一致；或代码与该词相同且公司名以该词开头（Meta → META “Meta Platforms”）
        if tc and (tc in names or (sym.split(".")[0].upper() == term.upper().replace(" ", "")
                                   and any(n.startswith(tc + " ") for n in names))):
            out.append(_quote_obj(q))
        if len(out) >= 3:
            break
    return out


WORDISH = re.compile(r"^[A-Za-z][a-z]+$")   # 只有首字母可能大写的单个拉丁词，如 Dream、Bullish


def common_word(term: str, texts) -> bool:
    """普通词判定：全小写的词不是专有名词；首字母大写的单词如果在原文里也常以小写出现
    （≥2 次且占其出现次数 ≥15%），就是普通词（dream、bullish），不是品牌（Nintendo、Radware 几乎不会小写）。"""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9&+\-]*", term or ""):
        return False
    if term.islower():
        return True
    if not WORDISH.match(term):
        return False  # 全大写缩写、驼峰（IMAX、CoreWeave）不按此判断
    rc = re.compile(r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])")
    rl = re.compile(r"(?<![A-Za-z])" + re.escape(term.lower()) + r"(?![A-Za-z])")
    cap = sum(len(rc.findall(t)) for t in texts)
    low = sum(len(rl.findall(t)) for t in texts)
    return low >= 2 and low >= 0.15 * (cap + low)


def recent_texts(root: Path, today: date, days: int = 7):
    """最近几天原始样本的标题 + 摘要，用于普通词判定。"""
    from . import store
    out = []
    for i in range(days):
        for it in store.load_day_items(root, today - timedelta(days=i)):
            out.append(f'{it.get("title", "")} {it.get("desc", "")}')
    return out


def english_reference(main_root: Path, days: int = 45):
    """普通词判定用的英文参照语料：美国版新闻回溯的标题（量大、多为句首大写的写法）。"""
    import gzip
    import json
    d = Path(main_root) / "regions" / "us" / "data" / "backfill" / "items"
    out = []
    for p in sorted(d.glob("*.jsonl.gz"))[-days:]:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            out += [json.loads(x)["t"] for x in f if x.strip()]
    return out


def _sym_core(secid: str) -> str:
    return secid.split(".", 1)[1] if secid.startswith("yf.") else secid


def validate_auto(cfg, root: Path, texts):
    """按现行规则复查已有的自动词库，删掉“只因代码相同才对上”的和普通词。返回被删的 id。"""
    auto_p, cache_p = _data(root) / "auto_groups.json", _data(root) / "ticker_cache.json"
    auto, cache = read_json(auto_p, {}), read_json(cache_p, {})
    lang = cfg.get("lang", "zh")
    bad = []
    for gid, g in list(auto.items()):
        term = g["name"]
        tc = name_core(term)
        by_name = [t for t in g.get("tickers", []) if name_core(t.get("name", "")) == tc
                   or (_sym_core(t["secid"]).upper().split(".")[0] == term.upper()
                       and name_core(t.get("name", "")).startswith(tc + " "))]
        sym_only = not by_name and any(_sym_core(t["secid"]).upper().split(".")[0] == term.upper()
                                       for t in g.get("tickers", []))
        if sym_only or common_word(term, texts) or term in MEDIA:
            bad.append(gid)
            auto.pop(gid)
            k = term_key(term, lang)
            cache[k] = {"t": time.time(), "tickers": [], "rejected": "symbol" if sym_only else "common"}
    if bad:
        write_json(auto_p, auto)
        write_json(cache_p, cache)
        st_p = _data(root) / "active.json"
        st = read_json(st_p, {})
        if isinstance(st, dict):
            for gid in bad:
                st.pop(gid, None)
                for v in st.values():
                    if isinstance(v, dict):
                        v.pop(gid, None)
            write_json(st_p, st)
    return bad


def map_new_terms(cfg, root: Path, ranked, today: date, hist_days: int, texts=()):
    """对排名靠前、还没查过的新词查 Yahoo，能对上的变成自动词库。"""
    d = cfg["discovery"]
    cache_p = _data(root) / "ticker_cache.json"
    cache = read_json(cache_p, {})
    auto_p = _data(root) / "auto_groups.json"
    auto = read_json(auto_p, {})
    black = {b.lower() for b in d.get("blacklist", [])}
    media = {m.lower() for m in MEDIA} | {str(x).lower() for x in d.get("stopwords", [])}
    need_days = min(int(d.get("min_days", 2)), max(1, hist_days))
    lookups, budget = 0, int(d.get("yahoo_lookups", 20))
    for k, a in ranked[:120]:
        if lookups >= budget:
            break
        latin = re.sub(r"[^A-Za-z]", "", k)
        if len(latin) < 4 or k in black or k in media:
            continue  # Yahoo 只认得拉丁字母的名称；太短的缩写误配太多
        if common_word(a["disp"], texts):
            continue  # 普通词（dream、bullish）不是品牌
        if len(a["days"]) < max(need_days, 1) or (len(a["days"]) < 2 and a.get("nsrc_max", 1) < 2):
            continue  # 至少 2 个来源或 2 天出现过
        c = cache.get(k)
        try:
            if c and time.time() - c["t"] < 14 * 86400:
                tickers = c.get("tickers", [])
            else:
                quotes = feeds.yahoo_search(cfg, a["disp"])
                lookups += 1
                tickers = pick_quotes(a["disp"], quotes, cfg.get("yahoo_region", "US"))
                cache[k] = {"t": time.time(), "tickers": tickers}
                time.sleep(0.4)
            if tickers:
                gid = "x_" + hashlib.md5(k.encode("utf-8")).hexdigest()[:8]
                auto.setdefault(gid, {"id": gid, "name": a["disp"], "keywords": [a["disp"]], "aliases": [a["disp"]],
                                      "tickers": tickers, "category": "自动", "origin": "yahoo",
                                      "created": today.isoformat()})
        except Exception as e:  # noqa: BLE001
            log.warning("yahoo search %s failed: %s", k, e)
    write_json(cache_p, cache)
    write_json(auto_p, auto)
    return list(auto.values()), cache


def auto_groups(root: Path):
    return list(read_json(_data(root) / "auto_groups.json", {}).values())


# ---------- 上线 / 下线 ----------

def select_active(cfg, groups, daily, today: date, root: Path, ranked_terms=None, cache=None):
    d = cfg["discovery"]
    N, keep = int(d.get("max_auto", 15)), int(d.get("keep_days", 14))
    pinned, black = set(d.get("pinned", [])), {b.lower() for b in d.get("blacklist", [])}
    recent = sorted({r["date"] for rows in daily.values() for r in rows
                     if 0 <= (today - date.fromisoformat(r["date"])).days <= 6})
    need_days = min(int(d.get("min_days", 2)), max(1, len(recent)))
    stats = []
    for g in groups:
        S, days, tod = 0.0, 0, 0
        for r in daily.get(g["id"], []):
            age = (today - date.fromisoformat(r["date"])).days
            if 0 <= age <= 6:
                S += r["mentions"] * DECAY ** age
                days += r["matched"] > 0
                if age == 0:
                    tod = r["matched"]
        blocked = g["id"] in black or g["name"].lower() in black
        eligible = bool(g.get("tickers")) and not blocked and days >= need_days and S > 0
        stats.append({"id": g["id"], "name": g["name"], "S": round(S, 2), "days": days, "today": tod,
                      "tickers": [t["name"] for t in g.get("tickers", [])][:3], "auto": g.get("origin") == "yahoo",
                      "eligible": eligible, "blocked": blocked})
    stats.sort(key=lambda s: -s["S"])
    elig = [s for s in stats if s["eligible"]]
    rank = {s["id"]: i for i, s in enumerate(elig)}
    top = {s["id"] for s in elig[:N]}
    state_p = _data(root) / "active.json"
    state = read_json(state_p, {})
    for gid in top:
        state.setdefault(gid, {"since": today.isoformat()})["last_top"] = today.isoformat()
    active = set(top) | (pinned - black)
    for gid, st in list(state.items()):
        if gid in active:
            continue
        lt = date.fromisoformat(st.get("last_top", "1970-01-01"))
        if gid in rank and rank[gid] < 2 * N and (today - lt).days <= keep:
            active.add(gid)
        elif (today - lt).days > keep:
            state.pop(gid)
    write_json(state_p, state)
    table = []
    for s in stats[:40]:
        st = "blocked" if s["blocked"] else "active" if s["id"] in active else "candidate" if s["eligible"] else "cold"
        table.append({**{k: s[k] for k in ("id", "name", "S", "days", "today", "tickers", "auto")}, "status": st})
    # 还没对上标的的新词（只展示，不监测）
    pend = []
    if ranked_terms:
        for k, a in ranked_terms[:30]:
            c = (cache or {}).get(k)
            if c and c["tickers"]:
                continue
            pend.append({"name": a["disp"], "S": round(a["S"], 2), "days": len(a["days"]), "today": a["today"],
                         "status": "nomap" if c else "pending"})
            if len(pend) >= 12:
                break
    return active, table, pend


def theme_obj(g, default_w=0.03):
    """把词库条目补全成 analytics 需要的主题对象。"""
    h = int(hashlib.md5(g["id"].encode()).hexdigest(), 16)
    tick = g.get("tickers", [])
    return {**g,
            "name_ja": g.get("name_ja") or g["name"], "name_en": g.get("name_en") or g["name"],
            "sub": g.get("sub") or " · ".join(t["name"] for t in tick[:3]),
            "sub_ja": g.get("sub_ja") or g.get("sub") or " · ".join(t["name"] for t in tick[:3]),
            "sub_en": g.get("sub_en") or g.get("sub") or " · ".join(t.get("en") or t["name"] for t in tick[:3]),
            "category": g.get("category", ""), "color": g.get("color") or PALETTE[h % len(PALETTE)],
            "w": g.get("w", default_w), "keywords": g.get("keywords") or g.get("aliases") or [g["name"]],
            "auto": g.get("origin") == "yahoo"}
