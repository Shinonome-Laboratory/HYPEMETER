"""查看历史指数与各构件的分布，用来校准 config 中的 mention_k / *_full / 阈值。

用法：python -m xhs_index.calibrate
"""
import statistics

from .scoring import COMP_NAMES
from .store import load_daily
from .util import ROOT, load_config


def q(vals, p):
    if not vals:
        return float("nan")
    s = sorted(vals)
    return s[min(len(s) - 1, int(p * (len(s) - 1) + 0.5))]


def main():
    cfg = load_config(ROOT)
    daily = load_daily(ROOT)
    rows = [r for rs in daily.values() for r in rs if r["matched"] > 0]
    if not rows:
        print("还没有历史数据。")
        return
    days = len({r["date"] for r in rows})
    print(f"{days} 天、{len(rows)} 个有命中的 主题·日\n")
    print(f"{'':10}{'p50':>8}{'p90':>8}{'p99':>8}{'max':>8}")
    series = [("综合指数", [r["idx"] for r in rows]), ("加权提及量", [r["mentions"] for r in rows])]
    series += [(n, [r["comp"][i] for r in rows]) for i, n in enumerate(COMP_NAMES)]
    for name, v in series:
        print(f"{name:10}{q(v, .5):8.1f}{q(v, .9):8.1f}{q(v, .99):8.1f}{max(v):8.1f}")
    m90 = q([r["mentions"] for r in rows], .9)
    print(f"\n建议：若希望第 90 百分位的提及量对应约 85 分的提及量构件，mention_k ≈ {m90 / 1.9:.1f}"
          f"（当前 {cfg['scaling']['mention_k']}）")
    th = cfg["thresholds"]
    idx = [r["idx"] for r in rows]
    for name in ("high", "signal", "extreme"):
        share = sum(v >= th[name] for v in idx) / len(idx)
        print(f"指数 ≥ {th[name]}（{name}）的主题·日占比：{share:.1%}")
    print(f"综合指数标准差 {statistics.pstdev(idx):.1f}")


if __name__ == "__main__":
    main()
