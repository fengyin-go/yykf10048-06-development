"""依赖检查领域服务。

依赖检查除通用登记/确认外，还负责「启动凭证」：
定时任务到点后凭启动凭证确认前置是否匹配，凭证记录实际采用的前置轮次；
前置在超时阈值内未补齐则终止启动，执行结果回写依赖待办，值班员可补算。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 启动凭证状态
VOUCHER_WAITING = "等待中"
VOUCHER_READY = "可启动"
VOUCHER_TIMEOUT = "已超时"
VOUCHER_RUN = "已执行"

# 依赖待办状态
TODO_PENDING = "待回写"
TODO_DONE = "已回写"
TODO_RECOMPUTED = "已补算"

ROW_CHECK = "依赖检查"
ROW_VOUCHER = "启动凭证"
ROW_ROUND = "前置轮次"
ROW_TODO = "依赖待办"


def now_text() -> str:
    return datetime.now().strftime("%H:%M:%S")


def parse_clock(value: Any) -> datetime | None:
    """把 HH:MM[:SS] 文本解析为当天时刻，无法解析时返回 None。"""
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def parse_threshold(value: Any) -> int:
    try:
        return max(int(float(value)), 0)
    except (TypeError, ValueError):
        return 0


def split_prerequisites(value: Any) -> list[str]:
    text = str(value or "")
    for sep in ("、", "，", ",", ";", "；"):
        text = text.replace(sep, "|")
    return [part.strip() for part in text.split("|") if part.strip()]


def round_rank(row: dict[str, Any]) -> tuple[int, str, str]:
    """轮次排序键：先按 R 后数字（R2 晚于 R1），再比调度周期与补报时间。"""
    label = str(row.get("轮次") or "")
    digits = "".join(ch for ch in label if ch.isdigit())
    order = int(digits) if digits else 0
    return order, str(row.get("调度周期") or ""), str(row.get("补报时间") or "")


class DependencyService(BaseModuleService):
    MODULE = "dependency"
    ENTITY = "依赖检查"
    OPERATION_TERM = "检查确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["检查名称", "前置任务", "超时阈值", "失败处理", "负责人", "附注"]
    REQUIRED_FIELDS = ["检查名称", "前置任务", "超时阈值"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"检查确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------------------ 查询
    def _rows_of(self, row_type: str) -> list[dict[str, Any]]:
        return [
            row for row in store.rows(self.MODULE)
            if row.get("记录类型", ROW_CHECK) == row_type
        ]

    def _find_check(self, rows: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
        return next(
            (row for row in rows
             if row.get("记录类型", ROW_CHECK) == ROW_CHECK and row.get("检查名称") == name),
            None,
        )

    def list_vouchers(
        self, *, check_name: str | None = None, plan_time: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = self._rows_of(ROW_VOUCHER)
        if check_name:
            rows = [row for row in rows if row.get("检查名称") == check_name]
        if plan_time:
            rows = [row for row in rows if row.get("预定时刻") == plan_time]
        return rows

    def list_rounds(
        self, *, check_name: str | None = None, prerequisite: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = self._rows_of(ROW_ROUND)
        if check_name:
            rows = [row for row in rows if row.get("检查名称") == check_name]
        if prerequisite:
            rows = [row for row in rows if row.get("前置任务") == prerequisite]
        return rows

    def list_todos(self, *, status: str | None = None) -> list[dict[str, Any]]:
        rows = self._rows_of(ROW_TODO)
        if status:
            rows = [row for row in rows if row.get("状态") == status]
        return rows

    # ------------------------------------------------------------ 前置轮次登记
    def register_round(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """登记一个前置任务轮次结果（日结补算结果），供启动凭证核验采用。"""
        required = ["检查名称", "前置任务", "轮次", "补报时间"]
        missing = [field for field in required if not str(values.get(field) or "").strip()]
        if missing:
            return None, f"缺少必填字段：{'、'.join(missing)}"
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            check = self._find_check(rows, str(values["检查名称"]).strip())
            if check is None:
                return None, f"依赖检查「{values['检查名称']}」不存在，无法登记前置轮次"
            if str(values["前置任务"]).strip() not in split_prerequisites(check.get("前置任务")):
                return None, (
                    f"前置任务「{values['前置任务']}」不属于依赖检查"
                    f"「{check['检查名称']}」配置的前置任务"
                )
            duplicate = next(
                (row for row in rows
                 if row.get("记录类型") == ROW_ROUND
                 and row.get("检查名称") == check["检查名称"]
                 and row.get("前置任务") == str(values["前置任务"]).strip()
                 and row.get("轮次") == str(values["轮次"]).strip()),
                None,
            )
            if duplicate is not None:
                duplicate["补报时间"] = str(values["补报时间"]).strip()
                duplicate["结果"] = str(values.get("结果") or "已补报")
                duplicate["调度周期"] = str(values.get("调度周期") or duplicate.get("调度周期") or "")
                return duplicate, "前置轮次结果已更新"
            entry = {
                "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
                "记录类型": ROW_ROUND,
                "status": "已确认",
                "pending": False,
                "abnormal": False,
                "检查名称": check["检查名称"],
                "前置任务": str(values["前置任务"]).strip(),
                "轮次": str(values["轮次"]).strip(),
                "调度周期": str(values.get("调度周期") or "").strip(),
                "运行时间": str(values.get("运行时间") or "").strip(),
                "补报时间": str(values["补报时间"]).strip(),
                "结果": str(values.get("结果") or "已补报"),
            }
            rows.append(entry)
            return entry, "前置轮次结果已登记"

    # ------------------------------------------------------------ 启动凭证办理
    def _adopt_rounds(
        self, rows: list[dict[str, Any]], check: dict[str, Any], at_time: datetime,
    ) -> tuple[dict[str, str], list[dict[str, Any]], list[str]]:
        """按实际调度周期挑选每个前置在 at_time 前已补报的最新轮次。"""
        adopted: dict[str, str] = {}
        details: list[dict[str, Any]] = []
        missing: list[str] = []
        for name in split_prerequisites(check.get("前置任务")):
            candidates = [
                row for row in rows
                if row.get("记录类型") == ROW_ROUND
                and row.get("检查名称") == check["检查名称"]
                and row.get("前置任务") == name
            ]
            reported = [
                row for row in candidates
                if (report_at := parse_clock(row.get("补报时间"))) is not None
                and report_at <= at_time
            ]
            if not reported:
                missing.append(name)
                continue
            chosen = max(reported, key=round_rank)
            adopted[name] = str(chosen["轮次"])
            details.append({
                "前置任务": name,
                "采用轮次": chosen["轮次"],
                "调度周期": chosen.get("调度周期", ""),
                "补报时间": chosen.get("补报时间", ""),
            })
        return adopted, details, missing

    def _deadline_missing(
        self, rows: list[dict[str, Any]], check: dict[str, Any], deadline: datetime,
    ) -> list[str]:
        """截止时刻仍未补报的前置；截止之后晚到的轮次不能救活已超时的凭证。"""
        _, _, missing = self._adopt_rounds(rows, check, deadline)
        return missing

    def issue_voucher(
        self, values: dict[str, Any], *, current_time: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """办理（领取）启动凭证；同一预定时刻重送请求只发一张凭证。"""
        check_name = str(values.get("检查名称") or "").strip()
        plan_time = str(values.get("预定时刻") or "").strip()
        if not check_name or not plan_time:
            return None, "缺少必填字段：检查名称、预定时刻"
        if parse_clock(plan_time) is None:
            return None, "预定时刻需为 HH:MM 或 HH:MM:SS 格式"
        issue_at = parse_clock(current_time) or parse_clock(plan_time) or datetime.now()
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            check = self._find_check(rows, check_name)
            if check is None:
                return None, f"依赖检查「{check_name}」不存在，无法办理启动凭证"
            existing = next(
                (row for row in rows
                 if row.get("记录类型") == ROW_VOUCHER
                 and row.get("检查名称") == check_name
                 and row.get("预定时刻") == plan_time),
                None,
            )
            if existing is not None:
                # 重送同一预定时刻的启动请求：不新增凭证、不新增下游轮次。
                echo = dict(existing)
                echo["重复请求"] = True
                return echo, f"{plan_time} 的启动凭证已存在，重送请求只记一次执行"
            threshold = parse_threshold(check.get("超时阈值"))
            deadline = issue_at + timedelta(seconds=threshold)
            adopted, details, missing = self._adopt_rounds(rows, check, issue_at)
            status = VOUCHER_READY if not missing else VOUCHER_WAITING
            sequence = sum(
                1 for row in rows
                if row.get("记录类型") == ROW_VOUCHER and row.get("检查名称") == check_name
            ) + 1
            voucher = {
                "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
                "记录类型": ROW_VOUCHER,
                "status": status,
                "pending": status != VOUCHER_READY,
                "abnormal": False,
                "凭证编号": f"VCHR-{check['id']}-{plan_time.replace(':', '')}-{sequence}",
                "检查名称": check_name,
                "关联依赖检查": check["id"],
                "定时任务": str(values.get("定时任务") or "").strip(),
                "预定时刻": plan_time,
                "超时阈值": threshold,
                "前置任务": check.get("前置任务"),
                "采用轮次": adopted,
                "前置轮次明细": details,
                "未就绪前置": missing,
                "状态": status,
                "办理时间": issue_at.strftime("%H:%M:%S"),
                "超时截止": deadline.strftime("%H:%M:%S"),
                "终止时间": "",
                "执行时间": "",
                "下游轮次": "",
            }
            rows.append(voucher)
            # 每个前置生成一条依赖待办，执行结果回写或值班员补算时关闭。
            for name in split_prerequisites(check.get("前置任务")):
                rows.append({
                    "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
                    "记录类型": ROW_TODO,
                    "status": TODO_PENDING,
                    "pending": True,
                    "abnormal": False,
                    "凭证编号": voucher["凭证编号"],
                    "检查名称": check_name,
                    "预定时刻": plan_time,
                    "前置任务": name,
                    "采用轮次": adopted.get(name, ""),
                    "状态": TODO_PENDING,
                    "处理说明": "",
                    "回写时间": "",
                })
            if status == VOUCHER_READY:
                return voucher, f"{plan_time} 启动凭证已核发，前置轮次匹配，可启动下游任务"
            return voucher, (
                f"{plan_time} 启动凭证已登记，前置 {'、'.join(missing)} 未就绪，"
                f"等待截止 {voucher['超时截止']}"
            )

    def _evaluate(
        self, voucher: dict[str, Any], rows: list[dict[str, Any]], at_time: datetime,
    ) -> dict[str, Any]:
        if voucher["状态"] in (VOUCHER_READY, VOUCHER_RUN, VOUCHER_TIMEOUT):
            return voucher
        check = self._find_check(rows, str(voucher["检查名称"]))
        if check is None:
            return voucher
        todos = [
            row for row in rows
            if row.get("记录类型") == ROW_TODO and row.get("凭证编号") == voucher["凭证编号"]
        ]
        adopted, details, missing = self._adopt_rounds(rows, check, at_time)
        # 等待已超过超时阈值：以截止时刻为准判定前置是否就绪，
        # 截止之后晚到的轮次不能再放行，必须终止启动。
        deadline = parse_clock(voucher.get("超时截止"))
        if deadline is not None and at_time > deadline:
            late_missing = self._deadline_missing(rows, check, deadline)
            if late_missing:
                voucher["状态"] = VOUCHER_TIMEOUT
                voucher["status"] = VOUCHER_TIMEOUT
                voucher["终止时间"] = at_time.strftime("%H:%M:%S")
                voucher["abnormal"] = True
                voucher["pending"] = True
                for todo in todos:
                    if todo["状态"] == TODO_PENDING:
                        todo["abnormal"] = True
                        todo["处理说明"] = (
                            f"前置等待超时（截止 {voucher['超时截止']}），"
                            "下游任务未启动，待值班员补算"
                        )
                return voucher
        if not missing:
            voucher["采用轮次"] = adopted
            voucher["前置轮次明细"] = details
            voucher["未就绪前置"] = []
            voucher["状态"] = VOUCHER_READY
            voucher["status"] = VOUCHER_READY
            voucher["pending"] = False
            for todo in todos:
                todo["采用轮次"] = adopted.get(todo["前置任务"], "")
        return voucher

    def evaluate_voucher(
        self, voucher_id: int, *, current_time: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """到点核验：晚到的前置轮次若在阈值内到达则放行，超时则终止启动。"""
        at_time = parse_clock(current_time) or datetime.now()
        with store.edit(self.MODULE):
            voucher = next(
                (row for row in store.rows(self.MODULE)
                 if row.get("记录类型") == ROW_VOUCHER and row.get("id") == voucher_id),
                None,
            )
            if voucher is None:
                return None, f"启动凭证 {voucher_id} 不存在或已归档"
            before = voucher["状态"]
            self._evaluate(voucher, store.rows(self.MODULE), at_time)
            if voucher["状态"] == VOUCHER_TIMEOUT:
                return voucher, "前置等待已超过超时阈值，启动凭证已终止，下游任务不得启动"
            if before != voucher["状态"]:
                return voucher, "前置轮次已补齐，启动凭证转为可启动"
            return voucher, f"启动凭证仍为{voucher['状态']}"

    # ------------------------------------------------------------ 执行结果回写
    def write_back(
        self, voucher: dict[str, Any], *, downstream_round: str, result_text: str,
        execute_at: str,
    ) -> None:
        """定时任务执行完成后回写凭证与依赖待办（须处于 dependency 写事务内）。"""
        voucher["状态"] = VOUCHER_RUN
        voucher["status"] = VOUCHER_RUN
        voucher["pending"] = False
        voucher["abnormal"] = False
        voucher["执行时间"] = execute_at
        voucher["下游轮次"] = downstream_round
        rows = store.rows(self.MODULE)
        for todo in rows:
            if todo.get("记录类型") == ROW_TODO and todo.get("凭证编号") == voucher["凭证编号"]:
                todo["状态"] = TODO_DONE
                todo["status"] = TODO_DONE
                todo["pending"] = False
                todo["abnormal"] = False
                todo["采用轮次"] = voucher["采用轮次"].get(todo["前置任务"], "")
                todo["处理说明"] = result_text
                todo["回写时间"] = execute_at

    def find_voucher_for(
        self, task_name: str, plan_time: str, *, voucher_id: int | None = None,
    ) -> dict[str, Any] | None:
        rows = self._rows_of(ROW_VOUCHER)
        if voucher_id is not None:
            return next((row for row in rows if row.get("id") == voucher_id), None)
        candidates = [
            row for row in rows
            if row.get("预定时刻") == plan_time
            and (not task_name or row.get("定时任务") == task_name)
        ]
        return max(candidates, key=lambda row: int(row.get("id", 0)), default=None)

    # ------------------------------------------------------------ 值班员补算
    def recompute_todo(
        self, todo_id: int, *, remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """值班员对未启动轮次的依赖待办进行补算登记。"""
        with store.edit(self.MODULE):
            todo = next(
                (row for row in store.rows(self.MODULE)
                 if row.get("记录类型") == ROW_TODO and row.get("id") == todo_id),
                None,
            )
            if todo is None:
                return None, f"依赖待办 {todo_id} 不存在或已归档"
            if todo["状态"] == TODO_DONE:
                return None, "该依赖待办已随下游执行回写，无需补算"
            if todo["状态"] == TODO_RECOMPUTED:
                return todo, "该待办已补算，请勿重复操作"
            todo["状态"] = TODO_RECOMPUTED
            todo["status"] = TODO_RECOMPUTED
            todo["pending"] = False
            todo["abnormal"] = False
            todo["回写时间"] = now_text()
            todo["处理说明"] = str(remark or "值班员已对未启动轮次补算").strip()
            return todo, "依赖待办已补算，可在新的预定时刻重新办理启动凭证"
