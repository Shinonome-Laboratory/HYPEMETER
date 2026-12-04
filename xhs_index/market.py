"""映射标的的日线行情，缓存到 data/prices/<secid>.csv。

数据源按顺序尝试：
1. Yahoo Finance 图表接口（对海外服务器稳定；A 股 .SS/.SZ、港股 .HK、美股、欧股、COMEX/NYMEX 期货）
2. 东方财富 K 线接口（备用；部分时段会拒绝 GitHub 机房的请求）
secid 写法：
- 东财代码：1.600519（沪）0.000858（深）116.09992（港）105.LI / 106.NIO（美）
- 只在 Yahoo 上有的：yf.MC.PA、yf.GC=F
同一标的只用一个来源的复权口径：换来源时整段重拉，不与旧缓存拼接。
"""
import csv
import json
import logging
import random
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

from .sources import UA

log = logging.getLogger("xhs.market")
EM_HOSTS = ["push2his.eastmoney.com", "33.push2his.eastmoney.com", "63.push2his.eastmoney.com",
            "91.push2his.eastmoney.com"]
YF_HOSTS = ["query1.finance.yahoo.com", "query2.finance.yahoo.com"]
_S = requests.Session()
_S.headers.update({"User-Agent": UA, "Accept": "application/json,*/*"})


# ---------- 代码换算 ----------

def yahoo_symbol(secid: str):
    """东财 secid → Yahoo 代码；换算不了返回 None。"""
    if secid.startswith("yf."):
        return secid[3:]
    mkt, _, code = secid.partition(".")
    if mkt == "1" and code.isdigit():
        return f"{code}.SS"
    if mkt == "0" and code.isdigit():
        return None if code.startswith(("8", "4", "92")) else f"{code}.SZ"  # 北交所 Yahoo 不支持
    if mkt == "116" and code.isdigit():
        return f"{int(code):04d}.HK"
    if mkt in ("105", "106", "107"):
        return code.replace(".", "-")
    return None


def is_eastmoney(secid: str) -> bool:
    return not secid.startswith("yf.")


# ---------- 解析 ----------

def parse_kline(j):
    kl = ((j or {}).get("data") or {}).get("klines") or []
    out = []
    for line in kl:
        p = line.split(",")
        try:
            out.append((p[0], float(p[2])))
        except (IndexError, ValueError):
            continue
    return out


def parse_yahoo(j):
    res = (((j or {}).get("chart") or {}).get("result") or [None])[0]
    if not res:
        err = ((j or {}).get("chart") or {}).get("error")
        raise RuntimeError(f"yahoo: {err}")
    ts = res.get("timestamp") or []
    off = (res.get("meta") or {}).get("gmtoffset") or 0
    ind = res.get("indicators") or {}
    adj = ((ind.get("adjclose") or [{}])[0] or {}).get("adjclose")
    close = ((ind.get("quote") or [{}])[0] or {}).get("close")
    vals = adj or close or []
    out = {}
    for t, v in zip(ts, vals):
        if v is None:
            continue
        d = datetime.fromtimestamp(t + off, tz=timezone.utc).date().isoformat()
        out[d] = round(float(v), 4)
    return sorted(out.items())


# ---------- 抓取 ----------

def _get_json(urls, params, attempts=2, referer=None):
    last = None
    headers = {"Referer": referer} if referer else {}
    for i in range(attempts * len(urls)):
        try:
            r = _S.get(urls[i % len(urls)], params=params, timeout=(5, 12), headers=headers)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.8 * (i + 1) + random.random())
    raise last


def fetch_yahoo(sym: str, beg: date):
    p1 = int(datetime(beg.year, beg.month, beg.day, tzinfo=timezone.utc).timestamp())
    j = _get_json([f"https://{h}/v8/finance/chart/{sym}" for h in YF_HOSTS],
                  {"period1": p1, "period2": int(time.time()) + 86400, "interval": "1d",
                   "events": "history", "includeAdjustedClose": "true"})
    return parse_yahoo(j)


