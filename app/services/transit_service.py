"""Stop-by-Stop Estimated Time of Arrival (ETA) Calculation Engine (#44)."""
from __future__ import annotations

import json
import math
from typing import Any

from app.models.models import ShuttleRoute, ShuttleVehicle


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def calculate_stop_etas(vehicle: ShuttleVehicle, route: ShuttleRoute, extra_delay_min: int = 0) -> list[dict[str, Any]]:
    """Compute stop-by-stop ETA in minutes from current GPS location & speed."""
    stops = json.loads(route.stops_json or "[]")
    if not stops:
        return []
    speed = max(8.0, float(vehicle.speed_kmh or 20.0))  # floor at 8 km/h to avoid div-by-zero
    start_idx = max(0, min(vehicle.next_stop_index, len(stops) - 1))

    etas: list[dict[str, Any]] = []
    cumulative_min = float(extra_delay_min)
    cur_lat, cur_lng = vehicle.current_lat, vehicle.current_lng

    for offset in range(len(stops)):
        idx = (start_idx + offset) % len(stops)
        stop = stops[idx]
        dist_km = haversine_km(cur_lat, cur_lng, float(stop["lat"]), float(stop["lng"]))
        leg_min = (dist_km / speed) * 60.0
        # Add realistic dwell time per intermediate stop
        cumulative_min += leg_min + (1.0 if offset > 0 else 0.0)
        etas.append(
            {
                "stop_index": idx,
                "stop_name": stop["name"],
                "lat": stop["lat"],
                "lng": stop["lng"],
                "distance_km": round(dist_km, 2),
                "eta_minutes": round(cumulative_min, 1),
            }
        )
        cur_lat, cur_lng = float(stop["lat"]), float(stop["lng"])
    return etas
