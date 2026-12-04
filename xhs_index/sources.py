"""四个公开数据源的抓取与解析。

接口均为网页端公开接口（非官方 API），格式可能变化，所以：
- 每个源有备用接口；
- 解析器按字段名递归查找，不依赖固定嵌套层级；
- 单个源失败不影响其他源，状态写进 runs.json 与页面。
设置环境变量 XHS_FIXTURES=<目录> 时，从本地文件读取原始响应（用于测试）。
"""
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import requests

from .util import BJ

log = logging.getLogger("xhs.sources")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

SOURCE_NAMES = {
    "baidu": "百度热搜",
    "toutiao": "头条热榜",
    "bilibili": "B 站热搜",
    "eastmoney": "东财 7×24",
    "manual": "手动样本",
}


def _get(url, referer=None, timeout=15, retries=2, params=None):
    headers = {"User-Agent": UA, "Accept": "application/json, text/plain, */*",
               "Accept-Language": "zh-CN,zh;q=0.9"}
    if referer:
        headers["Referer"] = referer
    last = None
    for i in range(retries + 1):
        try:
            r = requests.get(url, headers=headers, timeout=timeout, params=params)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise last


def walk(obj, keys):
    """按出现顺序产出包含任一 keys（非空字符串）的字典；命中后不再深入其子节点。"""
    if isinstance(obj, dict):
        if any(isinstance(obj.get(k), str) and obj[k].strip() for k in keys):
            yield obj
            return
        for v in obj.values():
            yield from walk(v, keys)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v, keys)


def _num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _items(src, rows, limit, ranked=True):
    out, seen = [], set()
    for r in rows:
        t = re.sub(r"\s+", " ", (r.get("title") or "")).strip()
        if not t or t in seen:
            continue
        seen.add(t)
        out.append({"src": src, "title": t, "desc": (r.get("desc") or "").strip()[:300],
                    "url": r.get("url") or "", "heat": r.get("heat"),
                    "rank": len(out) + 1 if ranked else None, "ts": r.get("ts")})
        if len(out) >= limit:
            break
    return out


# ---------- 解析器（纯函数，可测试） ----------

def parse_baidu(j):
    rows = []
    for o in walk(j.get("data", j) if isinstance(j, dict) else j, ["word"]):
        w = o["word"].strip()
        rows.append({"title": w, "desc": o.get("desc", ""),
                     "url": o.get("url") or o.get("rawUrl") or f"https://www.baidu.com/s?wd={quote(w)}",
                     "heat": _num(o.get("hotScore"))})
    return _items("baidu", rows, 50)


def parse_baidu_html(html):
    m = re.search(r"<!--s-data:(.*?)-->", html, re.S)
    return parse_baidu(json.loads(m.group(1))) if m else []


def parse_toutiao(j):
    data = j.get("data", j) if isinstance(j, dict) else j
    rows = [{"title": o["Title"], "url": o.get("Url", ""), "heat": _num(o.get("HotValue"))}
            for o in walk(data, ["Title"])]
    return _items("toutiao", rows, 50)


def parse_bili_search(j):
    if isinstance(j, dict) and j.get("code") not in (0, None):
        raise RuntimeError(f"bilibili code={j.get('code')} {j.get('message', '')}")
    rows = []
    for o in walk(j.get("data", j) if "data" in j else j.get("list", j), ["show_name", "keyword"]):
        t = (o.get("show_name") or o.get("keyword") or "").strip()
        rows.append({"title": t, "url": f"https://search.bilibili.com/all?keyword={quote(o.get('keyword') or t)}",
                     "heat": _num(o.get("heat_score"))})
    return _items("bilibili", rows, 50)


def parse_bili_popular(j):
    if isinstance(j, dict) and j.get("code") not in (0, None):
        raise RuntimeError(f"bilibili popular code={j.get('code')}")
    lst = (j.get("data") or {}).get("list") or []
    rows = [{"title": o.get("title", ""), "desc": o.get("desc", ""),
             "url": o.get("short_link_v2") or (f"https://www.bilibili.com/video/{o['bvid']}" if o.get("bvid") else ""),
             "heat": _num((o.get("stat") or {}).get("view"))} for o in lst]
    return _items("bilibili", rows, 50, ranked=True)


def _em_desc(title, summary):
    s = re.sub(r"^【[^】]*】", "", summary or "").strip()
    return "" if s == title else s


def parse_em_fast(j):
    lst = ((j or {}).get("data") or {}).get("fastNewsList") or []
    rows = [{"title": o.get("title", ""), "desc": _em_desc(o.get("title", ""), o.get("summary")),
             "url": f"https://finance.eastmoney.com/a/{o['code']}.html" if o.get("code") else "",
             "ts": o.get("showTime")} for o in lst]
    sort_end = ((j or {}).get("data") or {}).get("sortEnd") or (lst[-1].get("realSort") if lst else None)
    return rows, sort_end


def parse_em_old(text):
    j = json.loads(text[text.index("{"):text.rindex("}") + 1])
    return [{"title": o.get("title", ""), "desc": _em_desc(o.get("title", ""), o.get("digest")),
             "url": o.get("url_w") or o.get("url_unique") or "", "ts": o.get("showtime")}
            for o in j.get("LivesList") or []]


# ---------- 抓取 ----------

