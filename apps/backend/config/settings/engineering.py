"""Lab and inspection profile: adds authenticated loopback /metrics. Must never be packaged.

Prometheus and Grafana, if used, run separately on a lab machine; neither ships with the product.
"""

from config.settings.base import *  # noqa: F403

IOAI_METRICS_EXPOSITION = True
