import json
import os
from datetime import datetime, date, timedelta, timezone
from pathlib import Path

import yaml

BJ = timezone(timedelta(hours=8), "Asia/Shanghai")
ROOT = Path(__file__).resolve().parent.parent


def bj_now() -> datetime:
    override = os.environ.get("XHS_NOW")  # 测试用：2026-12-04T14:00
    if override:
        return datetime.fromisoformat(override).replace(tzinfo=BJ)
    return datetime.now(BJ)


def load_config(root: Path = ROOT) -> dict:
    with open(root / "config" / "themes.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    w = cfg["weights"]
    total = sum(w.values())
    if abs(total - 1) > 1e-6:
        raise ValueError(f"weights 合计应为 1.0，当前 {total}")
    ids = [t["id"] for t in cfg["themes"]]
    if len(ids) != len(set(ids)):
        raise ValueError("主题 id 重复")
    return cfg


def parse_date(s: str) -> date:
    return date.fromisoformat(s[:10])


def read_json(path: Path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path: Path, obj, compact=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        if compact:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1)
    tmp.replace(path)


REGIONS = ("cn", "jp", "us")


def load_region(region: str, root: Path = ROOT) -> dict:
    """cn：config/themes.yaml（themes + extra_groups 都是词库）；jp/us：config/regions/<r>.yaml，缺省项沿用 cn。"""
    base = load_config(root)
    if region == "cn":
        cfg = dict(base)
        cfg.update(region="cn", lang="zh", data_root=root, out="latest.json", expert_sources=["eastmoney"])
        cfg["groups"] = [dict(t, w=t.get("w", 0.03)) for t in base["themes"]] + \
                        [dict(g, keywords=g["aliases"], w=g.get("w", 0.03)) for g in base.get("extra_groups", [])]
        return cfg
    if region not in REGIONS:
        raise ValueError(f"未知地区 {region}")
    with open(root / "config" / "regions" / f"{region}.yaml", encoding="utf-8") as f:
        r = yaml.safe_load(f)
    cfg = {k: base[k] for k in ("weights", "scaling", "thresholds", "retention_days", "schedule_bj")}
    for k, v in r.items():
        cfg[k] = {**cfg[k], **v} if isinstance(v, dict) and isinstance(cfg.get(k), dict) else v
    cfg["groups"] = [dict(g, keywords=g["aliases"], w=g.get("w", 1.0)) for g in r.get("groups", [])]
    cfg.update(data_root=root / "regions" / region, out=f"latest_{region}.json",
               expert_sources=[s["id"] for s in r.get("sources", []) if s.get("role") == "finance"])
    cfg.setdefault("catalysts", {})
    cfg.setdefault("checklist", [])
    return cfg
