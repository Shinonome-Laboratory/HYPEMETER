"""由历史指数与行情派生：变化、分位、事件对账、阈值区间统计、爆发预判、危机雷达，并组装 latest.json。

所有依赖历史的指标在样本不足时返回 None，页面显示“积累中”，不做任何填充。
"""
import bisect
import math
import statistics
from datetime import date, timedelta

from .scoring import COMP_KEYS, COMP_NAMES, FULL_DEFAULT, LEXICON
from .sources import SOURCE_NAMES

# 五档：冷 / 正常 / 警戒 / 高危 / 极端
BANDS = [(0, 50, "0 – 50", "低分位，情绪未参与定价"), (50, 70, "50 – 70", "讨论启动，仍以兴趣人群为主"),
         (70, 85, "70 – 85", "警戒，开始对账"), (85, 95, "85 – 95", "高危，检查触发器"),
         (95, 101, "95 – 100", "极端区")]
ZONES = [(95, "extreme"), (85, "high"), (70, "watch"), (50, "normal"), (0, "cold")]


def zone(v):
    if v is None:
        return None
    return next(z for lo, z in ZONES if v >= lo)
HORIZONS = (7, 15, 30)
_KEYS = {}


def _d(s):
    return date.fromisoformat(s)


def value_at(rows, d: date, tol=3):
    """rows 升序；取日期 ≤ d 且不早于 d−tol 的最后一行。"""
    keys = [r["date"] for r in rows]
    i = bisect.bisect_right(keys, d.isoformat()) - 1
    if i >= 0 and (d - _d(keys[i])).days <= tol:
        return rows[i]
    return None


def derived(rows, today: date):
    cur = rows[-1] if rows else None
    if not cur:
        return {"d7": None, "d30": None, "pct": None, "avg7": None}
    r7, r30 = value_at(rows[:-1], today - timedelta(days=7)), value_at(rows[:-1], today - timedelta(days=30))
    past = [r["idx"] for r in rows[:-1]]
    pct = (100 * sum(v <= cur["idx"] for v in past) / len(past)) if len(past) >= 30 else None
    last7 = [r["mentions"] for r in rows if (today - _d(r["date"])).days < 7]
    return {"d7": round(cur["idx"] - r7["idx"], 1) if r7 else None,
            "d30": round(cur["idx"] - r30["idx"], 1) if r30 else None,
            "pct": round(pct, 1) if pct is not None else None,
            "avg7": round(sum(last7) / len(last7), 2) if last7 else None}


def basket_path(secids, prices, d: date, n: int):
    """信号日之后第一个交易日收盘为基准，等权篮子未来 n 个交易日的相对净值路径。"""
    paths, dates = [], None
    for sid in secids:
        rows = prices.get(sid) or []
        ck = (sid, len(rows), rows[-1][0] if rows else None)
        keys = _KEYS.get(ck)
        if keys is None:
            keys = _KEYS[ck] = [r[0] for r in rows]
        i = bisect.bisect_right(keys, d.isoformat())
        if i >= len(rows):
            continue
        seg = rows[i:i + n + 1]
        base = seg[0][1]
        if base <= 0:
            continue
        paths.append([c / base for _, c in seg])
        if dates is None:
            dates = [x for x, _ in seg]
    if not paths:
        return [], []
    L = min(len(p) for p in paths)
    rel = [sum(p[j] for p in paths) / len(paths) for j in range(L)]
    return rel, dates[:L]


def first_hit(rel, thr, upto):
    for j in range(1, min(len(rel), upto + 1)):
        if rel[j] - 1 <= -thr:
            return j
    return None


