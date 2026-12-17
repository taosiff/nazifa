"""Module 6: Campus Transit & Fleet Operations (#41 - #46)."""
from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.models.models import DriverShift, ShuttleRoute, ShuttleVehicle, TransitAlert, User, utcnow
from app.services.audit_service import record_audit
from app.services.transit_service import calculate_stop_etas

router = APIRouter(prefix="/api/transit", tags=["6. Campus Transit & Fleet Operations"])


class TelemetryUpdateRequest(BaseModel):
    lat: float
    lng: float
    speed_kmh: float = Field(default=22.0, ge=0.0, le=120.0)
    current_occupancy: int = Field(ge=0)
    next_stop_index: int = Field(default=0, ge=0)
    status: str = Field(default="on_route", pattern="^(on_route|delayed|idle|emergency)$")


class DriverShiftCreate(BaseModel):
    driver_id: int
    vehicle_id: int
    route_id: int
    shift_date: str
    start_time: str
    end_time: str


class TransitAlertCreate(BaseModel):
    route_id: Optional[int] = None
    vehicle_id: Optional[int] = None
    alert_type: str = Field(default="delay", pattern="^(delay|breakdown|emergency|reroute)$")
    severity: str = Field(default="warning", pattern="^(info|warning|critical)$")
    message: str = Field(min_length=5)
    delay_minutes: int = Field(default=0, ge=0)


@router.get("/routes")
def list_routes(db: Session = Depends(get_db)):
    """#41 Live Campus Shuttle Route & Timetable Directory."""
    routes = db.query(ShuttleRoute).filter(ShuttleRoute.is_active == True).all()  # noqa: E712
    return [
        {
            "id": r.id,
            "name": r.name,
            "code": r.code,
            "stops": json.loads(r.stops_json or "[]"),
            "timetable": json.loads(r.timetable_json or "[]"),
        }
        for r in routes
    ]


@router.get("/vehicles")
def list_vehicles_with_eta(db: Session = Depends(get_db)):
    """#42 GPS Map Tracker, #43 Live Occupancy Monitor, #44 Stop-by-Stop ETA Calculation Engine."""
    vehicles = db.query(ShuttleVehicle).all()
    route_map = {r.id: r for r in db.query(ShuttleRoute).all()}
    active_alerts = db.query(TransitAlert).filter(TransitAlert.is_active == True).all()  # noqa: E712

    out = []
    for v in vehicles:
        route = route_map.get(v.route_id)
        delay_extra = sum(
            a.delay_minutes for a in active_alerts if a.vehicle_id == v.id or a.route_id == v.route_id
        )
        etas = calculate_stop_etas(v, route, extra_delay_min=delay_extra) if route else []
        occ_pct = round((v.current_occupancy / v.capacity) * 100.0, 1) if v.capacity else 0.0
        out.append(
            {
                "id": v.id,
                "plate_number": v.plate_number,
                "route_id": v.route_id,
                "route_code": route.code if route else "",
                "route_name": route.name if route else "",
                "capacity": v.capacity,
                "current_occupancy": v.current_occupancy,
                "occupancy_percent": occ_pct,
                "crowding_level": "Full" if occ_pct >= 90 else "Moderate" if occ_pct >= 55 else "Seats Available",
                "current_lat": v.current_lat,
                "current_lng": v.current_lng,
                "speed_kmh": v.speed_kmh,
                "next_stop_index": v.next_stop_index,
                "status": v.status,
                "last_updated": v.last_updated.isoformat(),
                "stop_etas": etas,
            }
        )
    return out


@router.post("/vehicles/{vehicle_id}/telemetry")
def update_vehicle_telemetry(
    vehicle_id: int,
    payload: TelemetryUpdateRequest,
    user: User = Depends(require_permission("transit:telemetry")),
    db: Session = Depends(get_db),
):
    """#42 Real-Time Fleet GPS Telemetry + #43 Live Occupancy Update."""
    v = db.get(ShuttleVehicle, vehicle_id)
    if not v:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    v.current_lat = payload.lat
    v.current_lng = payload.lng
    v.speed_kmh = payload.speed_kmh
    v.current_occupancy = min(v.capacity, payload.current_occupancy)
    v.next_stop_index = payload.next_stop_index
    v.status = payload.status
    v.last_updated = utcnow()
    db.commit()
    route = db.get(ShuttleRoute, v.route_id)
    return {
        "vehicle_id": v.id,
        "status": v.status,
        "current_occupancy": v.current_occupancy,
        "stop_etas": calculate_stop_etas(v, route) if route else [],
    }


