# 启动凭证（依赖检查 → 定时任务）跨模块测试
import threading

import pytest

from app.routers import startup as startup_router
from app.schemas import (
    RecomputePayload,
    RoundPayload,
    ScheduleRunPayload,
    VoucherPayload,
)
from app.services import SERVICES
from app.services.dependency import (
    ROW_CHECK,
    ROW_ROUND,
    ROW_TODO,
    ROW_VOUCHER,
    VOUCHER_READY,
    VOUCHER_RUN,
    VOUCHER_TIMEOUT,
    VOUCHER_WAITING,
    DependencyService,
)
from app.services.schedule import ScheduleService
from app.store import store


@pytest.fixture
def services():
    """每个用例只清理自己新增的记录，并把可能被改动的种子行还原。"""
    dep: DependencyService = SERVICES["dependency"]
    sch: ScheduleService = SERVICES["schedule"]
    touched = [dep.MODULE, sch.MODULE]
    baseline = {
        module: [dict(row) for row in store.rows(module)]
        for module in touched
    }
    yield dep, sch
    with store.edit_many(*touched) as records:
        for module in touched:
            keep_ids = {row["id"] for row in baseline[module]}
            records[module][:] = [
                dict(row) for row in baseline[module]
                if row["id"] in keep_ids
            ]


def make_check_and_task(dep, sch, *, threshold="30"):
    check, missing = dep.create_entry({
        "检查名称": "09:00报表核验",
        "前置任务": "日结A、日结B",
        "超时阈值": threshold,
        "失败处理": "终止启动",
        "负责人": "值班员",
    })
    assert missing == [] and check is not None
    task, missing = sch.create_entry({
        "任务名称": "09:00报表任务",
        "cron表达式": "0 9 * * *",
        "上次执行": "—",
        "下次执行": "09:00",
        "负责人": "调度员",
    })
    assert missing == [] and task is not None
    return check, task


def test_adopted_round_recorded_when_two_prerequisite_rounds(services):
    """R1 先运行、R2 后补报：凭证必须记录实际采用的前置轮次。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    # 09:00 前只有 R1 的结果
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "调度周期": "2026-12-04", "补报时间": "08:50:00"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "调度周期": "2026-12-04", "补报时间": "08:51:00"})
    voucher, message = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    assert voucher["状态"] == VOUCHER_READY
    # 查得到实际选用的轮次：此刻是 R1
    assert voucher["采用轮次"] == {"日结A": "R1", "日结B": "R1"}
    assert {item["采用轮次"] for item in voucher["前置轮次明细"]} == {"R1"}

    # 两轮日结补算：R1 先运行，R2 更晚才补报结果
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R2", "调度周期": "2026-12-04", "补报时间": "09:02:00"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R2", "调度周期": "2026-12-04", "补报时间": "09:03:00"})
    # 09:20 重新办理的凭证按实际调度周期采用最新轮次 R2
    voucher2, _ = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:20", "定时任务": "09:00报表任务"},
        current_time="09:20:00",
    )
    assert voucher2["采用轮次"] == {"日结A": "R2", "日结B": "R2"}
    assert {item["采用轮次"] for item in voucher2["前置轮次明细"]} == {"R2"}
    assert "R2" in str(voucher2["前置轮次明细"])


def test_late_prerequisite_beyond_threshold_blocks_startup(services):
    """另一份前置晚 40 秒到达、阈值 30 秒：报表 09:10 没有启动。"""
    dep, sch = services
    make_check_and_task(dep, sch, threshold="30")
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "调度周期": "2026-12-04", "补报时间": "08:55:00"})
    voucher, _ = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    assert voucher["状态"] == VOUCHER_WAITING
    assert voucher["未就绪前置"] == ["日结B"]
    assert voucher["超时截止"] == "09:00:30"

    # 日结B 晚 40 秒（超过 30 秒阈值）才补报
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "调度周期": "2026-12-04", "补报时间": "09:00:40"})
    # 09:10 定时任务凭凭证启动：超时的前置等待不能开始执行下游任务
    result, message = sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:00"}, dep, current_time="09:10:00",
    )
    assert result is None
    assert "超时" in message and "不得启动" in message

    refreshed = dep.get_entry(voucher["id"])
    assert refreshed["状态"] == VOUCHER_TIMEOUT
    assert refreshed["终止时间"] == "09:10:00"
    assert refreshed["abnormal"] is True
    # 依赖待办保留，等待值班员处理，且未产生任何下游轮次
    todos = dep.list_todos()
    assert len(todos) == 2
    assert all(todo["状态"] == "待回写" for todo in todos)
    assert all(todo["abnormal"] for todo in todos)


def test_within_threshold_late_arrival_releases_voucher(services):
    """晚到但没超过阈值：重新核验后凭证转为可启动，定时任务可以执行。"""
    dep, sch = services
    make_check_and_task(dep, sch, threshold="30")
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:58:00"})
    voucher, _ = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    # 日结B 晚 20 秒到达，阈值 30 秒内
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "补报时间": "09:00:20"})
    evaluated, message = dep.evaluate_voucher(voucher["id"], current_time="09:00:25")
    assert evaluated["状态"] == VOUCHER_READY
    assert evaluated["采用轮次"]["日结B"] == "R1"
    result, _ = sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:00"}, dep, current_time="09:00:26",
    )
    assert result["状态"] == VOUCHER_RUN
    assert result["下游轮次"] == "09:00-R1"


def test_reissue_and_retry_only_record_one_execution(services):
    """重送同一预定时刻的启动请求只记一次执行，重试只对应一个下游轮次。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:50:00"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "补报时间": "08:51:00"})
    # 更新日结结果与领取 09:00 启动凭证之后再重送：只返回同一张凭证
    first, _ = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    again, message = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    assert again["重复请求"] is True
    assert again["id"] == first["id"]
    assert "只记一次" in message
    vouchers = dep.list_vouchers(plan_time="09:00")
    assert len(vouchers) == 1

    # 定时任务执行一次后，重试 09:00 请求不再产生新的下游轮次
    run1, _ = sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:00"}, dep, current_time="09:01:00",
    )
    assert run1["下游轮次"] == "09:00-R1"
    run2, message2 = sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:00"}, dep, current_time="09:02:00",
    )
    assert run2["重复请求"] is True
    assert run2["下游轮次"] == "09:00-R1"
    assert "只记一次" in message2
    # 依赖待办只回写一次
    todos = [todo for todo in dep.list_todos() if todo["预定时刻"] == "09:00"]
    assert len(todos) == 2
    assert all(todo["状态"] == "已回写" for todo in todos)