def detect_events(theme, rows, prices, th):
    secids = [t["secid"] for t in theme.get("tickers", [])]
    N, thr, sig = th["window_trading_days"], th["hit_drawdown"], th["signal"]
    out, prev, last = [], None, None
    for r in rows:
        d, v = _d(r["date"]), r["idx"]
        if v >= sig and (prev is None or prev < sig) and (last is None or (d - last).days >= th["cooldown_days"]):
            last = d
            # 文案由前端按语言生成，这里只输出结构化字段
            ev = {"theme": theme["id"], "date": r["date"], "idx": v, "maxdd": None, "lag": None,
                  "elapsed": 0, "window": N, "thr": thr}
            if not secids:
                ev.update(status="nomap")
            else:
                rel, dates = basket_path(secids, prices, d, N)
                ev["elapsed"] = max(0, len(rel) - 1)
                if len(rel) <= 1:
                    ev.update(status="pend")
                else:
                    ev["maxdd"] = round((min(rel[1:]) - 1) * 100, 1)
                    j = first_hit(rel, thr, N)
                    if j:
                        ev.update(status="hit", lag=(_d(dates[j]) - d).days)
                    elif len(rel) - 1 >= N:
                        ev.update(status="div")
                    else:
                        ev.update(status="pend")
            out.append(ev)
        prev = v
    return out


def band_stats(themes, daily, prices):
    acc = {b[2]: {"n7": 0, "h7": 0, "n30": 0, "h10": 0, "h20": 0, "lags": []} for b in BANDS}
    for t in themes:
        secids = [x["secid"] for x in t.get("tickers", [])]
        if not secids:
            continue
        for r in daily.get(t["id"], []):
            band = next(b[2] for b in BANDS if b[0] <= r["idx"] < b[1])
            rel, dates = basket_path(secids, prices, _d(r["date"]), 30)
            a = acc[band]
            if len(rel) - 1 >= 7:
                a["n7"] += 1
                a["h7"] += min(rel[1:8]) - 1 <= -0.05
            if len(rel) - 1 >= 30:
                a["n30"] += 1
                dd = min(rel[1:31]) - 1
                a["h10"] += dd <= -0.10
                a["h20"] += dd <= -0.20
                j = first_hit(rel, 0.10, 30)
                if j:
                    a["lags"].append((_d(dates[j]) - _d(r["date"])).days)
    out = []
    for key, (lo, hi, label, note) in enumerate(BANDS):
        a = acc[label]
        out.append({"key": key, "band": label, "n7": a["n7"], "n30": a["n30"],
                    "p7": round(100 * a["h7"] / a["n7"], 1) if a["n7"] else None,
                    "p30_10": round(100 * a["h10"] / a["n30"], 1) if a["n30"] else None,
                    "p30_20": round(100 * a["h20"] / a["n30"], 1) if a["n30"] else None,
                    "lag": statistics.median(a["lags"]) if a["lags"] else None, "note": note})
    return out


def _phi(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def forecast(rows, th):
    """最近 14 天线性趋势外推 + 残差波动，估计窗口内触及极端区的概率（反射原理近似）。需 ≥7 天。"""
    if len(rows) < 7:
        return None
    pts = rows[-14:]
    x0 = _d(pts[0]["date"])
    xs = [(_d(r["date"]) - x0).days for r in pts]
    ys = [r["idx"] for r in pts]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs) or 1
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    s = max(2.0, math.sqrt(sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys)) / max(1, n - 2)))
    cur, ext = ys[-1], th["extreme"]
    probs = []
    for h in HORIZONS:
        if cur >= ext:
            probs.append(1.0)
            continue
        z = (ext - (cur + b * h)) / (s * math.sqrt(1 + h / 7))
        probs.append(round(min(0.99, 2 * (1 - _phi(z))), 3))
    eta = math.ceil((ext - cur) / b) if b > 0 and cur < ext else (0 if cur >= ext else None)
    return {"p": probs, "slope": round(b, 2), "sd": round(s, 2), "eta_days": eta, "n": n}


def triggers(cur, der):
    def t(key, val, ok):
        return {"key": key, "on": bool(ok) if val is not None else False, "na": val is None}
    return [t("idx85", cur["idx"], cur["idx"] >= 85),
            t("d7", der["d7"], der["d7"] is not None and der["d7"] >= 2),
            t("d30", der["d30"], der["d30"] is not None and der["d30"] >= 8),
            t("pct98", der["pct"], der["pct"] is not None and der["pct"] >= 98),
            t("spread75", cur["comp"][1], cur["comp"][1] >= 75),
            t("expert60", cur["comp"][2], cur["comp"][2] >= 60)]


