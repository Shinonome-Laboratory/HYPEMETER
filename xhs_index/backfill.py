"""新闻回溯：用 Google 新闻的按日期搜索，补回每个主题过去一年每天的新闻，算一条“新闻口径”指数。

- 查询按周进行（after:周一 before:下周一），一周结果达到上限（约 100 条，说明被截断）时拆成按天查。
- 每次运行在时间预算内补一部分，最新的周先补；当前这一周每天重查一次，直到过完。
- 条目只存日期、所属词库、标题（最多 100 字）、媒体名，按天存成 data/backfill/items/YYYY-MM-DD.jsonl.gz；
  查完的日子之后不再改写，文件按确定方式压缩，内容不变时 git 不会记为改动。
- 新闻口径指数与实时指数用同样的五项构件，但“跨平台扩散”改为当天报道该主题的媒体家数；
  结果写入 data/daily_bf.csv，只为已经查过的日子写行（没查过 ≠ 热度为 0）。
- 词库的查询词变了（别名改动）时，该词库的回填作废重查。
"""
import gzip
import hashlib
import json
import logging
import math
import os
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote

from . import scoring, store
from .feeds import _S, _clean, _local, _strip_source
from .util import read_json, write_json

log = logging.getLogger("xhs.backfill")

TZ_H = {"cn": 8, "jp": 9, "us": -5}           # 按当地日期归日
CAP = 95                                       # Google 新闻 RSS 单次最多约 100 条，达到即视为截断
DEFAULTS = {"enabled": True, "days": 365, "budget_s": 360, "workers": 3, "max_errors": 8,
            "mention_k": 12.0, "spread_full": 8, "expert_publishers": []}
BF_FIELDS = store.DAILY_FIELDS


def bcfg(cfg):
    return {**DEFAULTS, **(cfg.get("backfill") or {})}


def _dir(rroot: Path) -> Path:
    return Path(rroot) / "data" / "backfill"


def google(cfg):
    return cfg.get("google") or {"hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"}


def query(g) -> str:
    al = [str(a) for a in (g.get("keywords") or g.get("aliases") or [])][:4]
    return " OR ".join(f'"{a}"' if " " in a else a for a in al)


def qhash(g) -> str:
    return hashlib.md5(query(g).encode("utf-8")).hexdigest()[:10]


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


# ---------------- 抓取 ----------------

def parse(text: str, tz_h: int):
    """Google 新闻 RSS → [{d, t, p}]，d 为当地日期。"""
    root = ET.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
    tz = timezone(timedelta(hours=tz_h))
    out = []
    for el in root.iter():
        if _local(el.tag) != "item":
            continue
        title = pub = src = ""
        for c in el:
            n = _local(c.tag)
            if n == "title":
                title = _clean(c.text)
            elif n == "pubdate":
                pub = (c.text or "").strip()
            elif n == "source":
                src = _clean(c.text)
        if not title or not pub:
            continue
        try:
            d = parsedate_to_datetime(pub).astimezone(tz).date()
        except (TypeError, ValueError):
            continue
        if not src and " - " in title:
            src = title.rsplit(" - ", 1)[1].strip()
        out.append({"d": d.isoformat(), "t": _strip_source(title), "p": src})
    return out


def fetch(cfg, q: str, a: date, b: date):
    fx = os.environ.get("XHS_FIXTURES")
    tz_h = TZ_H.get(cfg.get("region", "cn"), 8)
    if fx:
        p = Path(fx) / cfg.get("region", "cn") / "gnews_bf.xml"
        rows = parse(p.read_text(encoding="utf-8"), tz_h) if p.exists() else []
        # 测试：把条目的日期平移进查询窗口
        span = max(1, (b - a).days)
        return [{**r, "d": (a + timedelta(days=i % span)).isoformat()} for i, r in enumerate(rows)]
    g = google(cfg)
    full = f"{q} after:{a.isoformat()} before:{b.isoformat()}"
    url = f"https://news.google.com/rss/search?q={quote(full)}&hl={g['hl']}&gl={g['gl']}&ceid={quote(g['ceid'])}"
    r = _S.get(url, timeout=(5, 15))
    r.raise_for_status()
    return parse(r.text, tz_h)


