"""一次完整运行（按地区）：抓取 → 并入当天样本 → 发现新词 → 所有词库打分 → 选出监测主题 → 行情 → latest*.json

用法：
  python -m xhs_index.run --region cn   # 中国大陆（百度 / 头条 / B 站 / 东财），输出 site/data/latest.json
  python -m xhs_index.run --region jp   # 日本，输出 site/data/latest_jp.json
  python -m xhs_index.run --region us   # 美国，输出 site/data/latest_us.json
  加 --no-market 跳过行情更新；加 --rebuild 不抓取，只用保留的样本按当前配置重算
  加 --no-backfill 跳过新闻回溯的抓取（仍按已存条目重算新闻口径指数）；--backfill-budget 秒数 覆盖时间预算
"""
import argparse
import logging
import sys
from datetime import date
from pathlib import Path

from . import analytics, backfill, discover, feeds, market, scoring, sources, store
from .util import ROOT, bj_now, load_region, read_json, write_json

log = logging.getLogger("xhs")


def gnews_for_groups(cfg, groups, root, today):
    """日本 / 美国版：每个词库每天查一次 Google 新闻，补充当天的提及量。"""
    if not cfg.get("gnews_search", {}).get("enabled"):
        return []
    done_p = root / "data" / "gnews_done.json"
    done = read_json(done_p, {})
    ids = set(done.get(today.isoformat(), []))
    out, n = [], 0
    for g in groups:
        if g["id"] in ids:
            continue
        try:
            out += feeds.gnews_search(cfg, g)
            ids.add(g["id"])
            n += 1
        except Exception as e:  # noqa: BLE001
            log.warning("gnews %s failed: %s", g["id"], e)
    write_json(done_p, {today.isoformat(): sorted(ids)})
    log.info("gnews: queried %d groups, %d items", n, len(out))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="cn", choices=["cn", "jp", "us"])
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--no-market", action="store_true")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--no-backfill", action="store_true")
    ap.add_argument("--backfill-budget", type=float)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    root = Path(args.root)
    cfg = load_region(args.region, root)
    rroot = cfg["data_root"]
    now = bj_now()
    today = now.date()
    status, scores, active = [], {}, []
    ranked, cache = None, None
    # 按现行规则复查自动词库（删掉代码巧合、普通词），连同它们的历史
    texts = discover.recent_texts(rroot, today) + discover.english_reference(root)
    removed = discover.validate_auto(cfg, rroot, texts)
    if removed:
        daily0 = store.load_daily(rroot)
        store.write_daily(rroot, {k: v for k, v in daily0.items() if k not in removed})
        log.info("removed auto groups: %s", ", ".join(removed))

    if args.rebuild:
        groups = cfg["groups"] + discover.auto_groups(rroot)
        for p in sorted((rroot / "data" / "raw").glob("*.jsonl.gz")):
            d = date.fromisoformat(p.name[:10])
            sc, act = scoring.score_day(store.load_day_items(rroot, d), {**cfg, "themes": groups})
            store.upsert_daily(rroot, d, sc)
            if d == today:
                scores, active = sc, act
        runs = read_json(rroot / "data" / "runs.json", [])
        status = runs[-1]["sources"] if runs else []
    else:
        if args.region == "cn":
            items, status = sources.fetch_all(cfg, root)
        else:
            items, status = feeds.fetch_region(cfg)
        web = sum(s["count"] for s in status if s["id"] != "manual")
        for s in status:
            log.info("source %-11s %4d %s", s["id"], s["count"], s["error"] or "")
        groups = cfg["groups"] + discover.auto_groups(rroot)
        day_items = []
        if web == 0:
            print(f"::warning::[{args.region}] 所有数据源都失败了，保留上一次的指数")
        else:
            day_items = store.merge_day_items(rroot, today, items)
            # 发现新词 → 查标的 → 自动词库
            known = {scoring.norm(k) for g in groups for k in (g.get("keywords") or g.get("aliases") or [])}
            acc = discover.count_terms(day_items, cfg, known)
            rows = discover.store_terms(rroot, today, acc)
            ranked = discover.rank_terms(rows, today)
            before = {g["id"] for g in discover.auto_groups(rroot)}
            auto, cache = discover.map_new_terms(cfg, rroot, ranked, today, len({r["date"] for r in rows}), texts)
            groups = cfg["groups"] + auto
            new = [g for g in auto if g["id"] not in before]
            if new:  # 新词库：用保留的原始样本补算前 7 天，立刻有历史可比
                for p in sorted((rroot / "data" / "raw").glob("*.jsonl.gz"))[-8:-1]:
                    d = date.fromisoformat(p.name[:10])
                    sc, _ = scoring.score_day(store.load_day_items(rroot, d), {**cfg, "themes": new})
                    store.upsert_daily(rroot, d, sc)
                log.info("new auto groups: %s", ", ".join(g["name"] for g in new))
            if args.region != "cn":
                extra = gnews_for_groups(cfg, groups, rroot, today)
                if extra:
                    day_items = store.merge_day_items(rroot, today, extra)
            scores, active = scoring.score_day(day_items, {**cfg, "themes": groups})
            store.upsert_daily(rroot, today, scores)
        failed = [s["name"] for s in status if not s["ok"]]
        if failed and web:
            print(f"::warning::[{args.region}] 部分数据源失败：{'、'.join(failed)}")
        store.append_run(rroot, {"at": now.isoformat(timespec="seconds"), "ok": web > 0,
                                 "items": len(day_items), "sources": status})
        store.prune_raw(rroot, today, int(cfg.get("retention_days", 120)))

    # 新闻回溯：补抓一部分历史新闻，再按当前配置重算整条新闻口径指数
    bf_run = None
    if not args.rebuild and not args.no_backfill:
        try:
            bf_run = backfill.run(cfg, groups, rroot, today, args.backfill_budget)
        except Exception as e:  # noqa: BLE001
            print(f"::warning::[{args.region}] 新闻回溯失败：{e}")
    daily_bf = backfill.rescore(cfg, groups, rroot, today)

    daily = store.load_daily(rroot)
    act_ids, table, pend = discover.select_active(cfg, groups, daily, today, rroot, ranked, cache)
    dw = 0.03 if args.region == "cn" else 1.0
    themes = [discover.theme_obj(g, dw) for g in groups if g["id"] in act_ids]
    cfg_t = {**cfg, "themes": themes}
    # 行情：词库里所有主题的标的都更新（回测要用），页面只展示上线主题
    all_t = {**cfg, "themes": [discover.theme_obj(g, dw) for g in groups]}
    if args.no_market:
        prices = {t["secid"]: market.load_prices(root, t["secid"]) for th in all_t["themes"] for t in th.get("tickers", [])}
        perr = {}
    else:
        prices, perr = market.update_all(all_t, root, today)
        if perr:
            print(f"::warning::[{args.region}] {len(perr)} 个标的行情更新失败：{', '.join(perr)}")

    runs = read_json(rroot / "data" / "runs.json", [])
    latest = analytics.build_latest(cfg_t, daily, prices, perr, scores, active, status, runs, now)
    latest["region"] = args.region
    latest["discovery"] = {"table": table, "pending": pend, "groups": len(groups),
                           "auto_groups": sum(1 for g in groups if g.get("origin") == "yahoo"),
                           "max_auto": cfg["discovery"].get("max_auto")}
    if args.region != "cn":
        names = {s["id"]: s["name"] for s in cfg["sources"]}
        names["gnews"] = "Google ニュース検索" if args.region == "jp" else "Google News search"
        latest["config"]["lexicon"] = cfg["lexicon"]
        latest["config"]["source_names"] = names
    latest["config"]["sample_keywords"] = cfg.get("sample_keywords", [])
    prog = backfill.progress(cfg, groups, rroot, today)
    latest["backfill"] = {**{k: v for k, v in prog.items() if k != "per_group"},
                          "per_theme": {t["id"]: prog["per_group"].get(t["id"]) for t in themes},
                          "last_run": bf_run, "settings": {k: backfill.bcfg(cfg)[k] for k in ("days", "mention_k", "spread_full")}}
    for t in latest["themes"]:
        t["series_bf"] = [[r["date"], r["idx"]] for r in daily_bf.get(t["id"], [])[-400:]]
    write_json(root / "site" / "data" / cfg["out"], latest, compact=True)
    log.info("[%s] done: %d 天历史，监测 %d/%d 个词库，综合指数 %s", args.region, latest["history_days"],
             len(themes), len(groups), latest["kpi"]["composite"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
