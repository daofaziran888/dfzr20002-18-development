"""现场调度路由：按场次出到场核销清单、门岗验放、现场状态查询与批次导出。"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.services import dispatch as engine

dispatch_router = APIRouter(prefix="/api/dispatch-center", tags=["现场调度"])


class ManifestQuery(BaseModel):
    session_no: str
    version: str | None = None


class ReschedulePayload(BaseModel):
    open_start: str
    open_end: str | None = None
    operator: str = "布展负责人"
    remark: str | None = None


class AdmissionPayload(BaseModel):
    session_no: str
    vehicle_no: str
    version: str | None = None
    at: str | None = None
    operator: str = "门岗"


class StatusQuery(BaseModel):
    session_no: str
    at: str | None = None


def _manifest_or_404(session_no: str, version: str | None) -> dict[str, Any]:
    result = engine.manifest_payload(session_no, version)
    if not result["ok"]:
        raise HTTPException(status_code=404, detail=result["reason"])
    return result


@dispatch_router.get("/session/{session_no}/manifest")
def session_manifest(session_no: str, version: str | None = Query(default=None)) -> dict:
    """门岗按场次取清单；不传版本取当前有效版本，传旧版本可追溯。"""
    return _manifest_or_404(session_no, version)


@dispatch_router.get("/session/{session_no}/status")
def session_status(session_no: str, at: str | None = Query(default=None)) -> dict:
    """现场状态：此刻仍有效的到场凭据、推迟车次、此前盖过的入场章。"""
    result = engine.session_status(session_no, at)
    if not result["ok"]:
        raise HTTPException(status_code=404, detail=result["reason"])
    return result


@dispatch_router.post("/session/{session_no}/reschedule")
def reschedule_session(session_no: str, payload: ReschedulePayload) -> dict:
    """入口开通改期：旧清单失效，生成同场次新版本清单。"""
    result = engine.reschedule_session(
        session_no, payload.open_start,
        open_end=payload.open_end, operator=payload.operator, remark=payload.remark,
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["reason"])
    return result


@dispatch_router.post("/admission")
def verify_admission(payload: AdmissionPayload) -> dict:
    """门岗到场核销：按清单验放，重复报到查回原回执，不重复计次。"""
    return engine.verify_admission(
        payload.session_no, payload.vehicle_no,
        version=payload.version, at=payload.at, operator=payload.operator,
    )


@dispatch_router.get("/session/{session_no}/export")
def export_manifest(session_no: str, version: str | None = Query(default=None)) -> StreamingResponse:
    """下载到场核销清单 CSV：写明展期与可入场运输单。"""
    manifest = _manifest_or_404(session_no, version)
    output = io.StringIO()
    output.write("﻿")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow([
        "清单编号", "清单版本", "清单状态", "布展场次", "入口", "展期", "布展窗口",
        "车次编号", "车牌号", "展品名称", "预约时段", "可入场时刻", "入场状态",
    ])
    for vehicle in manifest["车辆"]:
        writer.writerow([
            manifest["清单编号"], manifest["清单版本"], manifest["清单状态"],
            manifest["场次编号"], manifest["入口"], manifest["展期"], manifest["布展窗口"],
            vehicle.get("车次编号", ""), vehicle.get("车牌号", ""),
            vehicle.get("展品名称", ""), vehicle.get("预约时段", ""),
            vehicle.get("可入场时刻", ""), vehicle.get("入场状态", ""),
        ])
    filename = f"dispatch-{session_no}-{manifest['清单版本']}.csv"
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
