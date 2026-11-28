"""布展场次领域服务：场次是门岗验放的时间依据，布展排期只保留当前时段。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import dispatch as dispatch_engine
from app.store import store


class DispatchSessionService(BaseModuleService):
    MODULE = "dispatch_session"
    ENTITY = "布展场次"
    OPERATION_TERM = "开通场次"
    LIST_FIELDS = ["场次编号", "场次名称", "展期", "入口", "开放起始", "开放截止", "当前版本",
                   "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["场次编号", "场次名称", "入口", "开放起始", "开放截止"]
    STATUS_ORDER = ["草稿", "待确认", "当前有效", "已关闭"]
    ACTION_RULES = {"开通场次": "当前有效", "提交确认": "待确认", "关闭场次": "已关闭"}
    NEGATIVE_ACTIONS = []
    RELATED_MODULES = ["dispatch", "transport", "schedule"]

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        session_no = str(values.get("场次编号", "")).strip()
        if session_no and dispatch_engine.find_session(session_no) is not None:
            errors.append(f"场次编号 {session_no} 已存在")
        start = dispatch_engine._minutes(str(values.get("开放起始", "")))
        end = dispatch_engine._minutes(str(values.get("开放截止", "")))
        if start is None:
            errors.append("开放起始必须是 HH:MM")
        if end is None:
            errors.append("开放截止必须是 HH:MM")
        if start is not None and end is not None and start >= end:
            errors.append("开放起始必须早于开放截止")
        return errors

    def validate_action(self, entry_id: int, action: str) -> tuple[bool, str]:
        if action == "开通场次":
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return False, "布展场次不存在"
            if not entry.get("展期"):
                entry["展期"] = dispatch_engine.schedule_period()
            if dispatch_engine.find_session(str(entry.get("场次编号", ""))) is None:
                return False, "场次编号无效"
        return True, ""

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        base["active_sessions"] = [r.get("场次编号") for r in rows if r.get("status") == "当前有效"]
        return base