def test_operator_recompute_then_new_voucher_at_0920_runs(services):
    """前置恢复后为 09:20 重新办理，定时任务能执行并回查新一轮凭证。"""
    dep, sch = services
    make_check_and_task(dep, sch, threshold="30")
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:55:00"})
    dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "补报时间": "09:00:40"})
    # 09:10 超时，启动被终止
    blocked, _ = sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:00"}, dep, current_time="09:10:00",
    )
    assert blocked is None
    # 值班员对未启动轮次补算
    pending_todo = next(
        todo for todo in dep.list_todos(status="待回写") if todo["前置任务"] == "日结B"
    )
    recomputed, message = dep.recompute_todo(pending_todo["id"], remark="手工补算完成")
    assert recomputed["状态"] == "已补算"
    assert "补算" in message

    # 前置恢复后 09:20 重新办理
    voucher, _ = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:20", "定时任务": "09:00报表任务"},
        current_time="09:20:00",
    )
    assert voucher["状态"] == VOUCHER_READY
    # 定时任务侧能回查到新一轮凭证并执行
    found = dep.find_voucher_for("09:00报表任务", "09:20")
    assert found["凭证编号"] == voucher["凭证编号"]
    run, message = sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:20"}, dep, current_time="09:20:05",
    )
    assert run["状态"] == VOUCHER_RUN
    assert run["下游轮次"] == "09:20-R1"
    assert "回写依赖待办" in message
    new_todos = [todo for todo in dep.list_todos() if todo["预定时刻"] == "09:20"]
    assert all(todo["状态"] == "已回写" for todo in new_todos)


def test_task_without_voucher_is_rejected(services):
    """没有启动凭证时，定时任务不能自行开始运行。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    result, message = sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:00"}, dep, current_time="09:00:00",
    )
    assert result is None
    assert "没有启动凭证" in message


def test_voucher_rows_are_listable_and_typed(services):
    """凭证/轮次/待办与普通依赖检查记录共存，列表可按类型与时刻检索。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:50:00"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "补报时间": "08:51:00"})
    dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    all_rows = store.rows(dep.MODULE)
    assert any(row.get("记录类型", ROW_CHECK) == ROW_CHECK for row in all_rows)
    assert sum(1 for row in all_rows if row.get("记录类型") == ROW_ROUND) == 2
    assert sum(1 for row in all_rows if row.get("记录类型") == ROW_VOUCHER) == 1
    assert sum(1 for row in all_rows if row.get("记录类型") == ROW_TODO) == 2
    assert len(dep.list_vouchers(check_name="09:00报表核验")) == 1
    # 凭证已核发但定时任务尚未执行：待办保持待回写
    assert len(dep.list_todos(status="待回写")) == 2
    assert len(dep.list_todos(status="已回写")) == 0
    sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:00"}, dep, current_time="09:01:00",
    )
    assert len(dep.list_todos(status="已回写")) == 2


