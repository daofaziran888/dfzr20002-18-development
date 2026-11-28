"""布展排期领域服务：只保留当前时段，排期变更联动现场调度清单的展期。"""
from __future__ import annotations
from typing import Any
from app.services.base import BaseModuleService
from app.store import store
from app.services import dispatch as dispatch_engine


class ScheduleService(BaseModuleService):
    MODULE = "schedule"
    ENTITY = "排期计划"
    OPERATION_TERM = "发布排期"
    LIST_FIELDS = ["活动名称", "布展起始", "撤展截止", "值班安排", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["活动名称", "布展起始", "撤展截止"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"发布排期": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []
    RELATED_MODULES = ["transport", "construction", "dispatch"]

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        setup = str(values.get("布展起始", "")).strip()
        teardown = str(values.get("撤展截止", "")).strip()
        if setup and teardown and setup >= teardown:
            errors.append("布展起始日期必须早于撤展截止日期")
        return errors

    def validate_action(self, entry_id: int, action: str) -> tuple[bool, str]:
        if action == "发布排期":
            # 布展排期只保留当前时段：同一时间只能有一份已确认排期。
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return False, "排期计划不存在"
            for row in store.rows(self.MODULE):
                if row.get("id") != entry_id and row.get("status") == "已确认":
                    # 发布新排期时把旧排期转为已撤回，清单展期随之切换。
                    row["status"] = "已撤回"
                    row["pending"] = False
        return True, ""

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        confirmed = [r for r in rows if r.get("status") == "已确认"]
        base["active_schedules"] = len(confirmed)
        base["current_period"] = dispatch_engine.schedule_period()
        return base
