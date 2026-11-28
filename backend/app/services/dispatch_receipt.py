"""放行回执领域服务：同一场次同一车次只签发一次，重复报到查回原回执。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import dispatch as dispatch_engine
from app.store import store


class DispatchReceiptService(BaseModuleService):
    MODULE = "dispatch_receipt"
    ENTITY = "放行回执"
    OPERATION_TERM = "补打回执"
    LIST_FIELDS = ["回执编号", "场次编号", "车次编号", "车牌号", "展品名称",
                   "清单编号", "清单版本", "核销时刻", "操作人"]
    REQUIRED_FIELDS = ["回执编号", "场次编号", "车次编号"]
    STATUS_ORDER = ["草稿", "待确认", "已放行", "已撤销"]
    ACTION_RULES = {"补打回执": "已放行", "提交确认": "待确认", "撤销回执": "已撤销"}
    NEGATIVE_ACTIONS = []
    RELATED_MODULES = ["dispatch", "dispatch_session", "transport"]

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        session_no = str(values.get("场次编号", "")).strip()
        vehicle_no = str(values.get("车次编号", "")).strip()
        if session_no and dispatch_engine.find_session(session_no) is None:
            errors.append(f"布展场次 {session_no} 不存在")
        if vehicle_no and dispatch_engine.find_transport(vehicle_no) is None:
            errors.append(f"车次 {vehicle_no} 不存在")
        if session_no and vehicle_no and dispatch_engine.find_receipt(session_no, vehicle_no):
            errors.append(f"车次 {vehicle_no} 在场次 {session_no} 已有回执，不能重复签发")
        return errors

    def validate_action(self, entry_id: int, action: str) -> tuple[bool, str]:
        if action == "补打回执":
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return False, "放行回执不存在"
        return True, ""
