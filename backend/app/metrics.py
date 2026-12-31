"""In-memory rolling observability metrics for Wayora AI.

Tracks live GPS ingestion latency percentiles (p50/p95), active WebSocket
connections, total trips monitored, and alerts dispatched. Metrics are
process-local (suitable for a single Render instance / pilot deployment) and
never block the telemetry pipeline.
"""

from __future__ import annotations

import math
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from typing import Any


def _percentile(sorted_values: list[float], percentile: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    rank = max(1, math.ceil((percentile / 100.0) * len(sorted_values)))
    index = min(len(sorted_values) - 1, rank - 1)
    return float(sorted_values[index])


class TelemetryMetrics:
    """Thread-safe rolling telemetry tracker."""

    def __init__(self, latency_window: int = 4096) -> None:
        self._lock = threading.Lock()
        self._latencies_ms: deque[float] = deque(maxlen=latency_window)
        self._active_ws_connections = 0
        self._active_trip_ids: set[str] = set()
        self._total_trips_monitored = 0
        self._total_trips_completed = 0
        self._alerts_dispatched = 0
        self._alerts_by_level: Counter[str] = Counter()
        self._gps_points_ingested = 0
        self._started_at = time.monotonic()

    # -- GPS ingestion -----------------------------------------------------
    def record_gps_ingestion(self, latency_ms: float) -> None:
        latency = max(0.0, float(latency_ms))
        with self._lock:
            self._latencies_ms.append(latency)
            self._gps_points_ingested += 1

    def record_gps_latency_ms(self, latency_ms: float) -> None:
        """Alias used by telemetry routes for clarity."""
        self.record_gps_ingestion(latency_ms)

    # -- WebSocket connections --------------------------------------------
    def ws_connected(self) -> None:
        with self._lock:
            self._active_ws_connections += 1

    def ws_disconnected(self) -> None:
        with self._lock:
            self._active_ws_connections = max(0, self._active_ws_connections - 1)

    # -- Trips -------------------------------------------------------------
    def record_trip_started(self, trip_id: str) -> None:
        with self._lock:
            self._total_trips_monitored += 1
            self._active_trip_ids.add(str(trip_id))

    def record_trip_completed(self, trip_id: str) -> None:
        with self._lock:
            if str(trip_id) in self._active_trip_ids:
                self._active_trip_ids.discard(str(trip_id))
                self._total_trips_completed += 1

    # -- Alerts ------------------------------------------------------------
    def record_alert_dispatched(self, risk_level: str = "medium") -> None:
        level = (risk_level or "unknown").strip().lower()
        with self._lock:
            self._alerts_dispatched += 1
            self._alerts_by_level[level] += 1

    # -- Snapshot ----------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            latencies = sorted(self._latencies_ms)
            p50 = _percentile(latencies, 50)
            p95 = _percentile(latencies, 95)
            latency_count = len(latencies)
            latency_min = float(latencies[0]) if latencies else 0.0
            latency_max = float(latencies[-1]) if latencies else 0.0
            active_ws = self._active_ws_connections
            total_trips = self._total_trips_monitored
            active_trips = len(self._active_trip_ids)
            completed_trips = self._total_trips_completed
            alerts = self._alerts_dispatched
            alerts_by_level = dict(self._alerts_by_level)
            gps_points = self._gps_points_ingested
            started_at = self._started_at

        return {
            "gps_ingestion_latency_ms": {
                "p50": round(p50, 3),
                "p95": round(p95, 3),
                "min": round(latency_min, 3),
                "max": round(latency_max, 3),
                "count": latency_count,
            },
            "gps_ingestion_latency_p50_ms": round(p50, 3),
            "gps_ingestion_latency_p95_ms": round(p95, 3),
            "active_websocket_connections": int(active_ws),
            "total_trips_monitored": int(total_trips),
            "active_trips_tracked": int(active_trips),
            "completed_trips": int(completed_trips),
            "alerts_dispatched": int(alerts),
            "alerts_by_level": alerts_by_level,
            "gps_points_ingested": int(gps_points),
            "uptime_seconds": round(max(0.0, time.monotonic() - started_at), 2),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def reset(self) -> None:
        with self._lock:
            self._latencies_ms.clear()
            self._active_ws_connections = 0
            self._active_trip_ids.clear()
            self._total_trips_monitored = 0
            self._total_trips_completed = 0
            self._alerts_dispatched = 0
            self._alerts_by_level.clear()
            self._gps_points_ingested = 0
            self._started_at = time.monotonic()


metrics = TelemetryMetrics()