# ---------------- 进度与计划 ----------------

def load_state(rroot):
    return read_json(_dir(rroot) / "state.json", {"v": 1, "groups": {}})


def plan(cfg, groups, state, today: date):
    """返回待查任务 [(gid, kind, start)]，最新的在前。kind = week / day。"""
    b = bcfg(cfg)
    start, yday, ts = today - timedelta(days=int(b["days"])), today - timedelta(days=1), today.isoformat()
    weeks = []
    w = monday(yday)
    while w + timedelta(days=6) >= start:
        weeks.append(w)
        w -= timedelta(days=7)
    tasks = []
    for wk in weeks:
        for g in groups:
            st = state["groups"].get(g["id"]) or {}
            e = (st.get("weeks") or {}).get(wk.isoformat())
            if e is None or (not e.get("done") and e.get("at") != ts and not e.get("split")):
                tasks.append((g["id"], "week", wk))
                continue
            if e.get("split"):
                for i in range(7):
                    d = wk + timedelta(days=i)
                    if d < start or d > yday:
                        continue
                    de = (st.get("days") or {}).get(d.isoformat())
                    if de is None or (not de.get("done") and de.get("at") != ts):
                        tasks.append((g["id"], "day", d))
    return tasks


def run(cfg, groups, rroot, today: date, budget_s=None):
    """在时间预算内执行回填。返回 {queries, items, errors, stopped, remaining}。"""
    b = bcfg(cfg)
    if not b["enabled"]:
        return {"queries": 0, "items": 0, "errors": 0, "stopped": "disabled", "remaining": 0}
    budget = float(budget_s if budget_s is not None else b["budget_s"])
    state = load_state(rroot)
    byid = {g["id"]: g for g in groups}
    reset = set()
    for gid in [k for k in state["groups"] if k not in byid]:  # 已删除的词库：进度和条目一并清掉
        state["groups"].pop(gid)
        reset.add(gid)
    for g in groups:  # 查询词变了：作废重查
        st = state["groups"].setdefault(g["id"], {"hash": qhash(g), "weeks": {}, "days": {}})
        if st.get("hash") != qhash(g):
            state["groups"][g["id"]] = {"hash": qhash(g), "weeks": {}, "days": {}}
            reset.add(g["id"])
    t0, ts, settle = time.time(), today.isoformat(), today - timedelta(days=1)
    new, nq, errs, consec, stopped = [], 0, 0, 0, None

    def job(task):
        gid, kind, s = task
        e = s + timedelta(days=7 if kind == "week" else 1)
        return task, fetch(cfg, query(byid[gid]), s, e)

    with ThreadPoolExecutor(max_workers=int(b["workers"])) as ex:
        while True:
            tasks = plan(cfg, groups, state, today)
            if not tasks:
                break
            if time.time() - t0 > budget:
                stopped = "budget"
                break
            batch = tasks[: int(b["workers"]) * 4]
            futs = [ex.submit(job, t) for t in batch]
            for f in futs:
                try:
                    (gid, kind, s), rows = f.result()
                except Exception as ex_:  # noqa: BLE001
                    errs += 1
                    consec += 1
                    log.warning("backfill query failed: %s", ex_)
                    continue
                consec = 0
                nq += 1
                st = state["groups"][gid]
                if kind == "week":
                    complete = s + timedelta(days=6) < settle
                    # 达到上限说明被截断：标记 split，之后按天查；这次的结果仍先存下
                    st["weeks"][s.isoformat()] = {"n": len(rows), "split": len(rows) >= CAP,
                                                  "done": complete and len(rows) < CAP, "at": ts}
                else:
                    st["days"][s.isoformat()] = {"n": len(rows), "done": s < settle, "at": ts, "capped": len(rows) >= CAP}
                new += [{**r, "g": gid} for r in rows]
            if consec >= int(b["max_errors"]):  # 连续失败多半是被限流：停下，下次运行接着补
                stopped = "errors"
                break
            if not os.environ.get("XHS_FIXTURES"):
                time.sleep(0.2)
    remaining = len(plan(cfg, groups, state, today))
    merge_items(rroot, new, reset)
    state["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_json(_dir(rroot) / "state.json", state)
    log.info("backfill: %d queries, %d items, %d errors, %d tasks left%s", nq, len(new), errs, remaining,
             f" (stopped: {stopped})" if stopped else "")
    return {"queries": nq, "items": len(new), "errors": errs, "stopped": stopped, "remaining": remaining}


# ---------------- 条目存储（按天一个文件） ----------------

TITLE_MAX = 100


def _day_path(rroot, d: str):
    return _dir(rroot) / "items" / f"{d}.jsonl.gz"


def _read(p: Path):
    if not p.exists():
        return []
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def _write(p: Path, rows):
    """确定性写出：固定行序、gzip 头不带时间戳，内容不变则文件字节不变。"""
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: (r["g"], r["t"]))
    body = "".join(json.dumps({"g": r["g"], "t": r["t"], "p": r.get("p", "")}, ensure_ascii=False,
                              separators=(",", ":")) + "\n" for r in rows).encode("utf-8")
    import io
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0) as gz:
        gz.write(body)
    data = buf.getvalue()
    if not p.exists() or p.read_bytes() != data:
        p.write_bytes(data)


