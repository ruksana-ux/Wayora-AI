"""Async WebSocket load benchmark for Wayora AI.

Simulates concurrent active trips streaming GPS points over WebSockets and
reports throughput (events/sec) together with p95 alert latency.

By default the script launches an in-process FastAPI server on a random local
port with a deterministic route stub and a temporary SQLite database, so no
internet access or OSRM call is required. Point ``--url`` at an already-running
backend to load-test that deployment instead.

Usage (from the backend directory)::

    python scripts/benchmark_ws.py
    python scripts/benchmark_ws.py --trips 25 --points 6
    python scripts/benchmark_ws.py --url http://127.0.0.1:8000 --trips 10
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import socket
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import websockets

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = max(1, math.ceil((percentile / 100.0) * len(ordered)))
    return float(ordered[min(len(ordered) - 1, rank - 1)])


def _build_points(point_count: int) -> list[dict[str, Any]]:
    """Six-point off-route scenario: 2 normal + persistent off-route points."""
    origin_lat, origin_lng = 12.9716, 77.5946
    dest_lat, dest_lng = 12.9784, 77.6408
    base_time = datetime.now(timezone.utc)
    points: list[dict[str, Any]] = []
    for idx in range(max(2, point_count)):
        frac = idx / max(1, point_count - 1)
        lat = origin_lat + (dest_lat - origin_lat) * frac
        lng = origin_lng + (dest_lng - origin_lng) * frac
        if idx >= 2:
            # ~600m off the direct corridor, sustained across consecutive points.
            lat += 0.0045
            lng += 0.0030
        points.append(
            {
                "lat": round(lat, 6),
                "lng": round(lng, 6),
                "speed_mps": 9.5,
                "accuracy_m": 8.0,
                "heading": 90.0,
                "recorded_at": (base_time + timedelta(seconds=idx * 20)).isoformat(),
            }
        )
    return points


async def _create_trip(client: httpx.AsyncClient) -> str:
    response = await client.post(
        "/api/trips",
        json={
            "origin": {"lat": 12.9716, "lng": 77.5946},
            "destination": {"lat": 12.9784, "lng": 77.6408},
            "destination_label": "Indiranagar (benchmark)",
            "solo_mode": True,
        },
    )
    response.raise_for_status()
    return response.json()["trip_id"]


async def _run_trip(
    base_url: str,
    ws_base_url: str,
    points: list[dict[str, Any]],
    client: httpx.AsyncClient,
    start_gate: asyncio.Event,
    release_gate: asyncio.Event,
    results: dict[str, Any],
    index: int,
) -> None:
    trip_id = await _create_trip(client)
    alert_latencies: list[float] = []
    events_received = 0
    async with websockets.connect(f"{ws_base_url}/ws/trips/{trip_id}", open_timeout=15) as ws:
        hello = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
        if hello.get("type") != "ws_connected":
            raise RuntimeError(f"Unexpected WebSocket hello: {hello}")
        results["trips_ready"].append(trip_id)
        await start_gate.wait()

        for point in points:
            payload = json.dumps(point)
            sent_at = time.perf_counter()
            await ws.send(payload)
            while True:
                message = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
                events_received += 1
                msg_type = message.get("type")
                if msg_type == "safety_alert" and not alert_latencies:
                    alert_latencies.append((time.perf_counter() - sent_at) * 1000.0)
                if msg_type in ("telemetry_result", "safety_alert"):
                    break

        # Keep sockets open briefly so /api/metrics can observe live WS counts.
        results["trips_streamed"] += 1
        await release_gate.wait()

    results["alert_latencies"].extend(alert_latencies)
    results["events_received"] += events_received
    results["trips_completed"] += 1
    _ = index


async def _start_inprocess_server() -> tuple[Any, asyncio.Task, str, str, Path]:
    """Launch uvicorn in the current event loop with deterministic routing."""
    temp_db = Path(tempfile.gettempdir()) / f"wayora_bench_{os.getpid()}_{int(time.time() * 1000)}.db"
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{temp_db.as_posix()}"
    os.environ["REQUIRE_AUTH"] = "false"

    import uvicorn

    from app import main as app_main  # imported after DATABASE_URL is set

    async def fake_route(origin, destination):  # type: ignore[no-untyped-def]
        return {
            "geometry": [origin, destination],
            "distance_m": 5100.0,
            "duration_s": 720.0,
        }

    app_main.get_route = fake_route
    port = _free_port()
    config = uvicorn.Config(
        app_main.app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    deadline = time.perf_counter() + 15
    while not server.started:
        if task.done():
            raise RuntimeError("In-process benchmark server failed to start")
        if time.perf_counter() > deadline:
            server.should_exit = True
            raise RuntimeError("Timed out starting in-process benchmark server")
        await asyncio.sleep(0.02)
    base_url = f"http://127.0.0.1:{port}"
    ws_base_url = f"ws://127.0.0.1:{port}"
    return server, task, base_url, ws_base_url, temp_db


async def run_benchmark(
    *,
    base_url: str | None = None,
    trips: int = 10,
    points: int = 6,
) -> dict[str, Any]:
    server = None
    server_task = None
    temp_db: Path | None = None
    if base_url:
        resolved_base = base_url.rstrip("/")
        resolved_ws = resolved_base.replace("https://", "wss://").replace("http://", "ws://")
    else:
        server, server_task, resolved_base, resolved_ws, temp_db = await _start_inprocess_server()

    gps_points = _build_points(points)
    results: dict[str, Any] = {
        "trips_ready": [],
        "trips_streamed": 0,
        "trips_completed": 0,
        "events_received": 0,
        "alert_latencies": [],
    }

    try:
        timeout = httpx.Timeout(30.0)
        async with httpx.AsyncClient(base_url=resolved_base, timeout=timeout) as client:
            # Wait for health in case an external server is still starting.
            for _ in range(50):
                try:
                    health = await client.get("/health")
                    if health.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.1)

            # Pre-create/connect? The gate ensures all WebSockets are connected
            # before GPS streaming begins, measuring steady-state throughput.
            gate = asyncio.Event()
            release_gate = asyncio.Event()
            tasks = [
                asyncio.create_task(
                    _run_trip(
                        resolved_base,
                        resolved_ws,
                        gps_points,
                        client,
                        gate,
                        release_gate,
                        results,
                        index,
                    )
                )
                for index in range(max(1, trips))
            ]
            # Wait until every trip worker has connected and is waiting at the gate.
            wait_deadline = time.perf_counter() + 30
            while len(results["trips_ready"]) < max(1, trips) and time.perf_counter() < wait_deadline:
                if any(t.done() for t in tasks):
                    # Surface setup errors early.
                    for task in tasks:
                        if task.done() and task.exception():
                            raise task.exception()  # type: ignore[misc]
                await asyncio.sleep(0.01)

            stream_start = time.perf_counter()
            gate.set()
            stream_deadline = time.perf_counter() + 60
            while results["trips_streamed"] < len(tasks) and time.perf_counter() < stream_deadline:
                for task in tasks:
                    if task.done() and task.exception():
                        release_gate.set()
                        raise task.exception()  # type: ignore[misc]
                await asyncio.sleep(0.005)
            elapsed = max(time.perf_counter() - stream_start, 1e-9)

            metrics_snapshot: dict[str, Any] = {}
            try:
                metrics_response = await client.get("/api/metrics")
                if metrics_response.status_code == 200:
                    metrics_snapshot = metrics_response.json()
            except httpx.HTTPError:
                metrics_snapshot = {}
            release_gate.set()
            await asyncio.gather(*tasks)

        latencies = list(results["alert_latencies"])
        events_sent = max(1, trips) * len(gps_points)
        summary = {
            "trips": max(1, trips),
            "points_per_trip": len(gps_points),
            "events_streamed": events_sent,
            "events_received": results["events_received"],
            "elapsed_seconds": round(elapsed, 4),
            "throughput_events_per_sec": round(events_sent / elapsed, 1),
            "alert_samples": len(latencies),
            "p95_alert_latency_ms": round(_percentile(latencies, 95), 2),
            "p50_alert_latency_ms": round(_percentile(latencies, 50), 2),
            "mean_alert_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
            "metrics_snapshot_during_stream": {
                "gps_ingestion_latency_p50_ms": metrics_snapshot.get("gps_ingestion_latency_p50_ms"),
                "gps_ingestion_latency_p95_ms": metrics_snapshot.get("gps_ingestion_latency_p95_ms"),
                "active_websocket_connections": metrics_snapshot.get("active_websocket_connections"),
                "total_trips_monitored": metrics_snapshot.get("total_trips_monitored"),
                "alerts_dispatched": metrics_snapshot.get("alerts_dispatched"),
            },
        }
        return summary
    finally:
        if server is not None:
            server.should_exit = True
        if server_task is not None:
            try:
                await asyncio.wait_for(server_task, timeout=10)
            except Exception:
                server_task.cancel()
        if temp_db is not None:
            try:
                from app import db as app_db

                await app_db.engine.dispose()
            except Exception:
                pass
            for suffix in ("", "-wal", "-shm"):
                candidate = Path(str(temp_db) + suffix)
                try:
                    candidate.unlink(missing_ok=True)
                except OSError:
                    pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Wayora AI WebSocket telemetry load benchmark")
    parser.add_argument("--url", default=None, help="Existing backend base URL (default: launch in-process server)")
    parser.add_argument("--trips", type=int, default=10, help="Concurrent active trips (default: 10)")
    parser.add_argument("--points", type=int, default=6, help="GPS points per trip (default: 6; >=5 to trigger alert)")
    parser.add_argument("--json", action="store_true", help="Print only the JSON result")
    args = parser.parse_args()

    summary = asyncio.run(run_benchmark(base_url=args.url, trips=args.trips, points=args.points))
    if args.json:
        print(json.dumps(summary, indent=2))
        return

    print("=== Wayora AI WebSocket Load Benchmark ===")
    print(f"Concurrent trips simulated: {summary['trips']}")
    print(f"GPS points per trip: {summary['points_per_trip']}")
    print(f"GPS events streamed: {summary['events_streamed']} (received: {summary['events_received']})")
    print(f"Elapsed: {summary['elapsed_seconds']:.3f}s")
    print(f"Throughput: {summary['throughput_events_per_sec']:.1f} events/sec")
    print(f"Alert samples: {summary['alert_samples']}")
    print(f"p95 alert latency: {summary['p95_alert_latency_ms']:.2f} ms")
    print(f"p50 alert latency: {summary['p50_alert_latency_ms']:.2f} ms")
    print(f"Mean alert latency: {summary['mean_alert_latency_ms']:.2f} ms")
    snapshot = summary.get("metrics_snapshot_during_stream", {})
    if snapshot.get("gps_ingestion_latency_p95_ms") is not None:
        print(
            "Server metrics during stream: "
            f"GPS p50={snapshot.get('gps_ingestion_latency_p50_ms')}ms "
            f"p95={snapshot.get('gps_ingestion_latency_p95_ms')}ms, "
            f"active_ws={snapshot.get('active_websocket_connections')}, "
            f"trips={snapshot.get('total_trips_monitored')}, "
            f"alerts={snapshot.get('alerts_dispatched')}"
        )
    print("BENCHMARK_RESULT " + json.dumps(summary))


if __name__ == "__main__":
    main()
