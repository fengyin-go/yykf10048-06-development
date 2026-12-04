"""定时任务领域服务。

定时任务到点后使用依赖检查模块核发的启动凭证确认能否开始运行：
凭证可启动才执行并回写依赖待办；凭证等待中或已超时则拒绝启动。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.dependency import (
    VOUCHER_READY,
    VOUCHER_RUN,
    VOUCHER_TIMEOUT,
    VOUCHER_WAITING,
    DependencyService,
    parse_clock,
)
from app.store import store


class ScheduleService(BaseModuleService):
    MODULE = "schedule"
    ENTITY = "定时任务"
    OPERATION_TERM = "任务确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["任务名称", "cron表达式", "上次执行", "下次执行", "负责人", "附注"]
    REQUIRED_FIELDS = ["任务名称", "cron表达式", "上次执行"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"任务确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def run_with_voucher(
        self,
        values: dict[str, Any],
        dependency: DependencyService,
        *,
        current_time: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """定时任务凭启动凭证启动：核验、执行并把结果回写依赖待办。

        同一预定时刻的重送请求只对应一个下游轮次：凭证已执行则原样返回。
        """
        task_name = str(values.get("任务名称") or "").strip()
        plan_time = str(values.get("预定时刻") or "").strip()
        if not task_name or not plan_time:
            return None, "缺少必填字段：任务名称、预定时刻"
        at_time = parse_clock(current_time) or datetime.now()
        with store.edit_many(self.MODULE, dependency.MODULE):
            task = next(
                (row for row in store.rows(self.MODULE)
                 if row.get("任务名称") == task_name),
                None,
            )
            if task is None:
                return None, f"定时任务「{task_name}」不存在"
            voucher = dependency.find_voucher_for(task_name, plan_time)
            if voucher is None:
                return None, (
                    f"定时任务「{task_name}」在 {plan_time} 没有启动凭证，"
                    "依赖检查结论未送达，禁止启动"
                )
            # 先按当前时刻核验等待中的凭证（晚到前置/超时终止）。
            if voucher["状态"] == VOUCHER_WAITING:
                dependency._evaluate(voucher, store.rows(dependency.MODULE), at_time)
            if voucher["状态"] == VOUCHER_RUN:
                echo = dict(voucher)
                echo["重复请求"] = True
                return echo, (
                    f"{plan_time} 的下游轮次 {voucher.get('下游轮次')} 已执行，"
                    "重送请求只记一次执行"
                )
            if voucher["状态"] == VOUCHER_TIMEOUT:
                return None, (
                    f"启动凭证 {voucher['凭证编号']} 已因前置等待超时终止，"
                    "下游任务不得启动，请值班员补算后重新办理"
                )
            if voucher["状态"] != VOUCHER_READY:
                return None, f"启动凭证状态为{voucher['状态']}，暂不能启动"
            # 凭证可启动：执行任务，下游轮次按预定时刻生成并写回凭证。
            run_count = int(task.get("执行次数") or 0) + 1
            task["执行次数"] = run_count
            task["上次执行"] = at_time.strftime("%H:%M:%S")
            task["下次执行"] = str(values.get("下次执行") or task.get("下次执行") or "")
            downstream_round = f"{plan_time}-R{run_count}"
            execute_at = at_time.strftime("%H:%M:%S")
            dependency.write_back(
                voucher,
                downstream_round=downstream_round,
                result_text=(
                    f"定时任务「{task_name}」于 {execute_at} 凭凭证"
                    f"{voucher['凭证编号']} 执行完成"
                ),
                execute_at=execute_at,
            )
            return voucher, (
                f"定时任务「{task_name}」已凭凭证 {voucher['凭证编号']} 启动，"
                f"下游轮次 {downstream_round}，执行结果已回写依赖待办"
            )
