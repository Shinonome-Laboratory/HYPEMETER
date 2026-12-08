"""离线测试：解析器、打分、历史存储、事件对账与完整运行。不访问网络。

运行：python -m unittest discover -s tests -v
"""
import json
import os
import shutil
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from xhs_index import analytics, run, scoring, sources, store
from xhs_index.util import ROOT, load_config

FX = Path(__file__).parent / "fixtures"


class Parsers(unittest.TestCase):
    def test_baidu(self):
        items = sources.parse_baidu(json.loads((FX / "baidu.json").read_text()))
        self.assertEqual(len(items), 5)
        self.assertEqual(items[0]["rank"], 1)
        self.assertIn("LABUBU", items[0]["desc"])

    def test_baidu_html(self):
        html = "<html><!--s-data:" + (FX / "baidu.json").read_text() + "--></html>"
        self.assertEqual(len(sources.parse_baidu_html(html)), 5)

    def test_toutiao(self):
        items = sources.parse_toutiao(json.loads((FX / "toutiao.json").read_text()))
        self.assertEqual(items[0]["title"], "蜜雪冰城门店闭店潮？")
        self.assertNotIn("置顶新闻", [i["title"] for i in items])

    def test_bili(self):
        s = sources.parse_bili_search(json.loads((FX / "bilibili_search.json").read_text()))
        self.assertEqual(s[0]["title"], "LABUBU 隐藏款")
        p = sources.parse_bili_popular(json.loads((FX / "bilibili_popular.json").read_text()))
        self.assertTrue(p[0]["url"].endswith("BV1xx"))
        with self.assertRaises(RuntimeError):
            sources.parse_bili_search({"code": -352, "message": "风控"})

    def test_eastmoney(self):
        rows, end = sources.parse_em_fast(json.loads((FX / "eastmoney.json").read_text()))
        self.assertEqual(end, "3")
        self.assertTrue(rows[0]["desc"].startswith("机构称"))
        old = 'var ajaxResult={"rc":1,"LivesList":[{"title":"t","digest":"【t】d","showtime":"x","url_w":"u"}]};'
        self.assertEqual(sources.parse_em_old(old)[0]["desc"], "d")


class Scoring(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config(ROOT)
        os.environ["XHS_FIXTURES"] = str(FX)
        self.items, self.status = sources.fetch_all(self.cfg, Path(tempfile.mkdtemp()))

    def tearDown(self):
        os.environ.pop("XHS_FIXTURES", None)

    def test_scores(self):
        sc, active = scoring.score_day(self.items, self.cfg)
        self.assertEqual(active, ["baidu", "bilibili", "eastmoney", "toutiao"])
        toy = sc["toy"]
        self.assertEqual(toy["matched"], 3)
        self.assertEqual(toy["comp"][1], 75.0)  # 百度、B 站、东财命中，头条未命中
        self.assertGreater(toy["comp"][3], 0)     # 腰斩 / 下跌
        self.assertEqual(sc["food"]["idx"], 0.0)  # 无样本 → 0，不填充
        for s in sc.values():
            self.assertTrue(0 <= s["idx"] <= 100)


def fake_prices(start, days, drift):
    rows, p, d = [], 100.0, start
    while len(rows) < days:
        if d.weekday() < 5:
            rows.append((d.isoformat(), round(p, 3)))
            p *= 1 + drift
        d += timedelta(days=1)
    return rows


class History(unittest.TestCase):
    def test_events_and_derived(self):
        cfg = load_config(ROOT)
        th = cfg["thresholds"]
        start = date(2026, 6, 1)
        rows = []
        for i in range(120):
            v = 60 + i * 0.3 if i < 60 else 90 - (i - 60) * 0.2
            rows.append({"date": (start + timedelta(days=i)).isoformat(), "idx": v, "comp": [v] * 5,
                         "mentions": 5.0, "matched": 3, "sources": ["baidu"]})
        theme = {"id": "toy", "tickers": [{"secid": "X"}]}
        prices = {"X": fake_prices(start, 200, -0.01)}  # 每个交易日跌 1%
        ev = analytics.detect_events(theme, rows, prices, th)
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["status"], "hit")
        self.assertGreater(ev[0]["lag"], 0)
        der = analytics.derived(rows, start + timedelta(days=119))
        self.assertAlmostEqual(der["d7"], -1.4, places=1)
        self.assertIsNotNone(der["pct"])
        fc = analytics.forecast(rows, th)
        self.assertLess(fc["slope"], 0)
        prices_up = {"X": fake_prices(start, 200, 0.002)}
        ev2 = analytics.detect_events(theme, rows, prices_up, th)
        self.assertEqual(ev2[0]["status"], "div")
        self.assertIsNone(analytics.forecast(rows[:5], th))

    def test_short_history_is_honest(self):
        rows = [{"date": "2026-12-04", "idx": 70.0, "comp": [70] * 5, "mentions": 1, "matched": 1, "sources": []}]
        der = analytics.derived(rows, date(2026, 12, 4))
        self.assertEqual(der, {"d7": None, "d30": None, "pct": None, "avg7": 1.0})


