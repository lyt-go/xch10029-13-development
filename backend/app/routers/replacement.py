"""换机批次工作台路由：批次批量移交、测点换机受理表、位移读数设备判定与分账。

注意：本路由必须在 app.routers.resource 的动态 /{module}/{entry_id} 之前注册
（见 app/routers/__init__.py 的 ROUTERS 顺序），否则 /api/replacement/...
会被通用资源路由的两段式动态路径抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import replacement as domain

router = APIRouter(prefix="/api/replacement", tags=["换机批次工作台"])


# ── 请求契约 ──────────────────────────────────────────────────────────────

class LineIn(BaseModel):
    旧设备编号: str
    新设备编号: str | None = None
    新机状态: str | None = None
    计划生效时间: str | None = None
    备注说明: str | None = None


class CreateBatchIn(BaseModel):
    批次编号: str | None = None
    批次类型: str = "整组换机"
    测点编号: str | None = None
    测位名称: str | None = None
    关联隐患点: str | None = None
    办理人: str | None = None
    计划生效时间: str | None = None
    备注说明: str | None = None
    auto_accept: bool = True
    items: list[LineIn] = Field(default_factory=list)


class ConfirmIn(BaseModel):
    effective_time: str | None = None
    line_ids: list[Any] | None = None
    remark: str | None = None


class ReadinessIn(BaseModel):
    ready: bool = True
    note: str | None = None


class SupplementIn(BaseModel):
    设备编号: str
    采集时间: str
    测点编号: str | None = None
    关联隐患点: str | None = None
    水平位移: str | None = None
    垂直位移: str | None = None
    合位移: str | None = None
    方向角: str | None = None
    数据质量: str | None = None
    备注说明: str | None = None


class ActionIn(BaseModel):
    reason: str | None = None
    remark: str | None = None


def _biz(exc: domain.BatchError) -> dict[str, Any]:
    """业务校验失败统一以 200 + ok:false 返回，与通用动作回执约定一致。"""
    return {"ok": False, "message": exc.message, "code": exc.code, "extra": exc.extra}


# ── 总览与测点 ────────────────────────────────────────────────────────────

@router.get("/overview")
def replacement_overview() -> dict[str, Any]:
    return {"ok": True, **domain.overview()}


@router.get("/points")
def list_points() -> dict[str, Any]:
    points = domain.store.rows("measure_point")
    result = []
    for p in points:
        detail = domain.point_detail(p["测点编号"])
        result.append({
            **p,
            "设备数": len(detail["devices"]),
            "批次数": len(detail["batches"]),
            "有效对应数": len(detail["effective_map"]),
            "待办行": [
                {"批次": b.get("批次编号"), "行": ln.get("line_id"), "设备": ln.get("旧设备编号"), "状态": ln.get("行状态")}
                for b in detail["batches"] for ln in b.get("lines", [])
                if ln.get("行状态") in ("等待复校", "冲突未办", "待切换")
            ],
        })
    return {"ok": True, "items": result, "total": len(result)}


@router.get("/points/{ref}")
def point_detail(ref: str) -> dict[str, Any]:
    try:
        return {"ok": True, **domain.point_detail(ref)}
    except domain.BatchError as exc:
        raise HTTPException(status_code=404 if exc.code == "POINT_NOT_FOUND" else 400, detail=exc.message)


# ── 批次 ──────────────────────────────────────────────────────────────────

@router.get("/batches")
def list_batches(status: str | None = None, point: str | None = None, keyword: str | None = None) -> dict[str, Any]:
    items = domain.list_batches(status=status, point=point, keyword=keyword)
    return {"ok": True, "items": items, "total": len(items)}


@router.post("/batches")
def create_batch(payload: CreateBatchIn) -> dict[str, Any]:
    try:
        return domain.create_batch(payload.model_dump())
    except domain.BatchError as exc:
        return _biz(exc)


@router.get("/batches/{ref}")
def batch_detail(ref: str) -> dict[str, Any]:
    try:
        return {"ok": True, **domain.batch_detail(ref)}
    except domain.BatchError as exc:
        raise HTTPException(status_code=404, detail=exc.message)


@router.post("/batches/{ref}/accept")
def accept_batch(ref: str, payload: ActionIn | None = None) -> dict[str, Any]:
    try:
        return domain.accept_batch(ref, payload.model_dump() if payload else {})
    except domain.BatchError as exc:
        return _biz(exc)


@router.post("/batches/{ref}/interrupt")
def interrupt_batch(ref: str, payload: ActionIn | None = None) -> dict[str, Any]:
    try:
        return domain.interrupt_batch(ref, payload.model_dump() if payload else {})
    except domain.BatchError as exc:
        return _biz(exc)


@router.post("/batches/{ref}/resume")
def resume_batch(ref: str, payload: ActionIn | None = None) -> dict[str, Any]:
    try:
        return domain.resume_batch(ref, payload.model_dump() if payload else {})
    except domain.BatchError as exc:
        return _biz(exc)


@router.post("/batches/{ref}/confirm")
def confirm_batch(ref: str, payload: ConfirmIn | None = None) -> dict[str, Any]:
    try:
        body = payload or ConfirmIn()
        return domain.confirm_batch(
            ref,
            effective_time=body.effective_time,
            line_ids=body.line_ids,
            remark=body.remark,
        )
    except domain.BatchError as exc:
        return _biz(exc)


@router.post("/batches/{ref}/lines/{line_ref}/readiness")
def mark_line_ready(ref: str, line_ref: str, payload: ReadinessIn) -> dict[str, Any]:
    try:
        return domain.mark_line_ready(ref, line_ref, ready=payload.ready, note=payload.note)
    except domain.BatchError as exc:
        return _biz(exc)


# ── 测点换机受理表 ────────────────────────────────────────────────────────

@router.get("/forms")
def list_forms(point: str | None = None, batch: str | None = None, status: str | None = None) -> dict[str, Any]:
    items = domain.list_forms(point=point, batch=batch, status=status)
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/points/{ref}/form")
def point_form(ref: str) -> dict[str, Any]:
    try:
        detail = domain.point_detail(ref)
    except domain.BatchError as exc:
        raise HTTPException(status_code=404, detail=exc.message)
    form = {
        "表单名称": "位移监测测点换机受理表",
        "测点编号": detail["point"].get("测点编号"),
        "测位名称": detail["point"].get("测位名称"),
        "关联隐患点": detail["point"].get("关联隐患点"),
        "受理记录": detail["forms"],
        "批次": [
            {"批次编号": b.get("批次编号"), "受理号": b.get("受理号"), "批次类型": b.get("批次类型"),
             "办理人": b.get("办理人"), "受理时间": b.get("受理时间"), "lines": b.get("lines", [])}
            for b in detail["batches"]
        ],
    }
    return {"ok": True, "form": form}


# ── 位移读数设备判定与分账 ────────────────────────────────────────────────

@router.get("/resolve-device")
def resolve_device(
    point: str | None = None,
    device: str | None = None,
    time: str | None = None,
    reported_device: str | None = None,
) -> dict[str, Any]:
    try:
        return {"ok": True, **domain.resolve_device(
            point=point, device=device, time_value=time, reported_device=reported_device)}
    except domain.BatchError as exc:
        raise HTTPException(status_code=400, detail=exc.message)


@router.get("/ledger")
def ledger(point: str) -> dict[str, Any]:
    try:
        return domain.ledger(point)
    except domain.BatchError as exc:
        raise HTTPException(status_code=404 if exc.code == "POINT_NOT_FOUND" else 400, detail=exc.message)


@router.post("/supplement-reading")
def supplement_reading(payload: SupplementIn) -> dict[str, Any]:
    try:
        return domain.supplement_reading(payload.model_dump())
    except domain.BatchError as exc:
        return _biz(exc)