def fetch_baidu(cfg):
    try:
        r = _get("https://top.baidu.com/api/board", referer="https://top.baidu.com/",
                 params={"platform": "wise", "tab": "realtime"})
        items = parse_baidu(r.json())
        if items:
            return items
    except Exception as e:  # noqa: BLE001
        log.warning("baidu api failed: %s", e)
    r = _get("https://top.baidu.com/board?tab=realtime", referer="https://top.baidu.com/")
    return parse_baidu_html(r.text)


def fetch_toutiao(cfg):
    r = _get("https://www.toutiao.com/hot-event/hot-board/", referer="https://www.toutiao.com/",
             params={"origin": "toutiao_pc"})
    return parse_toutiao(r.json())


def fetch_bilibili(cfg):
    items, err = [], None
    for url, params in (("https://api.bilibili.com/x/web-interface/search/square", {"limit": 50}),
                        ("https://s.search.bilibili.com/main/hotword", {"limit": 50})):
        try:
            items = parse_bili_search(_get(url, referer="https://www.bilibili.com/", params=params).json())
            if items:
                break
        except Exception as e:  # noqa: BLE001
            err = e
            log.warning("bilibili search failed: %s", e)
    if cfg["sources"].get("bilibili_popular"):
        try:
            pop = parse_bili_popular(_get("https://api.bilibili.com/x/web-interface/popular",
                                          referer="https://www.bilibili.com/", params={"ps": 50, "pn": 1}).json())
            seen = {i["title"] for i in items}
            items += [p for p in pop if p["title"] not in seen]
        except Exception as e:  # noqa: BLE001
            log.warning("bilibili popular failed: %s", e)
    if not items and err:
        raise err
    return items


def fetch_eastmoney(cfg):
    limit = int(cfg["sources"].get("eastmoney_limit", 400))
    rows, sort_end = [], ""
    try:
        while len(rows) < limit:
            r = _get("https://np-weblist.eastmoney.com/comm/web/getFastNewsList",
                     referer="https://kuaixun.eastmoney.com/",
                     params={"client": "web", "biz": "web_724", "fastColumn": "102", "sortEnd": sort_end,
                             "pageSize": 200, "req_trace": str(int(time.time() * 1000))})
            page, sort_end = parse_em_fast(r.json())
            if not page:
                break
            rows += page
            if not sort_end:
                break
    except Exception as e:  # noqa: BLE001
        log.warning("eastmoney fast api failed: %s", e)
    if not rows:
        for p in range(1, limit // 50 + 1):
            r = _get(f"https://newsapi.eastmoney.com/kuaixun/v1/getlist_102_ajaxResult_50_{p}_.html",
                     referer="https://kuaixun.eastmoney.com/")
            page = parse_em_old(r.text)
            if not page:
                break
            rows += page
    return _items("eastmoney", rows, limit, ranked=False)


def load_manual(root: Path):
    rows = []
    for p in sorted((root / "data" / "manual").glob("*.txt")):
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                url = line if line.startswith("http") else ""
                rows.append({"title": line, "url": url})
    return _items("manual", rows, 500, ranked=False)


FETCHERS = {"baidu": fetch_baidu, "toutiao": fetch_toutiao,
            "bilibili": fetch_bilibili, "eastmoney": fetch_eastmoney}


def _from_fixtures(src, d: Path, cfg):
    def rd(name):
        return (d / name).read_text(encoding="utf-8")
    if src == "baidu":
        return parse_baidu(json.loads(rd("baidu.json")))
    if src == "toutiao":
        return parse_toutiao(json.loads(rd("toutiao.json")))
    if src == "bilibili":
        items = parse_bili_search(json.loads(rd("bilibili_search.json")))
        if cfg["sources"].get("bilibili_popular") and (d / "bilibili_popular.json").exists():
            seen = {i["title"] for i in items}
            items += [p for p in parse_bili_popular(json.loads(rd("bilibili_popular.json"))) if p["title"] not in seen]
        return items
    if src == "eastmoney":
        rows, _ = parse_em_fast(json.loads(rd("eastmoney.json")))
        return _items("eastmoney", rows, 400, ranked=False)
    return []


def fetch_all(cfg, root: Path):
    now = datetime.now(BJ).isoformat(timespec="seconds")
    fx = os.environ.get("XHS_FIXTURES")
    items, status = [], []
    for src, fn in FETCHERS.items():
        if not cfg["sources"].get(src, True):
            continue
        t0 = time.time()
        try:
            got = _from_fixtures(src, Path(fx), cfg) if fx else fn(cfg)
            for it in got:
                it["ts"] = it.get("ts") or now
            items += got
            status.append({"id": src, "name": SOURCE_NAMES[src], "count": len(got),
                           "ok": len(got) > 0, "error": None if got else "返回 0 条",
                           "secs": round(time.time() - t0, 1)})
        except Exception as e:  # noqa: BLE001
            log.error("%s failed: %s", src, e)
            status.append({"id": src, "name": SOURCE_NAMES[src], "count": 0, "ok": False,
                           "error": f"{type(e).__name__}: {e}"[:200], "secs": round(time.time() - t0, 1)})
    manual = load_manual(root)
    for it in manual:
        it["ts"] = now
    items += manual
    if manual:
        status.append({"id": "manual", "name": SOURCE_NAMES["manual"], "count": len(manual),
                       "ok": True, "error": None, "secs": 0})
    return items, status