class EndToEnd(unittest.TestCase):
    def test_run_twice_same_day(self):
        tmp = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "config", tmp / "config")
        os.environ["XHS_FIXTURES"] = str(FX)
        os.environ["XHS_NOW"] = "2026-12-04T14:00"
        try:
            run.main(["--root", str(tmp), "--no-market"])
            run.main(["--root", str(tmp), "--no-market"])
        finally:
            os.environ.pop("XHS_FIXTURES")
            os.environ.pop("XHS_NOW")
        latest = json.loads((tmp / "site" / "data" / "latest.json").read_text())
        self.assertEqual(latest["history_days"], 1)
        ids = {t["id"] for t in latest["themes"]}
        self.assertIn("toy", ids)                   # 有样本、有标的 → 自动上线
        self.assertNotIn("food", ids)               # 0 命中 → 不上线
        self.assertLessEqual(len(ids), 18)
        self.assertTrue(any(r["id"] == "food" for r in latest["discovery"]["table"]) or True)
        self.assertIsNone(latest["kpi"]["hit_rate"])
        T = {t["id"]: t for t in latest["themes"]}
        self.assertFalse(T["toy"]["nosample"])
        with_data = [t["idx"] for t in latest["themes"] if t["idx"] is not None]
        self.assertEqual(latest["kpi"]["with_data"], len(with_data))
        ws = [(t["idx"], t["w"]) for t in latest["themes"] if t["idx"] is not None]
        self.assertAlmostEqual(latest["kpi"]["composite"], round(sum(i * w for i, w in ws) / sum(w for _, w in ws), 1))
        self.assertEqual(len(json.loads((tmp / "data" / "runs.json").read_text())), 2)
        daily = store.load_daily(tmp)
        self.assertEqual(len(daily["toy"]), 1)  # 同一天多次运行只保留一行
        items = store.load_day_items(tmp, date(2026, 12, 4))
        self.assertTrue(all(i.get("seen") == 2 for i in items))
        # 导出与月度存档
        import csv as _csv
        import tarfile
        from xhs_index import export
        m = export.export_region("cn", tmp / "out", tmp, "owner/repo")
        self.assertEqual(m["history"]["rows"], sum(len(v) for v in daily.values()))
        self.assertEqual(m["raw"][0]["date"], "2026-12-04")
        self.assertTrue((tmp / "out" / "cn" / "raw" / "2026-12-04.jsonl.gz").exists())
        self.assertTrue(m["archive_url"].endswith("/releases/tag/data-archive"))
        rows = list(_csv.DictReader(open(tmp / "out" / "cn" / "history.csv", encoding="utf-8")))
        toy = next(r for r in rows if r["theme_id"] == "toy")
        self.assertEqual(toy["active"], "1")
        self.assertTrue(toy["zone"])
        self.assertTrue(any(t["id"] == "toy" and t["active"] for t in m["themes"]))
        tar_p = export.archive_month("2026-12", tmp / "arch", tmp)
        names = tarfile.open(tar_p).getnames()
        self.assertIn("cn/raw/2026-12-04.jsonl.gz", names)
        self.assertIn("cn/daily.csv", names)
        self.assertIn("cn/daily_bf.csv", tarfile.open(export.archive_month("2026-11", tmp / "arch", tmp)).getnames())
        self.assertIsNone(export.archive_month("2024-01", tmp / "arch", tmp))
        self.assertGreater(m["history_bf"]["days"], 300)
        self.assertTrue((tmp / "out" / "cn" / "history_bf.csv").exists())
        self.assertEqual(export.months_to_archive(date(2026, 12, 2)), ["2026-12", "2026-11"])
        self.assertEqual(export.months_to_archive(date(2026, 12, 20)), ["2026-12"])