# ---------------------------------------------------------------- 乱序补报
def test_out_of_order_reports_adopt_by_round_not_arrival(services):
    """R1 先运行却在 R2 之后才补报结果：按轮次（调度周期）采用，不按到达先后。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    # R2 先补报（09:02），R1 更晚才补报（09:04）——运行顺序与补报顺序相反
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R2", "调度周期": "2026-12-04", "补报时间": "09:02:00"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R2", "调度周期": "2026-12-04", "补报时间": "09:02:30"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "调度周期": "2026-12-04", "补报时间": "09:04:00"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "调度周期": "2026-12-04", "补报时间": "09:04:30"})
    voucher, _ = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:10", "定时任务": "09:00报表任务"},
        current_time="09:10:00",
    )
    # 即使 R1 的补报时间更晚，凭证仍按调度周期采用更高轮次 R2
    assert voucher["状态"] == VOUCHER_READY
    assert voucher["采用轮次"] == {"日结A": "R2", "日结B": "R2"}
    detail_a = next(item for item in voucher["前置轮次明细"] if item["前置任务"] == "日结A")
    assert detail_a["采用轮次"] == "R2" and detail_a["补报时间"] == "09:02:00"


def test_voucher_issued_before_later_round_keeps_adopted_round(services):
    """凭证核发时采用 R1，后续 R2 补报不改变已核发凭证记录的实际轮次。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:50:00"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "补报时间": "08:51:00"})
    voucher, _ = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    assert voucher["采用轮次"] == {"日结A": "R1", "日结B": "R1"}
    # 09:00 凭证之后才出现的 R2 不能改写这张凭证实际采用的轮次
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R2", "补报时间": "09:05:00"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R2", "补报时间": "09:05:30"})
    refreshed = dep.get_entry(voucher["id"])
    assert refreshed["采用轮次"] == {"日结A": "R1", "日结B": "R1"}


# ---------------------------------------------------------------- 超时边界
def test_arrival_exactly_at_deadline_still_releases(services):
    """前置恰在超时截止时刻（09:00:30）补报：未超过阈值，凭证可启动。"""
    dep, sch = services
    make_check_and_task(dep, sch, threshold="30")
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:58:00"})
    voucher, _ = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "补报时间": "09:00:30"})
    evaluated, _ = dep.evaluate_voucher(voucher["id"], current_time="09:00:30")
    assert evaluated["状态"] == VOUCHER_READY


def test_arrival_one_second_past_deadline_terminates(services):
    """前置晚到一秒越过截止（09:00:31）：超过阈值，凭证终止且不可恢复。"""
    dep, sch = services
    make_check_and_task(dep, sch, threshold="30")
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:58:00"})
    voucher, _ = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "补报时间": "09:00:31"})
    evaluated, message = dep.evaluate_voucher(voucher["id"], current_time="09:00:31")
    assert evaluated["状态"] == VOUCHER_TIMEOUT
    assert "终止" in message
    # 终态不可逆：之后再次核验不会被晚到轮次救活
    again, _ = dep.evaluate_voucher(voucher["id"], current_time="09:30:00")
    assert again["状态"] == VOUCHER_TIMEOUT
    # 定时任务侧同样拒绝
    result, _ = sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:00"}, dep, current_time="09:30:00",
    )
    assert result is None