def fetch_kline(secid: str, beg: date):
    j = _get_json([f"https://{h}/api/qt/stock/kline/get" for h in EM_HOSTS],
                  {"secid": secid, "fields1": "f1,f2,f3,f4,f5,f6", "fields2": "f51,f52,f53,f54,f55,f56,f57",
                   "klt": 101, "fqt": 1, "beg": beg.strftime("%Y%m%d"), "end": "20500101"},
                  attempts=1, referer="https://quote.eastmoney.com/")
    return parse_kline(j)


def sources_for(secid: str):
    out = []
    sym = yahoo_symbol(secid)
    if sym:
        out.append(("yf", lambda beg, s=sym: fetch_yahoo(s, beg)))
    if is_eastmoney(secid):
        out.append(("em", lambda beg, s=secid: fetch_kline(s, beg)))
    return out


# ---------- 缓存 ----------

def _path(root: Path, secid: str) -> Path:
    return root / "data" / "prices" / f"{secid.replace('.', '_')}.csv"


def load_prices(root: Path, secid: str):
    p = _path(root, secid)
    if not p.exists():
        return []
    with open(p, encoding="utf-8") as f:
        return [(r[0], float(r[1])) for r in csv.reader(f) if r and r[0] != "date"]


def save_prices(root: Path, secid: str, rows):
    p = _path(root, secid)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "close"])
        w.writerows(rows)


def _meta_path(root: Path) -> Path:
    return root / "data" / "prices" / "_fetched.json"


def _load_meta(root: Path):
    try:
        raw = json.loads(_meta_path(root).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    # 兼容旧格式 {secid: 时间戳}（旧缓存都来自东财）
    return {k: (v if isinstance(v, dict) else {"t": v, "src": "em"}) for k, v in raw.items()}


def update_all(cfg, root: Path, today: date, history_days=800, budget_s=300, fresh_hours=6):
    """增量更新所有映射标的的日线。返回 ({secid: [(date, close)]}, {secid: error})。
    6 小时内更新过的直接用缓存；总耗时超过 budget_s 秒后剩下的也用缓存，下次再更新。"""
    prices, errors = {}, {}
    secids = sorted({tk["secid"] for t in cfg["themes"] for tk in t.get("tickers", [])})
    secids.sort(key=lambda s: not _path(root, s).exists())
    meta = _load_meta(root)
    t0 = time.time()
    for sid in secids:
        cur = load_prices(root, sid)
        m = meta.get(sid, {})
        if cur and time.time() - m.get("t", 0) < fresh_hours * 3600:
            prices[sid] = cur
            continue
        if time.time() - t0 > budget_s:
            errors[sid] = "本次超时跳过，下次运行再更新"
            prices[sid] = cur
            continue
        srcs = sources_for(sid)
        errs = [] if srcs else ["没有可用的数据源，检查 secid"]
        for src, fn in srcs:
            same = bool(cur) and m.get("src") == src
            beg = date.fromisoformat(cur[-1][0]) - timedelta(days=10) if same else today - timedelta(days=history_days)
            try:
                new = fn(beg)
                if not new:
                    raise RuntimeError("返回 0 行")
                if same:
                    merged = dict(cur)
                    merged.update(dict(new))
                    cur = sorted(merged.items())
                else:
                    cur = new  # 换来源：整段替换，避免不同复权口径拼接
                save_prices(root, sid, cur)
                meta[sid] = {"t": time.time(), "src": src}
                errs = []
                break
            except Exception as e:  # noqa: BLE001
                errs.append(f"{src}: {type(e).__name__}: {e}"[:120])
        if errs:
            errors[sid] = " | ".join(errs)[:200]
            log.warning("price %s failed: %s", sid, errors[sid])
        prices[sid] = cur
        log.info("price %-12s %4d rows  src=%s  t=%.0fs", sid, len(cur), meta.get(sid, {}).get("src"), time.time() - t0)
        time.sleep(0.3 + random.random() * 0.3)
    _meta_path(root).parent.mkdir(parents=True, exist_ok=True)
    _meta_path(root).write_text(json.dumps(meta), encoding="utf-8")
    return prices, errors
