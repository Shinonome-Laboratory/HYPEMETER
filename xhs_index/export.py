"""历史数据导出与存档。

python -m xhs_index.export --out site/data/export
    为每个地区生成页面“历史 · 下载”用的文件（部署时生成，不提交到仓库）：
      <out>/<region>/manifest.json   文件清单、日期范围、主题列表
      <out>/<region>/history.csv     全部主题的每日指数与构件（含已下线主题）
      <out>/<region>/history_bf.csv  新闻口径指数（Google 新闻回溯，约一年），格式同上
      <out>/<region>/prices.csv      有过样本的主题所映射标的的日线收盘价
      <out>/<region>/raw/<日期>.jsonl.gz  近期原始样本（git 中保留的天数）

python -m xhs_index.export --archive _archive [--month 2026-12]
    把某月的原始样本和指数历史打包成 hypemeter-<YYYY-MM>.tar，供工作流上传到 GitHub Releases 永久保存。
    不指定月份时打包本月；每月前 3 天另外再打包上个月，确保月末最后一次运行也被收录。
"""
import argparse
import csv
import gzip
import io
import json
import os
import shutil
import tarfile
from datetime import date, timedelta
from pathlib import Path

from . import discover, market, store
from .analytics import zone
from .util import REGIONS, ROOT, bj_now, load_region, read_json, write_json

HIST_FIELDS = ["date", "theme_id", "theme", "category", "active", "idx", "zone",
               "c_mention", "c_spread", "c_expert", "c_emotion", "c_commerce", "mentions", "matched", "sources"]
PRICE_FIELDS = ["date", "secid", "yahoo", "name", "market", "themes", "close"]
ARCHIVE_TAG = "data-archive"
# 导出文件里的市场名用该地区的语言（中国版保持中文）
MARKET_L = {
    "jp": {"A股": "中国A株", "港股": "香港株", "美股": "米国株", "日股": "日本株", "ETF/基金": "ETF・投信", "期货": "先物",
           "欧股": "欧州株", "加密": "暗号資産", "外汇": "為替"},
    "us": {"A股": "China A", "港股": "Hong Kong", "美股": "US", "日股": "Japan", "ETF/基金": "ETF/Fund", "期货": "Futures",
           "欧股": "Europe", "加密": "Crypto", "外汇": "FX"},
}


def _rroot(cfg) -> Path:
    return Path(cfg["data_root"])


def _groups(cfg):
    gs = cfg["groups"] + discover.auto_groups(_rroot(cfg))
    return {g["id"]: discover.theme_obj(g) for g in gs}


def _active(root: Path, cfg):
    latest = read_json(root / "site" / "data" / cfg["out"], {})
    return {t["id"] for t in latest.get("themes", [])}


def _raw_days(rroot: Path):
    out = []
    for p in sorted((rroot / "data" / "raw").glob("*.jsonl.gz")):
        try:
            date.fromisoformat(p.name[:10])
        except ValueError:
            continue
        out.append(p)
    return out