@router.get("/shifts")
def list_shifts(db: Session = Depends(get_db)):
    """#45 Driver Shift Assignment & Fleet Duty Scheduler."""
    shifts = db.query(DriverShift).order_by(DriverShift.shift_date.desc()).all()
    user_map = {u.id: u.full_name for u in db.query(User).all()}
    veh_map = {v.id: v.plate_number for v in db.query(ShuttleVehicle).all()}
    route_map = {r.id: r.code for r in db.query(ShuttleRoute).all()}
    return [
        {
            "id": s.id,
            "driver_id": s.driver_id,
            "driver_name": user_map.get(s.driver_id, "Driver"),
            "vehicle_id": s.vehicle_id,
            "plate_number": veh_map.get(s.vehicle_id, ""),
            "route_id": s.route_id,
            "route_code": route_map.get(s.route_id, ""),
            "shift_date": s.shift_date,
            "start_time": s.start_time,
            "end_time": s.end_time,
            "status": s.status,
        }
        for s in shifts
    ]


@router.post("/shifts", status_code=201)
def assign_driver_shift(
    payload: DriverShiftCreate,
    user: User = Depends(require_permission("transit:manage")),
    db: Session = Depends(get_db),
):
    """#45 Assign a driver duty shift."""
    shift = DriverShift(
        driver_id=payload.driver_id,
        vehicle_id=payload.vehicle_id,
        route_id=payload.route_id,
        shift_date=payload.shift_date,
        start_time=payload.start_time,
        end_time=payload.end_time,
        status="scheduled",
    )
    db.add(shift)
    db.flush()
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="DRIVER_SHIFT_ASSIGNED",
        resource_type="driver_shift",
        resource_id=shift.id,
    )
    db.commit()
    return {"shift_id": shift.id, "status": shift.status}


@router.get("/alerts")
def list_alerts(active_only: bool = True, db: Session = Depends(get_db)):
    """#46 Transit Route Delay & Emergency Alert System."""
    q = db.query(TransitAlert).order_by(TransitAlert.id.desc())
    if active_only:
        q = q.filter(TransitAlert.is_active == True)  # noqa: E712
    return [
        {
            "id": a.id,
            "route_id": a.route_id,
            "vehicle_id": a.vehicle_id,
            "alert_type": a.alert_type,
            "severity": a.severity,
            "message": a.message,
            "delay_minutes": a.delay_minutes,
            "is_active": a.is_active,
            "created_at": a.created_at.isoformat(),
        }
        for a in q.all()
    ]


@router.post("/alerts", status_code=201)
def create_transit_alert(
    payload: TransitAlertCreate,
    user: User = Depends(require_permission("transit:alert")),
    db: Session = Depends(get_db),
):
    alert = TransitAlert(
        route_id=payload.route_id,
        vehicle_id=payload.vehicle_id,
        created_by=user.id,
        alert_type=payload.alert_type,
        severity=payload.severity,
        message=payload.message,
        delay_minutes=payload.delay_minutes,
        is_active=True,
    )
    db.add(alert)
    if payload.vehicle_id and payload.alert_type in ("delay", "emergency", "breakdown"):
        v = db.get(ShuttleVehicle, payload.vehicle_id)
        if v:
            v.status = "emergency" if payload.alert_type == "emergency" else "delayed"
    db.flush()
    record_audit(
        db,
        actor_id=user.id,
        actor_role=user.role,
        action="TRANSIT_ALERT_BROADCAST",
        resource_type="transit_alert",
        resource_id=alert.id,
        details={"type": alert.alert_type, "delay_minutes": alert.delay_minutes},
    )
    db.commit()
    return {"alert_id": alert.id, "severity": alert.severity}
