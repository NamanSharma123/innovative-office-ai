"""The lab dashboard and alerts may only query metrics the application really defines (TEST-OBS-10)."""

import json
import re
from pathlib import Path

from core import metrics

ROOT = Path(__file__).resolve().parents[2] / "observability"
_SUFFIXES = ("", "_total", "_bucket", "_sum", "_count")


def test_every_queried_metric_exists() -> None:
    """TEST-OBS-10"""
    known = {family.name + suffix for family in metrics.REGISTRY.collect() for suffix in _SUFFIXES}
    dashboard = json.loads((ROOT / "grafana/dashboards/ioai-lab.json").read_text(encoding="utf-8"))
    queries = [target["expr"] for panel in dashboard["panels"] for target in panel["targets"]]
    queries.append((ROOT / "alerts/ioai-lab.rules.yml").read_text(encoding="utf-8"))
    used = {name for query in queries for name in re.findall(r"\boffice_[a-z_]+", query)}
    assert used and used <= known, used - known
    assert not re.search(r"https?://", json.dumps(dashboard))