def _count(p: Path) -> int:
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def export_region(region: str, out: Path, root: Path = ROOT, repo: str | None = None) -> dict:
    cfg = load_region(region, root)
    rroot = _rroot(cfg)
    groups, active = _groups(cfg), _active(root, cfg)
    daily = store.load_daily(rroot)
    dest = out / region
    if dest.exists():
        shutil.rmtree(dest)
    (dest / "raw").mkdir(parents=True)

    # 指数历史：所有出现在 daily.csv 里的主题，含已下线和配置里已删的
    rows = sorted((r["date"], tid, r) for tid, rs in daily.items() for r in rs)
    themes = {}
    with open(dest / "history.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(HIST_FIELDS)
        for ds, tid, r in rows:
            g = groups.get(tid, {})
            name = g.get("name", tid)
            nos = r["matched"] == 0
            w.writerow([ds, tid, name, g.get("category", ""), int(tid in active),
                        "" if nos else r["idx"], "" if nos else zone(r["idx"]),
                        *r["comp"], r["mentions"], r["matched"], "|".join(r["sources"])])
            t = themes.setdefault(tid, {"id": tid, "name": name, "name_ja": g.get("name_ja", name),
                                        "name_en": g.get("name_en", name), "category": g.get("category", ""),
                                        "active": tid in active, "auto": bool(g.get("auto")),
                                        "first": ds, "last": ds, "days": 0, "days_with_data": 0})
            t["last"] = ds
            t["days"] += 1
            t["days_with_data"] += 0 if nos else 1

    # 新闻口径指数：0 条新闻的日子是“热度为 0”，不是缺数据（只写已回溯的日子）
    bf = store.load_daily(rroot, "daily_bf.csv")
    bf_rows = sorted((r["date"], tid, r) for tid, rs in bf.items() for r in rs)
    with open(dest / "history_bf.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(HIST_FIELDS)
        for ds, tid, r in bf_rows:
            g = groups.get(tid, {})
            name = g.get("name", tid)
            w.writerow([ds, tid, name, g.get("category", ""), int(tid in active), r["idx"], zone(r["idx"]),
                        *r["comp"], r["mentions"], r["matched"], "|".join(r["sources"])])
            t = themes.setdefault(tid, {"id": tid, "name": name, "name_ja": g.get("name_ja", name),
                                        "name_en": g.get("name_en", name), "category": g.get("category", ""),
                                        "active": tid in active, "auto": bool(g.get("auto")),
                                        "first": None, "last": None, "days": 0, "days_with_data": 0})
            t["bf_days"] = t.get("bf_days", 0) + 1
            t["bf_first"] = t.get("bf_first") or ds
    bf_dates = sorted({r[0] for r in bf_rows})

    # 行情：曾有样本（实时或新闻口径）的主题所映射的标的（同一标的被多个主题映射时合并）
    tick = {}
    for tid, t in themes.items():
        if not t["days_with_data"] and not t.get("bf_days"):
            continue
        for tk in groups.get(tid, {}).get("tickers", []):
            e = tick.setdefault(tk["secid"], {"name": tk.get("name", ""), "market": tk.get("market", ""),
                                              "themes": []})
            e["themes"].append(tid)
    n_price, pdates, ml = 0, [], MARKET_L.get(region, {})
    with open(dest / "prices.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(PRICE_FIELDS)
        for secid in sorted(tick):
            e = tick[secid]
            for ds, close in market.load_prices(root, secid):
                w.writerow([ds, secid, market.yahoo_symbol(secid) or "", e["name"], ml.get(e["market"], e["market"]),
                            "|".join(e["themes"]), close])
                n_price += 1
                pdates.append(ds)

    # 原始样本：直接复制 git 里保留的日文件
    raw = []
    for p in _raw_days(rroot):
        shutil.copy2(p, dest / "raw" / p.name)
        raw.append({"date": p.name[:10], "file": f"raw/{p.name}", "items": _count(p), "bytes": p.stat().st_size})
    raw.sort(key=lambda x: x["date"], reverse=True)

    dates = sorted({r[0] for r in rows})
    manifest = {
        "region": region, "generated_at": bj_now().isoformat(timespec="seconds"),
        "history": {"file": "history.csv", "first": dates[0] if dates else None,
                    "last": dates[-1] if dates else None, "days": len(dates), "rows": len(rows),
                    "fields": HIST_FIELDS},
        "history_bf": {"file": "history_bf.csv", "first": bf_dates[0] if bf_dates else None,
                       "last": bf_dates[-1] if bf_dates else None, "days": len(bf_dates), "rows": len(bf_rows),
                       "progress": {k: v for k, v in read_json(root / "site" / "data" / cfg["out"], {}).get("backfill", {}).items()
                                    if k in ("pct", "target_days", "first", "updated")}},
        "prices": {"file": "prices.csv", "tickers": len(tick), "rows": n_price, "fields": PRICE_FIELDS,
                   "first": min(pdates) if pdates else None, "last": max(pdates) if pdates else None},
        "raw": raw, "raw_retention_days": int(cfg.get("retention_days", 120)),
        "themes": sorted(themes.values(), key=lambda t: (not t["active"], -t["days_with_data"], -t.get("bf_days", 0), t["id"])),
        "repo": repo,
        "archive_url": f"https://github.com/{repo}/releases/tag/{ARCHIVE_TAG}" if repo else None,
        "zip_url": f"https://github.com/{repo}/archive/refs/heads/main.zip" if repo else None,
    }
    write_json(dest / "manifest.json", manifest)
    return manifest


def _add_bytes(tar: tarfile.TarFile, name: str, data: bytes):
    ti = tarfile.TarInfo(name)
    ti.size = len(data)
    ti.mtime = int(bj_now().timestamp())
    tar.addfile(ti, io.BytesIO(data))


def archive_month(month: str, out: Path, root: Path = ROOT) -> Path | None:
    """打包某月：<region>/raw/<日期>.jsonl.gz 与 <region>/daily.csv（该月部分）。没有数据时返回 None。"""
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"hypemeter-{month}.tar"
    n = 0
    with tarfile.open(path, "w") as tar:
        for region in REGIONS:
            rroot = _rroot(load_region(region, root))
            for p in _raw_days(rroot):
                if p.name.startswith(month):
                    tar.add(p, arcname=f"{region}/raw/{p.name}")
                    n += 1
            for fn in ("daily.csv", "daily_bf.csv"):
                src = rroot / "data" / fn
                if not src.exists():
                    continue
                with open(src, encoding="utf-8") as f:
                    lines = f.read().splitlines()
                keep = [lines[0]] + [ln for ln in lines[1:] if ln.startswith(month)]
                if len(keep) > 1:
                    _add_bytes(tar, f"{region}/{fn}", ("\n".join(keep) + "\n").encode("utf-8"))
                    n += 1
    if not n:
        path.unlink()
        return None
    return path


def months_to_archive(today: date):
    ms = [today.strftime("%Y-%m")]
    if today.day <= 3:
        ms.append((today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m"))
    return ms


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="页面导出目录，如 site/data/export")
    ap.add_argument("--archive", help="月度存档输出目录")
    ap.add_argument("--month", help="存档月份 YYYY-MM，默认本月（月初另含上月）")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    a = ap.parse_args()
    root = Path(a.root)
    if a.out:
        for r in REGIONS:
            try:
                m = export_region(r, Path(a.out), root, a.repo)
                print(f"[{r}] history {m['history']['rows']} rows, prices {m['prices']['rows']} rows, "
                      f"raw {len(m['raw'])} days")
            except Exception as e:  # 单个地区失败不影响其他地区
                print(f"::warning::[{r}] export failed: {e}")
    if a.archive:
        for month in ([a.month] if a.month else months_to_archive(bj_now().date())):
            p = archive_month(month, Path(a.archive), root)
            print(p or f"{month}: no data")


if __name__ == "__main__":
    main()