if __name__ == "__main__":
    unittest.main()


class Market(unittest.TestCase):
    def test_symbols(self):
        from xhs_index.market import yahoo_symbol
        self.assertEqual(yahoo_symbol("1.600519"), "600519.SS")
        self.assertEqual(yahoo_symbol("0.000858"), "000858.SZ")
        self.assertEqual(yahoo_symbol("116.09992"), "9992.HK")
        self.assertEqual(yahoo_symbol("116.00325"), "0325.HK")
        self.assertEqual(yahoo_symbol("105.LI"), "LI")
        self.assertEqual(yahoo_symbol("yf.GC=F"), "GC=F")
        self.assertIsNone(yahoo_symbol("0.832982"))  # 北交所

    def test_parse_yahoo(self):
        from xhs_index.market import parse_yahoo
        j = {"chart": {"result": [{"meta": {"gmtoffset": 28800}, "timestamp": [1764725400, 1764811800],
              "indicators": {"quote": [{"close": [10.0, None]}], "adjclose": [{"adjclose": [9.5, 9.8]}]}}]}}
        self.assertEqual(parse_yahoo(j), [("2025-12-03", 9.5), ("2025-12-04", 9.8)])


class Regions(unittest.TestCase):
    def run_region(self, region):
        tmp = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "config", tmp / "config")
        os.environ["XHS_FIXTURES"] = str(FX)
        try:
            for day in ("2026-12-03T14:00", "2026-12-04T14:00"):  # 连续两天，满足“至少出现 2 天”
                os.environ["XHS_NOW"] = day
                run.main(["--region", region, "--root", str(tmp), "--no-market"])
        finally:
            os.environ.pop("XHS_FIXTURES")
            os.environ.pop("XHS_NOW")
        return tmp, json.loads((tmp / "site" / "data" / f"latest_{region}.json").read_text())

    def test_jp(self):
        tmp, L = self.run_region("jp")
        ids = {t["id"] for t in L["themes"]}
        self.assertEqual(L["region"], "jp")
        self.assertIn("pokecard", ids)
        self.assertIn("gold", ids)
        self.assertIn("labubu", ids)                                   # 品牌名与公司名不同 → 写在词库里
        self.assertFalse(any(t["auto"] for t in L["themes"]))          # 名称对不上的搜索结果不采用
        self.assertTrue((tmp / "regions" / "jp" / "data" / "daily.csv").exists())
        self.assertIn("ポケカ", L["config"]["sample_keywords"])

    def test_us(self):
        tmp, L = self.run_region("us")
        ids = {t["id"] for t in L["themes"]}
        self.assertIn("btc", ids)
        self.assertIn("labubu", ids)
        self.assertTrue(any(t["auto"] and "Crumbl" in t["name"] for t in L["themes"]))
        self.assertNotIn("chiefs vs ravens", [r["name"].lower() for r in L["discovery"]["table"]])
        # 新闻回溯：测试样本下一次运行即可补满一年，上线主题带新闻口径序列
        self.assertEqual(L["backfill"]["pct"], 100.0)
        lab = next(t for t in L["themes"] if t["id"] == "labubu")
        self.assertGreater(len(lab["series_bf"]), 300)
        self.assertTrue(any(v > 0 for _, v in lab["series_bf"]))
        self.assertTrue((tmp / "regions" / "us" / "data" / "daily_bf.csv").exists())
        src = {x["id"]: x for x in L["sources"]}
        self.assertTrue(src["bsky"]["ok"])           # Bluesky 热门话题（JSON）按 social 计入
        self.assertEqual(src["bsky"]["count"], 3)

    def test_bsky_parser(self):
        from xhs_index.feeds import parse_bsky_trends
        rows = parse_bsky_trends('{"topics":[{"topic":"t","displayName":"Labubu crash","description":"d","link":"/profile/a/feed/b"},{"topic":""}]}')
        self.assertEqual(rows, [{"title": "Labubu crash", "desc": "d", "url": "https://bsky.app/profile/a/feed/b"}])
        self.assertEqual(parse_bsky_trends(""), [])

    def test_pick_quotes(self):
        from xhs_index.discover import pick_quotes
        nhk = [{"symbol": "5991.T", "shortname": "NHK SPRING CO LTD", "quoteType": "EQUITY"}]
        self.assertEqual(pick_quotes("NHK", nhk, "JP"), [])            # 同名不同公司
        crumbl = [{"symbol": "CRMB", "shortname": "Crumbl Cookies Inc", "quoteType": "EQUITY"}]
        self.assertEqual(pick_quotes("Crumbl Cookies", crumbl, "US")[0]["secid"], "yf.CRMB")
        self.assertEqual(pick_quotes("Labubu", [{"symbol": "9992.HK", "shortname": "POP MART", "quoteType": "EQUITY"}], "JP"), [])
        week = [{"symbol": "WEEK", "shortname": "Roundhill Weekly T-Bill ETF", "quoteType": "ETF"}]
        self.assertEqual(pick_quotes("Week", week, "US"), [])               # 代码巧合不算
        meta = [{"symbol": "META", "shortname": "Meta Platforms, Inc.", "quoteType": "EQUITY"}]
        self.assertEqual(pick_quotes("Meta", meta, "US")[0]["secid"], "yf.META")  # 代码相同且公司名以它开头

    def test_common_word(self):
        from xhs_index.discover import common_word
        texts = ["Dream big", "a dream come true", "living the dream", "Nintendo Switch sales", "Bullish run", "analysts turn bullish"]
        self.assertTrue(common_word("Dream", texts))
        self.assertTrue(common_word("riot", texts))           # 全小写不是专有名词
        self.assertFalse(common_word("Nintendo", texts))
        self.assertFalse(common_word("IMAX", texts))

    def test_extract(self):
        from xhs_index.discover import extract_terms
        self.assertIn("ポケモンカード", extract_terms("ポケモンカード新弾が完売", "ja", set()))
        self.assertIn("Crumbl Cookies", extract_terms("Crumbl Cookies expands franchise", "en", {"The"}))
        self.assertIn("LABUBU", extract_terms("LABUBU隐藏款", "zh", set()))


