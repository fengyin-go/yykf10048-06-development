"""启动凭证路由：把依赖检查的核验结论交给定时任务。

固定路径必须在通用资源路由 /api/{module} 之前注册，
否则 /api/dependency/vouchers 会被动态路径抢先匹配。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.schemas import (
    ActionResult,
    RecomputePayload,
    RoundPayload,
    ScheduleRunPayload,
    VoucherPayload,
)
from app.services import service_for
from app.services.dependency import DependencyService
from app.services.schedule import ScheduleService

router = APIRouter(prefix="/api", tags=["启动凭证"])


def dependency_service() -> DependencyService:
    service = service_for("dependency")
    assert isinstance(service, DependencyService)
    return service


def schedule_service() -> ScheduleService:
    service = service_for("schedule")
    assert isinstance(service, ScheduleService)
    return service


@router.get("/dependency/vouchers", response_model=dict)
def list_vouchers(检查名称: str | None = None, 预定时刻: str | None = None) -> dict:
    service = dependency_service()
    items = service.list_vouchers(check_name=检查名称, plan_time=预定时刻)
    return {"items": items, "total": len(items)}


@router.get("/dependency/rounds", response_model=dict)
def list_rounds(检查名称: str | None = None, 前置任务: str | None = None) -> dict:
    service = dependency_service()
    items = service.list_rounds(check_name=检查名称, prerequisite=前置任务)
    return {"items": items, "total": len(items)}


@router.get("/dependency/todos", response_model=dict)
def list_todos(状态: str | None = None) -> dict:
    service = dependency_service()
    items = service.list_todos(status=状态)
    return {"items": items, "total": len(items)}


@router.post("/dependency/rounds", response_model=ActionResult)
def register_round(payload: RoundPayload) -> ActionResult:
    service = dependency_service()
    entry, message = service.register_round(payload.model_dump())
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/dependency/vouchers", response_model=ActionResult)
def issue_voucher(payload: VoucherPayload) -> ActionResult:
    service = dependency_service()
    entry, message = service.issue_voucher(
        payload.model_dump(exclude={"当前时刻"}),
        current_time=payload.当前时刻,
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/dependency/vouchers/{voucher_id}/evaluate", response_model=ActionResult)
def evaluate_voucher(voucher_id: int, payload: VoucherPayload | None = None) -> ActionResult:
    service = dependency_service()
    current_time = payload.当前时刻 if payload is not None else None
    entry, message = service.evaluate_voucher(voucher_id, current_time=current_time)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/dependency/todos/{todo_id}/recompute", response_model=ActionResult)
def recompute_todo(todo_id: int, payload: RecomputePayload | None = None) -> ActionResult:
    service = dependency_service()
    remark = payload.说明 if payload is not None else None
    entry, message = service.recompute_todo(todo_id, remark=remark)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/schedule/run", response_model=ActionResult)
def run_scheduled_task(payload: ScheduleRunPayload) -> ActionResult:
    scheduler = schedule_service()
    entry, message = scheduler.run_with_voucher(
        payload.model_dump(exclude={"当前时刻"}),
        dependency_service(),
        current_time=payload.当前时刻,
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)
