"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class VoucherPayload(BaseModel):
    """领取/重新核验启动凭证的请求体。"""
    检查名称: str
    预定时刻: str
    定时任务: str | None = None
    当前时刻: str | None = None


class RoundPayload(BaseModel):
    """前置任务轮次（日结补算结果）登记。"""
    检查名称: str
    前置任务: str
    轮次: str
    补报时间: str
    调度周期: str | None = None
    运行时间: str | None = None
    结果: str | None = None


class ScheduleRunPayload(BaseModel):
    """定时任务凭启动凭证请求启动。"""
    任务名称: str
    预定时刻: str
    下次执行: str | None = None
    当前时刻: str | None = None


class RecomputePayload(BaseModel):
    """值班员对未启动轮次的依赖待办补算。"""
    说明: str | None = None
