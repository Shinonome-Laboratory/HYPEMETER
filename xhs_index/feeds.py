"""日本 / 美国版的数据源：RSS（Google 热搜、新闻、财经媒体）、Google 新闻关键词搜索、Yahoo Finance 代码搜索。

全部是无需账号的公开订阅源。设置 XHS_FIXTURES=<目录> 时从 <目录>/<region>/ 读取本地文件（用于测试）。
"""
import html
import json
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import requests

from .sources import UA
from .util import BJ

log = logging.getLogger("xhs.feeds")
ROLE_W = {"news": 0.5, "finance": 0.5}
_S = requests.Session()
_S.headers.update({"User-Agent": UA, "Accept": "application/rss+xml,application/xml,text/xml,*/*"})


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def _clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(s or ""))).strip()


def parse_feed(text):
    """通用解析：RSS 2.0 / RSS 1.0(RDF) / Atom，以及 Google Trends 的 ht:news_item。"""
    root = ET.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
    out = []
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        title = desc = link = ""
        news = []
        for c in el:
            n = _local(c.tag)
            if n == "title":
                title = _clean(c.text)
            elif n in ("description", "summary") and not desc:
                desc = _clean(c.text)
            elif n == "link" and not link:
                link = (c.text or c.get("href") or "").strip()
            elif n == "news_item":
                for cc in c:
                    if _local(cc.tag) == "news_item_title" and cc.text:
                        news.append(_clean(cc.text))
        if title:
            out.append({"title": title, "desc": (" / ".join(news) or desc)[:300], "url": link})
    return out


def _strip_source(title):
    # Google 新闻标题形如 “标题 - 媒体名”
    return re.sub(r"\s[-–—]\s[^-–—]{1,40}$", "", title).strip()


def _get(url, timeout=(5, 15)):
    last = None
    for i in range(2):
        try:
            r = _S.get(url, timeout=timeout)
            r.raise_for_status()
            return r.text
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise last


def parse_bsky_trends(text):
    """Bluesky 公开接口 app.bsky.unspecced.getTrendingTopics：按热度排序的话题，每个带一句说明。"""
    data = json.loads(text) if text else {}
    out = []
    for t in data.get("topics") or []:
        title = (t.get("displayName") or t.get("topic") or "").strip()
        if not title:
            continue
        link = t.get("link") or ""
        out.append({"title": title, "desc": (t.get("description") or "").strip(),
                    "url": ("https://bsky.app" + link) if link.startswith("/") else link})
    return out


# sources 里 format 字段指定的非 RSS 解析器；不写 format 即按 RSS / Atom 解析
FORMATS = {"bsky_trends": parse_bsky_trends}


def _fixture(cfg, name):
    fx = os.environ.get("XHS_FIXTURES")
    if not fx:
        return None
    p = Path(fx) / cfg["region"] / name
    return p.read_text(encoding="utf-8") if p.exists() else ""


def fetch_region(cfg):
    now = datetime.now(BJ).isoformat(timespec="seconds")
    items, status = [], []
    for s in cfg["sources"]:
        t0 = time.time()
        try:
            fmt = s.get("format")
            text = _fixture(cfg, f"{s['id']}.{'json' if fmt else 'xml'}")
            if text is None:
                text = _get(s["url"])
            rows = (FORMATS[fmt](text) if fmt else parse_feed(text)) if text else []
            got, seen = [], set()
            for r in rows:
                t = _strip_source(r["title"]) if "news.google" in s.get("url", "") else r["title"]
                if not t or t in seen:
                    continue
                seen.add(t)
                rank = len(got) + 1
                w = 1.0 + max(0, 50 - rank) / 50 if s["role"] in ("trend", "social") else ROLE_W.get(s["role"], 0.5)
                got.append({"src": s["id"], "title": t, "desc": r["desc"], "url": r["url"], "rank": rank,
                            "w": round(w, 3), "role": s["role"], "ts": now})
                if len(got) >= 60:
                    break
            items += got
            status.append({"id": s["id"], "name": s["name"], "count": len(got), "ok": bool(got),
                           "error": None if got else "返回 0 条", "secs": round(time.time() - t0, 1)})
        except Exception as e:  # noqa: BLE001
            log.error("%s failed: %s", s["id"], e)
            status.append({"id": s["id"], "name": s["name"], "count": 0, "ok": False,
                           "error": f"{type(e).__name__}: {e}"[:200], "secs": round(time.time() - t0, 1)})
    return items, status


def gnews_search(cfg, group):
    """某个主题当天的 Google 新闻（when:1d）。返回 items，src=gnews，并记下 gid。"""
    g = cfg["google"]
    gs = cfg.get("gnews_search", {})
    aliases = group["keywords"][:4]
    q = " OR ".join(f'"{a}"' if " " in a else a for a in aliases) + " when:1d"
    text = _fixture(cfg, "gnews.xml")
    if text is None:
        text = _get(f"https://news.google.com/rss/search?q={quote(q)}&hl={g['hl']}&gl={g['gl']}&ceid={quote(g['ceid'])}")
    now = datetime.now(BJ).isoformat(timespec="seconds")
    out = []
    for r in (parse_feed(text) if text else [])[: int(gs.get("max_items", 60))]:
        out.append({"src": "gnews", "title": _strip_source(r["title"]), "desc": "", "url": r["url"], "rank": None,
                    "w": float(gs.get("weight", 0.2)), "role": "search", "gid": group["id"], "ts": now})
    return out


def yahoo_search(cfg, term):
    """Yahoo Finance 代码搜索，返回 quotes 列表。"""
    fx = _fixture(cfg, "yahoo.json")
    if fx is not None:
        return (json.loads(fx or "{}")).get(term, [])
    r = _S.get("https://query2.finance.yahoo.com/v1/finance/search",
               params={"q": term, "quotesCount": 8, "newsCount": 0, "listsCount": 0, "enableFuzzyQuery": "false"},
               headers={"Accept": "application/json"}, timeout=(5, 12))
    r.raise_for_status()
    return r.json().get("quotes") or []