def radar(themes, daily, prices, th, today):
    def crisis_on(rows, i):
        r = rows[i]
        p = value_at(rows[:i], _d(r["date"]) - timedelta(days=7))
        return r["idx"] >= th["high"] and p is not None and r["idx"] - p["idx"] >= th["crisis_d7"]
    cat = {t["id"]: t.get("category") for t in themes}
    rc = th.get("resonance_category", "消费")
    by_date = {}
    for t in themes:
        rows = daily.get(t["id"], [])
        for i, r in enumerate(rows):
            if crisis_on(rows, i):
                by_date.setdefault(r["date"], []).append(t["id"])
    cur = by_date.get(today.isoformat(), [])
    disc = [x for x in cur if cat.get(x) == rc]
    dds = []
    tk = {t["id"]: [x["secid"] for x in t.get("tickers", [])] for t in themes}
    for ds, ids in by_date.items():
        ids = [x for x in ids if cat.get(x) == rc]
        if len(ids) < 2 or ds == today.isoformat():
            continue
        secids = sorted({s for x in ids for s in tk[x]})
        rel, _ = basket_path(secids, prices, _d(ds), 30)
        if len(rel) - 1 >= 30:
            dds.append(min(rel[1:31]) - 1)
    return {"crises": cur, "resonance": len(disc) >= 2,
            "exposure_median": round(statistics.median(dds) * 100, 1) if dds else None,
            "exposure_n": len(dds), "resonance_days": sum(1 for ids in by_date.values()
                                                          if sum(cat.get(x) == rc for x in ids) >= 2),
            "category": rc}


def _titles(r):
    return {"title": r["title"], "title_ja": r.get("title_ja") or r["title"], "title_en": r.get("title_en") or r["title"]}


def catalysts(cfg, today):
    out = []
    c = cfg.get("catalysts") or {}
    for k in range(0, 8):
        d = today + timedelta(days=k)
        for r in c.get("recurring", []):
            if d.strftime("%m-%d") == r["md"]:
                out.append({**_titles(r), "date": d.isoformat(), "themes": r.get("themes", [])})
        for r in c.get("once", []):
            if str(r["date"]) == d.isoformat():
                out.append({**_titles(r), "date": d.isoformat(), "themes": r.get("themes", [])})
    return out