def test_waiting_voucher_cannot_start_downstream(services):
    """凭证仍在等待中：定时任务不能开始执行，且不产生下游轮次。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:58:00"})
    voucher, _ = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    assert voucher["状态"] == VOUCHER_WAITING
    # 阈值内（截止 09:00:30 之前）尝试启动：前置未齐，仍不能执行
    result, message = sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:00"}, dep, current_time="09:00:10",
    )
    assert result is None
    assert "暂不能启动" in message
    assert dep.get_entry(voucher["id"])["状态"] == VOUCHER_WAITING
    assert dep.get_entry(voucher["id"])["下游轮次"] == ""


# ---------------------------------------------------------------- 并发幂等
def test_concurrent_voucher_requests_create_one_voucher(services):
    """更新日结结果与领取 09:00 凭证同时进行：并发请求只核发一张凭证。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:50:00"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "补报时间": "08:51:00"})
    results: list = []
    errors: list = []

    def request_worker() -> None:
        try:
            entry, _ = dep.issue_voucher(
                {"检查名称": "09:00报表核验", "预定时刻": "09:00",
                 "定时任务": "09:00报表任务"},
                current_time="09:00:00",
            )
            results.append(entry)
        except Exception as exc:  # pragma: no cover - 仅用于暴露并发问题
            errors.append(exc)

    threads = [threading.Thread(target=request_worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    assert len(results) == 8
    assert len(dep.list_vouchers(plan_time="09:00")) == 1
    assert len({entry["id"] for entry in results}) == 1


def test_concurrent_schedule_runs_produce_one_downstream_round(services):
    """定时任务并发重试 09:00：只有一个下游轮次，其余请求标记为重送。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:50:00"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "补报时间": "08:51:00"})
    dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    outcomes: list = []

    def run_worker() -> None:
        entry, _ = sch.run_with_voucher(
            {"任务名称": "09:00报表任务", "预定时刻": "09:00"},
            dep, current_time="09:01:00",
        )
        outcomes.append(entry)

    threads = [threading.Thread(target=run_worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    executed = [entry for entry in outcomes if entry and not entry.get("重复请求")]
    duplicates = [entry for entry in outcomes if entry and entry.get("重复请求")]
    assert len(executed) == 1
    assert len(duplicates) == 7
    assert {entry["下游轮次"] for entry in outcomes} == {"09:00-R1"}
    assert len([todo for todo in dep.list_todos() if todo["预定时刻"] == "09:00"]) == 2


# ---------------------------------------------------------------- 校验与护栏
def test_register_round_validation_and_upsert(services):
    """轮次登记：缺字段/未知检查/非配置前置都拒绝；同轮次重送走更新而非新增。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    entry, message = dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A"})
    assert entry is None and "缺少必填字段" in message
    entry, message = dep.register_round(
        {"检查名称": "不存在的核验", "前置任务": "日结A", "轮次": "R1", "补报时间": "08:00:00"})
    assert entry is None and "不存在" in message
    entry, message = dep.register_round(
        {"检查名称": "09:00报表核验", "前置任务": "日结X", "轮次": "R1", "补报时间": "08:00:00"})
    assert entry is None and "不属于" in message

    first, _ = dep.register_round(
        {"检查名称": "09:00报表核验", "前置任务": "日结A", "轮次": "R1", "补报时间": "08:50:00"})
    updated, message = dep.register_round(
        {"检查名称": "09:00报表核验", "前置任务": "日结A", "轮次": "R1",
         "补报时间": "08:55:00", "结果": "重算成功"})
    assert updated["id"] == first["id"] and "更新" in message
    assert updated["补报时间"] == "08:55:00" and updated["结果"] == "重算成功"
    assert len(dep.list_rounds(check_name="09:00报表核验")) == 1


def test_issue_voucher_validation(services):
    """凭证办理：缺字段、时刻格式错误、未知依赖检查都拒绝。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    entry, message = dep.issue_voucher({"检查名称": "09:00报表核验", "预定时刻": ""})
    assert entry is None and "缺少必填字段" in message
    entry, message = dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "早上九点"})
    assert entry is None and "HH:MM" in message
    entry, message = dep.issue_voucher(
        {"检查名称": "不存在的核验", "预定时刻": "09:00"})
    assert entry is None and "不存在" in message


def test_recompute_guard_rails(services):
    """补算护栏：已回写待办不能补算，重复补算只幂等返回。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:50:00"})
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结B",
                        "轮次": "R1", "补报时间": "08:51:00"})
    dep.issue_voucher(
        {"检查名称": "09:00报表核验", "预定时刻": "09:00", "定时任务": "09:00报表任务"},
        current_time="09:00:00",
    )
    sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:00"}, dep, current_time="09:01:00",
    )
    done_todo = next(todo for todo in dep.list_todos() if todo["前置任务"] == "日结A")
    entry, message = dep.recompute_todo(done_todo["id"])
    assert entry is None and "无需补算" in message

    # 超时场景产生的待办可以补算，且重复补算幂等：另建一份前置永不补报的检查
    dep.create_entry({
        "检查名称": "10:00报表核验", "前置任务": "日结A、日结C", "超时阈值": "30",
        "失败处理": "终止启动", "负责人": "值班员",
    })
    dep.register_round({"检查名称": "10:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "09:55:00"})
    dep.issue_voucher(
        {"检查名称": "10:00报表核验", "预定时刻": "10:00", "定时任务": "09:00报表任务"},
        current_time="10:00:00",
    )
    blocked, _ = sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "10:00"}, dep, current_time="10:01:00",
    )
    assert blocked is None
    pending_todo = next(
        todo for todo in dep.list_todos(status="待回写") if todo["预定时刻"] == "10:00"
    )
    first, message = dep.recompute_todo(pending_todo["id"], remark="补算")
    assert first["状态"] == "已补算"
    again, message = dep.recompute_todo(pending_todo["id"])
    assert again["状态"] == "已补算" and "已补算" in message


