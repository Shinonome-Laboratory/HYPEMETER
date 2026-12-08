"""历史存储：
- data/raw/YYYY-MM-DD.jsonl.gz   当天所有运行抓到的样本（按 来源+标题 去重，保留最好排名）
- data/daily.csv                 每天每个主题一行：指数、五项构件、提及量、样本数、来源
- data/runs.json                 最近 60 次运行的来源状态
- data/prices/<secid>.csv        日线收盘价缓存
"""
import csv
import gzip
import json
from datetime import date, timedelta
from pathlib import Path

from .scoring import norm
from .util import read_json, write_json

DAILY_FIELDS = ["date", "theme", "idx", "c_mention", "c_spread", "c_expert", "c_emotion", "c_commerce",
                "mentions", "matched", "sources"]


def raw_path(root: Path, d: date) -> Path:
    return root / "data" / "raw" / f"{d.isoformat()}.jsonl.gz"


def load_day_items(root: Path, d: date):
    p = raw_path(root, d)
    if not p.exists():
        return []
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


# Google 新闻检索的条目链接是很长的跳转编码，且不参与打分；只存标题，原始样本体积约为原来的 1/4
LEAN_SRC = {"gnews"}


def _lean(it):
    if it.get("src") in LEAN_SRC:
        return {k: v for k, v in it.items() if k not in ("url", "desc")}
    return it


def merge_day_items(root: Path, d: date, new_items):
    """把本次抓取并入当天样本。手动样本每次全量重载，不累积。"""
    cur = {}
    for it in load_day_items(root, d):
        if it["src"] != "manual":
            cur[(it["src"], norm(it["title"]))] = it
    for it in new_items:
        key = (it["src"], norm(it["title"]))
        old = cur.get(key)
        if old is None:
            cur[key] = dict(it, seen=1)
        else:
            if it.get("rank") and (not old.get("rank") or it["rank"] < old["rank"]):
                old["rank"] = it["rank"]
            old["seen"] = old.get("seen", 1) + 1
            old["desc"] = old.get("desc") or it.get("desc", "")
    items = [_lean(it) for it in cur.values()]
    p = raw_path(root, d)
    p.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(p, "wt", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    return items


def load_daily(root: Path, name: str = "daily.csv"):
    """返回 {theme: [row,...]}，按日期升序。row 的数值已转为 float。"""
    p = root / "data" / name
    out = {}
    if not p.exists():
        return out
    with open(p, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            row = {"date": r["date"], "idx": float(r["idx"]),
                   "comp": [float(r[k]) for k in DAILY_FIELDS[3:8]],
                   "mentions": float(r["mentions"]), "matched": int(r["matched"]),
                   "sources": [s for s in r["sources"].split("|") if s]}
            out.setdefault(r["theme"], []).append(row)
    for rows in out.values():
        rows.sort(key=lambda x: x["date"])
    return out


def upsert_daily(root: Path, d: date, scores: dict, keep_ids=None):
    daily = load_daily(root)
    if keep_ids is not None:  # 配置里删掉的主题，历史也一并移除
        daily = {k: v for k, v in daily.items() if k in keep_ids}
    ds = d.isoformat()
    for tid, s in scores.items():
        rows = [r for r in daily.get(tid, []) if r["date"] != ds]
        rows.append({"date": ds, "idx": s["idx"], "comp": s["comp"], "mentions": s["mentions"],
                     "matched": s["matched"], "sources": s["sources"]})
        rows.sort(key=lambda x: x["date"])
        daily[tid] = rows
    p = root / "data" / "daily.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    allrows = sorted(((r["date"], tid, r) for tid, rows in daily.items() for r in rows))
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(DAILY_FIELDS)
        for ds_, tid, r in allrows:
            w.writerow([ds_, tid, r["idx"], *r["comp"], r["mentions"], r["matched"], "|".join(r["sources"])])
    return daily


def write_daily(root: Path, daily: dict, name: str = "daily.csv"):
    """整表写出 {theme: [row]}。"""
    p = root / "data" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    allrows = sorted(((r["date"], tid, r) for tid, rows in daily.items() for r in rows), key=lambda x: (x[0], x[1]))
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(DAILY_FIELDS)
        for ds_, tid, r in allrows:
            w.writerow([ds_, tid, r["idx"], *r["comp"], r["mentions"], r["matched"], "|".join(r["sources"])])


def append_run(root: Path, run: dict, keep=60):
    p = root / "data" / "runs.json"
    runs = read_json(p, [])
    runs.append(run)
    runs = runs[-keep:]
    write_json(p, runs)
    return runs


def prune_raw(root: Path, today: date, days: int):
    cutoff = today - timedelta(days=days)
    for p in (root / "data" / "raw").glob("*.jsonl.gz"):
        try:
            if date.fromisoformat(p.name[:10]) < cutoff:
                p.unlink()
        except ValueError:
            pass