def _migrate(rroot):
    """旧格式（按月 items-YYYY-MM.jsonl.gz，行内带日期）拆成按天文件。"""
    old = sorted(_dir(rroot).glob("items-*.jsonl.gz"))
    if not old:
        return
    by = {}
    for p in old:
        for r in _read(p):
            by.setdefault(r["d"], {})[(r["g"], r["t"][:TITLE_MAX])] = {"g": r["g"], "t": r["t"][:TITLE_MAX], "p": r.get("p", "")}
    for d, rows in by.items():
        cur = {(r["g"], r["t"]): r for r in _read(_day_path(rroot, d))}
        cur.update(rows)
        _write(_day_path(rroot, d), cur.values())
    for p in old:
        p.unlink()


def merge_items(rroot, new, reset=()):
    _migrate(rroot)
    reset = set(reset)
    days = {r["d"] for r in new}
    if reset:
        days |= {p.name[:10] for p in (_dir(rroot) / "items").glob("*.jsonl.gz")}
    for d in sorted(days):
        p = _day_path(rroot, d)
        cur = {(r["g"], r["t"]): r for r in _read(p) if r["g"] not in reset}
        for r in new:
            if r["d"] == d:
                t = r["t"][:TITLE_MAX]
                cur[(r["g"], t)] = {"g": r["g"], "t": t, "p": r.get("p", "")}
        if cur:
            _write(p, cur.values())
        elif p.exists():
            p.unlink()


def load_items(rroot):
    """{date: [item]}，同一天同标题只留一条。"""
    _migrate(rroot)
    out = {}
    for p in sorted((_dir(rroot) / "items").glob("*.jsonl.gz")):
        d = p.name[:10]
        seen = {}
        for r in _read(p):
            seen.setdefault(r["t"], {**r, "d": d})
        out[d] = list(seen.values())
    return out


def coverage(state, gid, upto=None):
    """已查过的日子（不含 upto 之后的日子，如当前周还没到的几天）。"""
    st = state["groups"].get(gid) or {}
    days = set()
    for wk, e in (st.get("weeks") or {}).items():
        if e.get("split"):
            continue
        s = date.fromisoformat(wk)
        days |= {(s + timedelta(days=i)).isoformat() for i in range(7)}
    days |= set((st.get("days") or {}).keys())
    if upto:
        days = {d for d in days if d <= upto}
    return days