def test_run_rejects_unknown_task_and_missing_plan_voucher(services):
    """定时任务侧：未知任务名拒绝；无凭证的预定时刻拒绝。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    entry, message = sch.run_with_voucher(
        {"任务名称": "不存在的任务", "预定时刻": "09:00"}, dep, current_time="09:00:00",
    )
    assert entry is None and "不存在" in message
    entry, message = sch.run_with_voucher(
        {"任务名称": "09:00报表任务", "预定时刻": "09:00"}, dep, current_time="09:00:00",
    )
    assert entry is None and "没有启动凭证" in message


# ---------------------------------------------------------------- HTTP 路由层
def test_startup_router_endpoints(services):
    """固定路由在通用资源路由之前注册，凭证/轮次/待办/启动端点端到端可用。"""
    dep, sch = services
    make_check_and_task(dep, sch)
    dep.register_round({"检查名称": "09:00报表核验", "前置任务": "日结A",
                        "轮次": "R1", "补报时间": "08:55:00"})

    waiting = startup_router.issue_voucher(VoucherPayload(
        检查名称="09:00报表核验", 预定时刻="09:00",
        定时任务="09:00报表任务", 当前时刻="09:00:00",
    ))
    assert waiting.ok and waiting.entry["状态"] == VOUCHER_WAITING
    voucher_id = waiting.entry["id"]

    # 前置晚 40 秒、阈值 30 秒：09:10 启动被终止
    registered = startup_router.register_round(RoundPayload(
        检查名称="09:00报表核验", 前置任务="日结B", 轮次="R1", 补报时间="09:00:40",
    ))
    assert registered.ok
    blocked = startup_router.run_scheduled_task(ScheduleRunPayload(
        任务名称="09:00报表任务", 预定时刻="09:00", 当前时刻="09:10:00",
    ))
    assert not blocked.ok and "超时" in blocked.message

    todos = startup_router.list_todos(状态="待回写")
    assert todos["total"] == 2
    todo_b = next(item for item in todos["items"] if item["前置任务"] == "日结B")
    recomputed = startup_router.recompute_todo(
        todo_b["id"], RecomputePayload(说明="手工补算"))
    assert recomputed.ok and recomputed.entry["状态"] == "已补算"

    # 09:20 重新办理并执行，能回查新一轮凭证
    renewed = startup_router.issue_voucher(VoucherPayload(
        检查名称="09:00报表核验", 预定时刻="09:20",
        定时任务="09:00报表任务", 当前时刻="09:20:00",
    ))
    assert renewed.ok and renewed.entry["状态"] == VOUCHER_READY
    assert startup_router.list_vouchers(预定时刻="09:20")["total"] == 1
    ran = startup_router.run_scheduled_task(ScheduleRunPayload(
        任务名称="09:00报表任务", 预定时刻="09:20", 当前时刻="09:20:05",
    ))
    assert ran.ok and ran.entry["下游轮次"] == "09:20-R1"
    # 重送幂等
    retried = startup_router.run_scheduled_task(ScheduleRunPayload(
        任务名称="09:00报表任务", 预定时刻="09:20", 当前时刻="09:20:06",
    ))
    assert retried.entry["重复请求"] is True
    # evaluate 与 rounds 查询端点
    evaluated = startup_router.evaluate_voucher(voucher_id, VoucherPayload(
        检查名称="09:00报表核验", 预定时刻="09:00", 当前时刻="09:30:00",
    ))
    assert evaluated.entry["状态"] == VOUCHER_TIMEOUT
    assert startup_router.list_rounds(检查名称="09:00报表核验")["total"] == 2
