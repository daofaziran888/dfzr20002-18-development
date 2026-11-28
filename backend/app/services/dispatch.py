"""现场调度清单引擎：布展窗口 + 已排车辆 → 门岗到场核销清单。

业务约束：
1. 布展排期只保留当前时段，清单上的展期取自当前生效排期。
2. 现场调度清单按布展场次生成，运输单按场次收车；清单写明展期与可入场运输单。
3. 门岗只能用当前有效版本的清单验放，且只能验放本场次列名的车次。
4. 入口开通时刻调整会产生同一场次的新版本清单，旧版本立即失效但留档追溯。
5. 同一车次在同一场次的放行回执只签发一次：无论拿旧表还是新表重复报到，
   都识别为重复提交并查回原回执，不重复计次。
"""
from __future__ import annotations

import copy
from typing import Any

from app.store import store
from app.services.base import BaseModuleService

# 清单场景固定在布展首日，门岗核销时刻用 HH:MM 表示。
DISPATCH_DATE = "2026-09-10"
CURRENT = "当前有效"
SUPERSEDED = "已替代"

CREDENTIAL_READY = "可入场"
CREDENTIAL_DELAYED = "推迟"
CREDENTIAL_STAMPED = "已核销"
CREDENTIAL_CLOSED = "已过窗"


# ---------- 小工具 ----------

def _minutes(value: str) -> int | None:
    """把 HH:MM 转成分钟数；格式不合法返回 None。"""
    text = str(value or "").strip()
    if ":" not in text:
        return None
    hour_text, minute_text = text.split(":", 1)
    try:
        hour = int(hour_text)
        minute = int(minute_text)
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour * 60 + minute


def _hhmm(total_minutes: int) -> str:
    return f"{total_minutes // 60:02d}:{total_minutes % 60:02d}"


def _stamp_moment(at: str) -> str:
    return f"{DISPATCH_DATE}T{at}:00"


def current_schedule() -> dict[str, Any] | None:
    """布展排期只保留当前时段：优先取已确认的最新一条。"""
    confirmed = [row for row in store.rows("schedule") if row.get("status") == "已确认"]
    if not confirmed:
        confirmed = list(store.rows("schedule"))
    if not confirmed:
        return None
    return sorted(confirmed, key=lambda row: str(row.get("布展起始", "")), reverse=True)[0]


def schedule_period() -> str:
    """清单上印的展期，始终跟当前生效排期一致。"""
    schedule = current_schedule()
    if schedule is None:
        return ""
    return f"{schedule.get('布展起始', '')} ~ {schedule.get('撤展截止', '')}"


# ---------- 场次与清单 ----------

def find_session(session_no: str) -> dict[str, Any] | None:
    for row in store.rows("dispatch_session"):
        if str(row.get("场次编号", "")) == session_no:
            return row
    return None


def find_transport(vehicle_no: str) -> dict[str, Any] | None:
    for row in store.rows("transport"):
        if str(row.get("车次编号", "")) == vehicle_no:
            return row
    return None


def session_manifests(session_no: str) -> list[dict[str, Any]]:
    rows = [
        row for row in store.rows("dispatch")
        if str(row.get("布展场次", "")) == session_no
    ]
    return sorted(rows, key=lambda row: int(row.get("版本号", 0)), reverse=True)


def current_manifest(session_no: str) -> dict[str, Any] | None:
    for row in session_manifests(session_no):
        if row.get("status") == CURRENT:
            return row
    return None


def find_manifest(session_no: str, version: str | None) -> dict[str, Any] | None:
    manifests = session_manifests(session_no)
    if version is None or not str(version).strip():
        return current_manifest(session_no)
    wanted = str(version).strip().upper()
    for row in manifests:
        if str(row.get("清单版本", "")).upper() == wanted:
            return row
    return None


def _manifest_vehicle_codes(manifest: dict[str, Any]) -> list[str]:
    snapshot = manifest.get("车辆快照") or []
    if snapshot:
        return [str(item.get("车次编号", "")) for item in snapshot if item.get("车次编号")]
    raw = str(manifest.get("可入场运输单", ""))
    return [code.strip() for code in raw.split(",") if code.strip()]