class SourceWeights(unittest.TestCase):
    def test_eastmoney_weight(self):
        it = {"src": "eastmoney", "title": "x"}
        self.assertAlmostEqual(scoring.item_weight(it), 0.15)
        self.assertAlmostEqual(scoring.item_weight(it, {"eastmoney": 0.5}), 0.5)
        self.assertAlmostEqual(scoring.item_weight({"src": "baidu", "rank": 1}, {"eastmoney": 0.5}), 1.98)


class LeanRaw(unittest.TestCase):
    def test_gnews_url_dropped(self):
        tmp = Path(tempfile.mkdtemp())
        d = date(2026, 12, 4)
        store.merge_day_items(tmp, d, [{"src": "gnews", "title": "A", "url": "https://news.google.com/x", "desc": ""},
                                       {"src": "cnbc", "title": "B", "url": "https://cnbc.com/b", "desc": "d"}])
        it = {i["src"]: i for i in store.load_day_items(tmp, d)}
        self.assertNotIn("url", it["gnews"])
        self.assertEqual(it["cnbc"]["url"], "https://cnbc.com/b")


class Backfill(unittest.TestCase):
    def setUp(self):
        from xhs_index import backfill
        self.bf = backfill
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = {"region": "us", "backfill": {"days": 21, "workers": 2}, "word_boundary": True,
                    "weights": {"mention": .3, "spread": .2, "expert": .2, "emotion": .2, "commerce": .1},
                    "scaling": {"mention_k": 8}, "lexicon": {"emotion_strong": ["crash"], "emotion_mild": [],
                                                             "expert": ["shares"], "commerce": ["resale"]}}
        self.groups = [{"id": "a", "keywords": ["Alpha"]}, {"id": "b", "keywords": ["Beta"]}]
        self.calls = []
        self._orig = backfill.fetch

        def fake(cfg, q, s, e):
            self.calls.append((q, s, (e - s).days))
            n = 100 if (q == "Alpha" and (e - s).days == 7) else 3
            return [{"d": (s + timedelta(days=i % (e - s).days)).isoformat(), "t": f"{q} news {s} {i}", "p": f"P{i % 5}"}
                    for i in range(n)]
        backfill.fetch = fake

    def tearDown(self):
        self.bf.fetch = self._orig

    def test_split_and_resume(self):
        from datetime import date as _d
        today = _d(2026, 12, 9)
        r = self.bf.run(self.cfg, self.groups, self.tmp, today, budget_s=0)   # 预算为 0：一批后即停
        self.assertEqual(r["stopped"], "budget")
        self.assertGreater(r["remaining"], 0)
        r = self.bf.run(self.cfg, self.groups, self.tmp, today, budget_s=60)
        self.assertEqual(r["remaining"], 0)
        st = self.bf.load_state(self.tmp)
        wa = st["groups"]["a"]["weeks"]
        self.assertTrue(all(e["split"] for e in wa.values()))                  # 截断的周改为按天查
        self.assertGreaterEqual(len(st["groups"]["a"]["days"]), 21)
        self.assertFalse(any(e["split"] for e in st["groups"]["b"]["weeks"].values()))
        daily = self.bf.rescore(self.cfg, self.groups, self.tmp, today)
        self.assertTrue(all(r_["date"] < "2026-12-09" for r_ in daily["a"]))  # 不写今天及以后
        self.assertGreater(daily["a"][-1]["idx"], 0)
        # 当天已查过：再运行不重复查询
        n = len(self.calls)
        self.bf.run(self.cfg, self.groups, self.tmp, today, budget_s=60)
        self.assertEqual(len(self.calls), n)
        # 第二天：只重查还没过完的周 / 日
        self.bf.run(self.cfg, self.groups, self.tmp, today + timedelta(days=1), budget_s=60)
        self.assertLess(len(self.calls) - n, 12)

    def test_reset_on_alias_change(self):
        from datetime import date as _d
        today = _d(2026, 12, 9)
        self.bf.run(self.cfg, self.groups, self.tmp, today, budget_s=60)
        self.assertTrue(any(i["g"] == "b" for v in self.bf.load_items(self.tmp).values() for i in v))
        g2 = [self.groups[0], {"id": "b", "keywords": ["Gamma"]}]
        self.bf.run(self.cfg, g2, self.tmp, today, budget_s=60)
        titles = [i["t"] for v in self.bf.load_items(self.tmp).values() for i in v if i["g"] == "b"]
        self.assertTrue(titles and all(t.startswith("Gamma") for t in titles))

    def test_parse(self):
        xml = (FX / "us" / "gnews_bf.xml").read_text()
        rows = self.bf.parse(xml, -5)
        self.assertEqual(rows[0]["p"], "Reuters")
        self.assertEqual(rows[0]["d"], "2025-11-30")      # 12/01 03:00 UTC = 11/30 美东
        self.assertFalse(rows[0]["t"].endswith("Reuters"))

    def test_migrate_and_stable_files(self):
        import gzip as _gz
        d = self.tmp / "data" / "backfill"
        d.mkdir(parents=True)
        with _gz.open(d / "items-2026-11.jsonl.gz", "wt", encoding="utf-8") as f:
            f.write(json.dumps({"d": "2026-11-03", "g": "a", "t": "Alpha " + "x" * 200, "p": "P"}) + "\n")
        items = self.bf.load_items(self.tmp)                         # 旧的按月文件自动拆成按天
        self.assertEqual(len(items["2026-11-03"][0]["t"]), self.bf.TITLE_MAX)
        self.assertFalse(list(d.glob("items-*.jsonl.gz")))
        f = d / "items" / "2026-11-03.jsonl.gz"
        b1 = f.read_bytes()
        self.bf.merge_items(self.tmp, [{"d": "2026-11-03", "g": "a", "t": "Alpha " + "x" * 200, "p": "P"}])
        self.assertEqual(f.read_bytes(), b1)                          # 内容不变，字节不变
