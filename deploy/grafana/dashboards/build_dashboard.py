"""Generates rag-overview.json. Run: python deploy/grafana/dashboards/build_dashboard.py"""

import json
from pathlib import Path

PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}
_id = 0


def panel(title, kind, targets, x, y, w=12, h=8, unit=None, ds=PROM, description=""):
    global _id
    _id += 1
    p = {
        "id": _id,
        "title": title,
        "type": kind,
        "datasource": ds,
        "description": description,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": [{"refId": chr(65 + i), "datasource": ds, **t} for i, t in enumerate(targets)],
        "fieldConfig": {"defaults": {"unit": unit} if unit else {}, "overrides": []},
        "options": {"legend": {"displayMode": "list", "placement": "bottom"}},
    }
    return p


def row(title, y):
    global _id
    _id += 1
    return {"id": _id, "type": "row", "title": title, "collapsed": False,
            "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []}


panels = [
    row("Online service: traffic and latency", 0),
    panel("Request throughput (req/s)", "timeseries",
          [{"expr": 'sum by (service) (rate(rag_http_requests_total[1m]))', "legendFormat": "{{service}}"}],
          0, 1, unit="reqps"),
    panel("End-to-end /query latency P50 / P95 / P99", "timeseries",
          [{"expr": 'histogram_quantile(0.50, sum by (le) (rate(rag_request_latency_seconds_bucket{service="gateway",endpoint="/query"}[5m])))', "legendFormat": "P50"},
           {"expr": 'histogram_quantile(0.95, sum by (le) (rate(rag_request_latency_seconds_bucket{service="gateway",endpoint="/query"}[5m])))', "legendFormat": "P95"},
           {"expr": 'histogram_quantile(0.99, sum by (le) (rate(rag_request_latency_seconds_bucket{service="gateway",endpoint="/query"}[5m])))', "legendFormat": "P99"}],
          12, 1, unit="s"),
    panel("Stage latency P95 (embed, retrieve, generate)", "timeseries",
          [{"expr": 'histogram_quantile(0.95, sum by (le, stage) (rate(rag_stage_latency_seconds_bucket{stage=~"embed|retrieve|generate"}[5m])))', "legendFormat": "{{stage}}"}],
          0, 9, unit="s"),
    panel("Error rate (5xx share)", "timeseries",
          [{"expr": 'sum by (service) (rate(rag_http_requests_total{status=~"5.."}[5m])) / clamp_min(sum by (service) (rate(rag_http_requests_total[5m])), 1e-9)', "legendFormat": "{{service}}"}],
          12, 9, unit="percentunit"),
    panel("Abstentions per second by reason", "timeseries",
          [{"expr": 'sum by (reason) (rate(rag_abstentions_total[5m]))', "legendFormat": "{{reason}}"}],
          0, 17, unit="ops"),
    panel("Replica failovers per second", "timeseries",
          [{"expr": 'sum by (target) (rate(rag_replica_failovers_total[5m]))', "legendFormat": "{{target}}"}],
          12, 17, unit="ops"),
    row("LLM usage and cost", 25),
    panel("Tokens per second (input / output)", "timeseries",
          [{"expr": 'sum by (direction) (rate(rag_llm_tokens_total[5m]))', "legendFormat": "{{direction}}"}],
          0, 26, unit="short"),
    panel("Estimated LLM cost (USD, cumulative)", "stat",
          [{"expr": 'sum(rag_llm_cost_usd_total)', "legendFormat": "USD"}],
          12, 26, unit="currencyUSD"),
    row("Ingestion and Qdrant", 34),
    panel("Documents indexed per minute (by outcome)", "timeseries",
          [{"expr": 'sum by (status) (rate(rag_ingest_documents_total[5m])) * 60', "legendFormat": "{{status}}"}],
          0, 35, unit="short"),
    panel("Chunks indexed per second", "timeseries",
          [{"expr": 'rate(rag_ingest_chunks_total[1m])', "legendFormat": "chunks/s"}],
          12, 35, unit="short"),
    panel("Qdrant vector count", "timeseries",
          [{"expr": 'sum by (instance) (collections_vector_total)', "legendFormat": "{{instance}}"}],
          0, 43, unit="short",
          description="Metric name from Qdrant /metrics. Check the exact name on your Qdrant version."),
    panel("Qdrant REST request latency P95", "timeseries",
          [{"expr": 'histogram_quantile(0.95, sum by (le) (rate(rest_responses_duration_seconds_bucket[5m])))', "legendFormat": "P95"}],
          12, 43, unit="s"),
    row("Resources (CPU and memory per container)", 51),
    panel("CPU per service (cores)", "timeseries",
          [{"expr": 'sum by (container_label_com_docker_compose_service) (rate(container_cpu_usage_seconds_total{container_label_com_docker_compose_project="rag-ragops"}[1m]))', "legendFormat": "{{container_label_com_docker_compose_service}}"}],
          0, 52, unit="short"),
    panel("Memory working set per service", "timeseries",
          [{"expr": 'sum by (container_label_com_docker_compose_service) (container_memory_working_set_bytes{container_label_com_docker_compose_project="rag-ragops"})', "legendFormat": "{{container_label_com_docker_compose_service}}"}],
          12, 52, unit="bytes"),
    row("Logs (Loki)", 60),
    panel("Errors and warnings in service logs", "logs",
          [{"expr": '{project="rag-ragops"} |~ "(?i)\\"level\\": \\"(ERROR|WARNING)\\""'}],
          0, 61, w=24, h=10, ds=LOKI),
]

dashboard = {
    "uid": "rag-overview",
    "title": "RAG system overview",
    "tags": ["rag", "ragops"],
    "timezone": "browser",
    "schemaVersion": 39,
    "version": 1,
    "refresh": "15s",
    "time": {"from": "now-1h", "to": "now"},
    "panels": panels,
}

out = Path(__file__).with_name("rag-overview.json")
out.write_text(json.dumps(dashboard, indent=2))
print(f"wrote {out} with {len(panels)} panels")