def _manifest_vehicles(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """清单车辆明细：优先用生成时的车辆快照，快照缺失时按运输单重建。"""
    snapshot = manifest.get("车辆快照") or []
    if snapshot:
        return [copy.deepcopy(item) for item in snapshot]
    vehicles: list[dict[str, Any]] = []
    for code in _manifest_vehicle_codes(manifest):
        transport = find_transport(code)
        if transport is None:
            continue
        vehicles.append(_vehicle_entry(transport, str(manifest.get("开放起始", "00:00"))))
    return vehicles


def _vehicle_entry(transport: dict[str, Any], open_start: str) -> dict[str, Any]:
    appointment = str(transport.get("预约时段", "")).strip()
    appointment_min = _minutes(appointment)
    open_min = _minutes(open_start) or 0
    effective_min = max(appointment_min if appointment_min is not None else open_min, open_min)
    delayed = appointment_min is not None and appointment_min < open_min
    return {
        "车次编号": str(transport.get("车次编号", "")),
        "车牌号": str(transport.get("车牌号", "")),
        "展品名称": str(transport.get("展品名称", "")),
        "预约时段": appointment,
        "可入场时刻": _hhmm(effective_min),
        "入场状态": "推迟" if delayed else "按时",
    }


def _build_snapshot(session_no: str, open_start: str, vehicle_codes: list[str]) -> list[dict[str, Any]]:
    snapshot: list[dict[str, Any]] = []
    for code in vehicle_codes:
        transport = find_transport(code)
        if transport is None:
            continue
        if str(transport.get("所属场次", "")) != session_no:
            continue
        snapshot.append(_vehicle_entry(transport, open_start))
    snapshot.sort(key=lambda item: (item.get("可入场时刻", ""), item.get("车次编号", "")))
    return snapshot


def manifest_payload(session_no: str, version: str | None = None) -> dict[str, Any]:
    """门岗打开某一份清单时看到的完整内容。"""
    session = find_session(session_no)
    if session is None:
        return {"ok": False, "reason": f"布展场次 {session_no} 不存在"}

    manifest = find_manifest(session_no, version)
    if manifest is None:
        target = version or "当前版本"
        return {"ok": False, "reason": f"场次 {session_no} 没有清单版本 {target}"}

    vehicles = _manifest_vehicles(manifest)
    return {
        "ok": True,
        "场次编号": session_no,
        "场次名称": session.get("场次名称", ""),
        "入口": manifest.get("入口") or session.get("入口", ""),
        "展期": schedule_period() or str(manifest.get("展期", "")),
        "布展窗口": str(manifest.get("布展窗口", "")),
        "清单版本": str(manifest.get("清单版本", "")),
        "清单编号": str(manifest.get("清单编号", "")),
        "清单状态": str(manifest.get("status", "")),
        "是否当前有效": manifest.get("status") == CURRENT,
        "可入场运输单": _manifest_vehicle_codes(manifest),
        "生成时刻": str(manifest.get("生成时刻", "")),
        "车辆": vehicles,
        "vehicle_count": len(vehicles),
    }


# ---------- 入口改期与新版本清单 ----------

def reschedule_session(
    session_no: str,
    open_start: str,
    *,
    open_end: str | None = None,
    operator: str = "布展负责人",
    remark: str | None = None,
) -> dict[str, Any]:
    """把入口开通时刻改期：旧清单失效，生成同场次下一版本清单。"""
    session = find_session(session_no)
    if session is None:
        return {"ok": False, "reason": f"布展场次 {session_no} 不存在"}

    start_min = _minutes(open_start)
    if start_min is None:
        return {"ok": False, "reason": f"开通时刻「{open_start}」不是合法的 HH:MM"}

    end_text = open_end or str(session.get("开放截止", ""))
    end_min = _minutes(end_text)
    if end_min is None:
        return {"ok": False, "reason": f"截止时刻「{end_text}」不是合法的 HH:MM"}
    if start_min >= end_min:
        return {"ok": False, "reason": "开通时刻必须早于截止时刻"}

    old = current_manifest(session_no)
    if old is None:
        return {"ok": False, "reason": f"场次 {session_no} 没有可改期的当前清单"}

    old_version_no = int(old.get("版本号", 1))
    new_version_no = old_version_no + 1
    vehicle_codes = _manifest_vehicle_codes(old)

    before_state = copy.deepcopy(old)
    old["status"] = SUPERSEDED
    old["pending"] = False

    new_id = store.next_id("dispatch")
    manifest_no = f"DISP-{new_id:04d}"
    new_row: dict[str, Any] = {
        "id": new_id,
        "status": CURRENT,
        "pending": False,
        "abnormal": False,
        "清单编号": manifest_no,
        "布展场次": session_no,
        "入口": old.get("入口") or session.get("入口", ""),
        "布展窗口": f"{_hhmm(start_min)}-{_hhmm(end_min)}",
        "展期": schedule_period() or str(old.get("展期", "")),
        "清单版本": f"V{new_version_no}",
        "可入场运输单": ",".join(vehicle_codes),
        "登记编号": manifest_no,
        "负责人": operator,
        "生效版本": f"v{new_version_no}.0",
        "备注说明": remark or f"入口开通改期至 {_hhmm(start_min)}，替代 {old.get('清单版本', '')}",
        "版本号": new_version_no,
        "开放起始": _hhmm(start_min),
        "开放截止": _hhmm(end_min),
        "生成时刻": _stamp_moment(_hhmm(start_min)),
        "车辆快照": _build_snapshot(session_no, _hhmm(start_min), vehicle_codes),
    }
    store.rows("dispatch").append(new_row)

    session["开放起始"] = _hhmm(start_min)
    session["开放截止"] = _hhmm(end_min)
    session["当前版本"] = new_version_no

    delayed = [item for item in new_row["车辆快照"] if item.get("入场状态") == "推迟"]
    store.event_log.record(
        module="dispatch",
        entry_id=new_id,
        action="入口改期-换版清单",
        before=before_state,
        after=copy.deepcopy(new_row),
        extra={
            "session_no": session_no,
            "old_version": old.get("清单版本", ""),
            "new_version": new_row["清单版本"],
            "delayed_vehicles": [item.get("车次编号") for item in delayed],
        },
    )

    return {
        "ok": True,
        "reason": f"入口开通改至 {_hhmm(start_min)}，{old.get('清单版本', '')} 已失效并生成 {new_row['清单版本']}",
        "session_no": session_no,
        "previous_version": old.get("清单版本", ""),
        "current_version": new_row["清单版本"],
        "delayed_vehicles": delayed,
        "manifest": manifest_payload(session_no),
        "vehicle_count": len(vehicle_codes),
    }


# ---------- 放行回执 ----------

def find_receipt(session_no: str, vehicle_no: str) -> dict[str, Any] | None:
    """同一场次同一车次只认一张回执，旧表、新表重复报到都指向它。"""
    for row in store.rows("dispatch_receipt"):
        if (str(row.get("场次编号", "")) == session_no
                and str(row.get("车次编号", "")) == vehicle_no):
            return row
    return None


def _issue_receipt(
    session_no: str,
    transport: dict[str, Any],
    manifest: dict[str, Any],
    at: str,
    operator: str,
) -> dict[str, Any]:
    receipt_id = store.next_id("dispatch_receipt")
    receipt_no = f"RCPT-{receipt_id:04d}"
    entry = str(manifest.get("入口", ""))
    vehicle_no = str(transport.get("车次编号", ""))
    stamp = f"{entry}·{session_no}·{vehicle_no}·{DISPATCH_DATE} {at}"
    row: dict[str, Any] = {
        "id": receipt_id,
        "status": "已放行",
        "pending": False,
        "abnormal": False,
        "回执编号": receipt_no,
        "场次编号": session_no,
        "车次编号": vehicle_no,
        "车牌号": str(transport.get("车牌号", "")),
        "展品名称": str(transport.get("展品名称", "")),
        "清单编号": str(manifest.get("清单编号", "")),
        "清单版本": str(manifest.get("清单版本", "")),
        "核销时刻": _stamp_moment(at),
        "操作人": operator,
        "入场章": stamp,
        "记次": 1,
    }
    store.rows("dispatch_receipt").append(row)
    store.event_log.record(
        module="dispatch_receipt",
        entry_id=receipt_id,
        action="到场核销-盖章放行",
        after=copy.deepcopy(row),
        extra={
            "session_no": session_no,
            "vehicle_no": vehicle_no,
            "manifest_version": row["清单版本"],
            "dedupe_key": f"{session_no}|{vehicle_no}",
        },
    )
    return row


def _receipt_payload(receipt: dict[str, Any]) -> dict[str, Any]:
    return {
        "回执编号": receipt.get("回执编号", ""),
        "场次编号": receipt.get("场次编号", ""),
        "车次编号": receipt.get("车次编号", ""),
        "车牌号": receipt.get("车牌号", ""),
        "展品名称": receipt.get("展品名称", ""),
        "清单编号": receipt.get("清单编号", ""),
        "清单版本": receipt.get("清单版本", ""),
        "核销时刻": receipt.get("核销时刻", ""),
        "操作人": receipt.get("操作人", ""),
        "入场章": receipt.get("入场章", ""),
    }


def verify_admission(
    session_no: str,
    vehicle_no: str,
    *,
    version: str | None = None,
    at: str | None = None,
    operator: str = "门岗",
) -> dict[str, Any]:
    """门岗到场核销：按清单验放车次，重复报到查回原回执。"""
    session = find_session(session_no)
    if session is None:
        return {"ok": False, "reason": f"布展场次 {session_no} 不存在", "counted": 0}

    transport = find_transport(vehicle_no)
    if transport is None:
        return {"ok": False, "reason": f"车次 {vehicle_no} 不存在", "counted": 0}

    # 先查重：同一场次同一车次只要盖过章，无论从哪一版清单报到都返回原回执。
    existing = find_receipt(session_no, vehicle_no)
    if existing is not None:
        return {
            "ok": True,
            "duplicate": True,
            "message": f"车次 {vehicle_no} 已在场次 {session_no} 核销，重复报到不重复计次",
            "receipt": _receipt_payload(existing),
            "counted": 0,
            "unique_count": 1,
        }

    manifest = find_manifest(session_no, version)
    if manifest is None:
        target = version or "当前版本"
        return {"ok": False, "reason": f"场次 {session_no} 没有清单版本 {target}", "counted": 0}

    if manifest.get("status") != CURRENT:
        current = current_manifest(session_no)
        return {
            "ok": False,
            "reason": (f"清单 {manifest.get('清单版本', '')} 已被 "
                       f"{current.get('清单版本', '') if current else '新版本'} 替代，不能用于验放"),
            "superseded": True,
            "current_version": current.get("清单版本", "") if current else "",
            "counted": 0,
        }

    vehicle_session = str(transport.get("所属场次", ""))
    if vehicle_session != session_no:
        return {
            "ok": False,
            "reason": f"车次 {vehicle_no} 属于场次 {vehicle_session or '未排场'}，不能用本场清单验放",
            "wrong_session": True,
            "counted": 0,
        }

    if vehicle_no not in _manifest_vehicle_codes(manifest):
        return {
            "ok": False,
            "reason": f"车次 {vehicle_no} 未列入 {manifest.get('清单版本', '')} 清单，不能验放",
            "not_listed": True,
            "counted": 0,
        }

    at_text = at or str(manifest.get("开放起始", ""))
    at_min = _minutes(at_text)
    if at_min is None:
        return {"ok": False, "reason": f"核销时刻「{at_text}」不是合法的 HH:MM", "counted": 0}

    appointment_min = _minutes(str(transport.get("预约时段", "")))
    open_min = _minutes(str(manifest.get("开放起始", ""))) or 0
    end_min = _minutes(str(manifest.get("开放截止", ""))) or 24 * 60
    effective_min = max(appointment_min if appointment_min is not None else open_min, open_min)

    if at_min < effective_min:
        return {
            "ok": False,
            "reason": (f"未到可入场时刻：车次 {vehicle_no} 已推迟至 {_hhmm(effective_min)}，"
                       f"当前 {at_text} 不能放行"),
            "delayed": True,
            "delayed_until": _hhmm(effective_min),
            "counted": 0,
        }
    if at_min > end_min:
        return {
            "ok": False,
            "reason": f"布展窗口 {manifest.get('布展窗口', '')} 已关闭，不能放行",
            "window_closed": True,
            "counted": 0,
        }

    receipt = _issue_receipt(session_no, transport, manifest, _hhmm(at_min), operator)
    return {
        "ok": True,
        "duplicate": False,
        "message": f"车次 {vehicle_no} 已放行",
        "receipt": _receipt_payload(receipt),
        "counted": 1,
        "unique_count": 1,
    }


# ---------- 现场状态：有效凭据 / 推迟车次 / 已盖入场章 ----------

def session_status(session_no: str, at: str | None = None) -> dict[str, Any]:
    """现场查此刻仍有效的到场凭据、推迟车次和此前盖过的入场章。"""
    session = find_session(session_no)
    if session is None:
        return {"ok": False, "reason": f"布展场次 {session_no} 不存在"}

    manifests = session_manifests(session_no)
    current = current_manifest(session_no)
    if current is None:
        return {"ok": False, "reason": f"场次 {session_no} 没有当前有效清单"}

    at_text = at or str(current.get("开放起始", ""))
    at_min = _minutes(at_text)
    if at_min is None:
        return {"ok": False, "reason": f"核销时刻「{at_text}」不是合法的 HH:MM"}

    open_min = _minutes(str(current.get("开放起始", ""))) or 0
    end_min = _minutes(str(current.get("开放截止", ""))) or 24 * 60

    vehicles: list[dict[str, Any]] = []
    valid: list[dict[str, Any]] = []
    delayed: list[dict[str, Any]] = []
    for item in _manifest_vehicles(current):
        code = str(item.get("车次编号", ""))
        receipt = find_receipt(session_no, code)
        effective_min = _minutes(str(item.get("可入场时刻", ""))) or open_min
        if receipt is not None:
            status_text = CREDENTIAL_STAMPED
        elif at_min < effective_min:
            status_text = CREDENTIAL_DELAYED
        elif at_min > end_min:
            status_text = CREDENTIAL_CLOSED
        else:
            status_text = CREDENTIAL_READY

        record = {
            "车次编号": code,
            "车牌号": item.get("车牌号", ""),
            "展品名称": item.get("展品名称", ""),
            "预约时段": item.get("预约时段", ""),
            "可入场时刻": item.get("可入场时刻", ""),
            "凭据状态": status_text,
            "清单版本": current.get("清单版本", ""),
            "回执": _receipt_payload(receipt) if receipt is not None else None,
        }
        vehicles.append(record)
        if status_text == CREDENTIAL_DELAYED:
            delayed.append({
                "车次编号": code,
                "展品名称": item.get("展品名称", ""),
                "原预约时段": item.get("预约时段", ""),
                "推迟至": item.get("可入场时刻", ""),
            })
        if status_text in (CREDENTIAL_READY, CREDENTIAL_STAMPED):
            valid.append(record)

    stamps = [
        _receipt_payload(row) for row in store.rows("dispatch_receipt")
        if str(row.get("场次编号", "")) == session_no
    ]
    stamps.sort(key=lambda item: str(item.get("核销时刻", "")))

    manifest_brief = [
        {
            "清单编号": row.get("清单编号", ""),
            "清单版本": row.get("清单版本", ""),
            "清单状态": row.get("status", ""),
            "布展窗口": row.get("布展窗口", ""),
            "生成时刻": row.get("生成时刻", ""),
            "是否当前有效": row.get("status") == CURRENT,
        }
        for row in manifests
    ]

    return {
        "ok": True,
        "场次编号": session_no,
        "场次名称": session.get("场次名称", ""),
        "入口": session.get("入口", ""),
        "展期": schedule_period() or str(current.get("展期", "")),
        "核销时刻": at_text,
        "当前版本": current.get("清单版本", ""),
        "当前清单编号": current.get("清单编号", ""),
        "当前布展窗口": current.get("布展窗口", ""),
        "清单版本列表": manifest_brief,
        "有效凭据": valid,
        "推迟车次": delayed,
        "全部车次": vehicles,
        "此前入场章": stamps,
        "统计": {
            "清单车次": len(vehicles),
            "有效凭据": len(valid),
            "推迟车次": len(delayed),
            "已盖入场章": len(stamps),
        },
    }


# ---------- 通用资源服务 ----------

class DispatchService(BaseModuleService):
    """现场调度清单的通用资源服务：列表、登记、动作仍走统一骨架。"""

    MODULE = "dispatch"
    ENTITY = "现场调度清单"
    OPERATION_TERM = "生成清单"
    LIST_FIELDS = ["清单编号", "布展场次", "入口", "布展窗口", "展期", "清单版本",
                   "可入场运输单", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["布展场次", "入口", "布展窗口"]
    STATUS_ORDER = ["草稿", "待确认", "当前有效", "已替代"]
    ACTION_RULES = {"生成清单": "当前有效", "提交确认": "待确认", "作废清单": "已替代"}
    NEGATIVE_ACTIONS = []
    RELATED_MODULES = ["dispatch_session", "transport", "schedule"]

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        session_no = str(values.get("布展场次", "")).strip()
        if session_no and find_session(session_no) is None:
            errors.append(f"布展场次 {session_no} 不存在")
        if not schedule_period():
            errors.append("当前没有生效的布展排期，清单无法写明展期")
        window = str(values.get("布展窗口", ""))
        if "-" not in window:
            errors.append("布展窗口格式应为 HH:MM-HH:MM")
        return errors

    def list_entries(self, **kwargs: Any):
        """列表里的展期始终取当前生效排期，旧清单也不印过期展期。"""
        items, total = super().list_entries(**kwargs)
        rows = [{**row, "展期": schedule_period() or row.get("展期", "")} for row in items]
        return rows, total

    def create_entry(self, values: dict[str, Any]):
        """从界面登记清单时补齐版本号、车辆快照和展期，保证与改期换版同一结构。"""
        session_no = str(values.get("布展场次", "")).strip()
        session = find_session(session_no)
        if session is None:
            return None, [f"布展场次 {session_no} 不存在"]

        window = str(values.get("布展窗口", ""))
        start_text, _, end_text = window.partition("-")
        start_min = _minutes(start_text.strip())
        end_min = _minutes(end_text.strip())
        if start_min is None or end_min is None or start_min >= end_min:
            return None, ["布展窗口格式应为 HH:MM-HH:MM 且起始早于截止"]

        vehicle_codes = [
            str(row.get("车次编号", "")) for row in store.rows("transport")
            if str(row.get("所属场次", "")) == session_no and row.get("车次编号")
        ]
        version_no = max(
            (int(row.get("版本号", 0)) for row in session_manifests(session_no)),
            default=0,
        ) + 1
        values = {
            **values,
            "清单版本": f"V{version_no}",
            "展期": schedule_period(),
            "可入场运输单": ",".join(vehicle_codes),
        }
        entry, errors = super().create_entry(values)
        if entry is None:
            return None, errors

        # 基类只落 LIST_FIELDS，这里补上验放要用的隐藏字段并让新清单立即生效。
        entry["清单编号"] = f"DISP-{int(entry['id']):04d}"
        entry["登记编号"] = entry["清单编号"]
        entry["status"] = CURRENT
        entry["pending"] = False
        entry["版本号"] = version_no
        entry["开放起始"] = _hhmm(start_min)
        entry["开放截止"] = _hhmm(end_min)
        entry["生成时刻"] = _stamp_moment(_hhmm(start_min))
        entry["车辆快照"] = _build_snapshot(session_no, _hhmm(start_min), vehicle_codes)

        # 同场次旧版本转为已替代，保证一个场次只有一份当前有效清单。
        for row in session_manifests(session_no):
            if row is not entry and row.get("status") == CURRENT:
                row["status"] = SUPERSEDED
                row["pending"] = False
        session["开放起始"] = _hhmm(start_min)
        session["开放截止"] = _hhmm(end_min)
        session["当前版本"] = version_no
        return entry, errors