# ---------------- 新闻口径指数 ----------------

def score_day(items, themes, cfg):
    """items: [{t, p}] → {tid: row}。提及量按条数，扩散按媒体家数。"""
    b = bcfg(cfg)
    k, sf = float(b["mention_k"]), float(b["spread_full"])
    pc = float(cfg["scaling"].get("pseudo_count", 2))
    full = {**scoring.FULL_DEFAULT, **{x: float(cfg["scaling"][x]) for x in scoring.FULL_DEFAULT if x in cfg["scaling"]}}
    w, lex = cfg["weights"], cfg.get("lexicon") or scoring.LEXICON
    exp_pub = {str(x).lower() for x in b.get("expert_publishers") or []}
    pre = [(it, scoring.norm(it["t"]), it["t"].lower()) for it in items]
    out = {}
    for t in themes:
        m = [(it, tl) for it, tn, tl in pre if scoring.matches(t, tn, tl)]
        n = len(m)
        pubs = {it.get("p", "") for it, _ in m if it.get("p")}
        sh_exp = sum(1 for it, tl in m if (it.get("p", "").lower() in exp_pub)
                     or any(x.lower() in tl for x in lex["expert"])) / (n + pc)
        sh_emo = sum(scoring.emotion_score(it["t"], lex) for it, _ in m) / 100 / (n + pc)
        sh_com = sum(scoring.is_commerce(it["t"], lex) for it, _ in m) / (n + pc)
        comp = {
            "mention": 100 * (1 - math.exp(-n / k)),
            "spread": min(100.0, 100 * len(pubs) / sf),
            "expert": min(100.0, 100 * sh_exp / full["expert_full"]),
            "emotion": min(100.0, 100 * sh_emo / full["emotion_full"]),
            "commerce": min(100.0, 100 * sh_com / full["commerce_full"]),
        }
        out[t["id"]] = {"idx": round(sum(comp[c] * w[c] for c in scoring.COMP_KEYS), 1),
                        "comp": [round(comp[c], 1) for c in scoring.COMP_KEYS],
                        "mentions": float(n), "matched": n, "sources": sorted(pubs)[:8]}
    return out


def rescore(cfg, groups, rroot, today: date):
    """按当前配置重算全部回填日子，写 data/daily_bf.csv。返回 {tid: [row]}。"""
    state = load_state(rroot)
    themes = scoring.compile_themes({**cfg, "themes": groups})
    upto = (today - timedelta(days=1)).isoformat()
    cov = {g["id"]: coverage(state, g["id"], upto) for g in groups}
    all_days = sorted(set().union(*cov.values())) if cov else []
    items = load_items(rroot)
    daily = {}
    for d in all_days:
        want = [t for t in themes if d in cov.get(t["id"], ())]
        if not want:
            continue
        sc = score_day(items.get(d, []), want, cfg)
        for tid, r in sc.items():
            daily.setdefault(tid, []).append({"date": d, **r})
    store.write_daily(rroot, daily, "daily_bf.csv")
    return daily


def progress(cfg, groups, rroot, today: date):
    """回填进度：每个词库已覆盖的天数、最早日期。"""
    b = bcfg(cfg)
    state = load_state(rroot)
    start = (today - timedelta(days=int(b["days"]))).isoformat()
    yday = (today - timedelta(days=1)).isoformat()
    per = {}
    for g in groups:
        c = {d for d in coverage(state, g["id"], yday) if d >= start}
        per[g["id"]] = {"days": len(c), "first": min(c) if c else None}
    total = int(b["days"])
    done = sum(v["days"] for v in per.values())
    return {"target_days": total, "groups": len(groups),
            "pct": round(100 * done / max(1, total * len(groups)), 1),
            "first": min((v["first"] for v in per.values() if v["first"]), default=None),
            "per_group": per, "updated": state.get("updated")}