def build_latest(cfg, daily, prices, price_errors, scores, active, status, runs, now):
    th = cfg["thresholds"]
    today = now.date()
    hist_dates = sorted({r["date"] for rows in daily.values() for r in rows})
    # 0 命中的日子是“没有样本”，不是“热度为 0”：所有统计只用有样本的日子
    daily_all, daily = daily, {k: [r for r in v if r["matched"] > 0] for k, v in daily.items()}
    themes_out, events = [], []
    for t in cfg["themes"]:
        raw = daily_all.get(t["id"], [])
        rows = daily.get(t["id"], [])
        nosample = not raw or raw[-1]["matched"] == 0
        cur = raw[-1] if raw else {"date": None, "idx": 0.0, "comp": [0.0] * 5, "mentions": 0, "matched": 0,
                                   "sources": []}
        der = derived(rows, _d(rows[-1]["date"])) if rows else derived([], today)
        if nosample:
            der = {"d7": None, "d30": None, "pct": None, "avg7": der["avg7"]}
        ev = detect_events(t, rows, prices, th)
        events += ev
        last_sig = next((e for e in reversed(ev)), None)
        tick = []
        for x in t.get("tickers", []):
            p = prices.get(x["secid"]) or []
            chg = round((p[-1][1] / p[-21][1] - 1) * 100, 1) if len(p) > 21 else None
            since = None
            if last_sig and p:
                rel, _ = basket_path([x["secid"]], prices, _d(last_sig["date"]), 10 ** 6)
                since = round((min(rel[1:]) - 1) * 100, 1) if len(rel) > 1 else None
            tick.append({**x, "last": p[-1][1] if p else None, "last_date": p[-1][0] if p else None,
                         "chg20": chg, "dd_since_signal": since, "error": price_errors.get(x["secid"])})
        sc = scores.get(t["id"], {}) if cur["date"] == today.isoformat() else {}
        themes_out.append({
            "id": t["id"], "name": t["name"], "sub": t.get("sub", ""), "category": t.get("category", ""),
            "color": t.get("color", "#8b93a5"), "w": t.get("w", 1), "zone": None if nosample else zone(cur["idx"]),
            "auto": t.get("auto", False),
            "intent": t.get("intent", ""), "intent_ja": t.get("intent_ja", ""), "intent_en": t.get("intent_en", ""),
            "name_ja": t.get("name_ja") or t["name"], "name_en": t.get("name_en") or t["name"],
            "sub_ja": t.get("sub_ja") or t.get("sub", ""), "sub_en": t.get("sub_en") or t.get("sub", ""),
            "date": cur["date"], "idx": None if nosample else cur["idx"], "nosample": nosample,
            "last_data_date": rows[-1]["date"] if rows else None, "data_days": len(rows),
            "comp": cur["comp"], "mentions": cur["mentions"],
            "matched": cur["matched"], "sources": cur["sources"], **der,
            "extreme": not nosample and (cur["idx"] >= th["extreme"] or
                                         (der["pct"] is not None and der["pct"] >= th["extreme_pct"])),
            "series": [[r["date"], r["idx"]] for r in rows[-400:]],
            "mentions_series": [[r["date"], r["mentions"]] for r in rows[-60:]],
            "samples": sc.get("samples", []), "forecast": None if nosample else forecast(rows, th),
            "triggers": triggers(cur, der) if not nosample else
            [dict(x, on=False, na=True) for x in triggers(cur, der)], "tickers": tick, "keywords": t["keywords"],
            "last_signal": last_sig["date"] if last_sig else None,
        })
    done = [e for e in events if e["status"] in ("hit", "div")]
    hits = [e for e in done if e["status"] == "hit"]
    vals = [t["idx"] for t in themes_out if t["idx"] is not None]
    wsum = sum(t["w"] for t in themes_out if t["idx"] is not None)
    fc = [t for t in themes_out if t["forecast"]]
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "date": today.isoformat(),
        "history_days": len(hist_dates),
        "history_start": hist_dates[0] if hist_dates else None,
        "kpi": {
            # 综合指数：有样本主题按权重 w 加权
            "composite": round(sum(t["idx"] * t["w"] for t in themes_out if t["idx"] is not None) / wsum, 1)
            if wsum else None,
            "extreme": sum(t["extreme"] for t in themes_out), "themes": len(themes_out), "with_data": len(vals),
            "high7": sum(t["forecast"]["p"][0] >= 0.5 for t in fc) if fc else None,
            "hit_rate": round(100 * len(hits) / len(done), 1) if done else None,
            "avg_lag": round(sum(e["lag"] for e in hits) / len(hits), 1) if hits else None,
        },
        "sources": status, "active_sources": active,
        "runs": [{"at": r["at"], "ok": r["ok"], "items": r["items"],
                  "sources": {s["id"]: s["count"] for s in r["sources"]}} for r in runs[-24:]],
        "themes": themes_out,
        "events": sorted(events, key=lambda e: e["date"], reverse=True),
        "event_counts": {k: sum(e["status"] == k for e in events) for k in ("hit", "div", "pend", "nomap")},
        "bands": band_stats(cfg["themes"], daily, prices),
        "radar": radar(cfg["themes"], daily, prices, th, today),
        "catalysts": catalysts(cfg, today),
        "checklist": cfg.get("checklist", []),
        "config": {"weights": [cfg["weights"][k] for k in COMP_KEYS], "comp_names": COMP_NAMES,
                   "mention_k": cfg["scaling"]["mention_k"], "pseudo_count": cfg["scaling"].get("pseudo_count", 2),
                   "full": {x: cfg["scaling"].get(x, v) for x, v in FULL_DEFAULT.items()},
                   "thresholds": th, "schedule_bj": cfg.get("schedule_bj", []), "lexicon": LEXICON,
                   "source_names": SOURCE_NAMES},
    }
