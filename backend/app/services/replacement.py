"""换机批次领域服务：按批次批量移交设备，生成测点换机受理表。

业务不变量（与任务场景一一对应）：
1. 同一测点在同一生效时段只能有一组有效新旧对应；确认切换时按
   （测点编号 + 旧设备编号 + 生效时间区间）裁决冲突，批次重投幂等不新建移交。
2. 每个批次可含多行设备（整组 / 单台），确认按行给出办成 / 冲突 / 等待复校
   的结构化结果；冲突时返回在先实际办成的设备与另一台仍在等待什么。
3. 确认成功后写入 swap_handover（测点换机受理表）并联动设备档案状态。
4. 位移监测依据受理表按采集时间判定读数在何种设备上有效；补到的旧读数始终
   按原采集设备与原时段入账，旧设备迟报与新设备采集分账。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

TIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")
TIME_FMT = "%Y-%m-%d %H:%M"


class BatchError(Exception):
    """业务校验失败；code 供前端/脚本区分错误类型。"""

    def __init__(self, message: str, code: str = "BIZ_ERROR", extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.extra = extra or {}


# ─────────────────────────────────────────────────────────────────────────
# 基础工具
# ─────────────────────────────────────────────────────────────────────────

def now_str() -> str:
    return datetime.now().strftime(TIME_FMT)


def parse_time(value: Any) -> datetime | None:
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip().replace("T", " ")
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise BatchError(f"时间格式无法识别：{value}（应为 YYYY-MM-DD HH:MM）", code="BAD_TIME")


def fmt_time(dt: datetime) -> str:
    return dt.strftime(TIME_FMT)


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _max_code_suffix(rows: list[dict[str, Any]], field: str, prefix: str) -> int:
    best = 0
    for row in rows:
        code = str(row.get(field, ""))
        if code.startswith(prefix):
            tail = code[len(prefix):].split("-")[0]
            try:
                best = max(best, int(tail))
            except ValueError:
                continue
    return best


def _device(code: str) -> dict[str, Any] | None:
    return next(
        (d for d in store.rows("monitor_device") if str(d.get("设备编号")) == str(code)),
        None,
    )


def _point(ref: str) -> dict[str, Any] | None:
    rows = store.rows("measure_point")
    if str(ref).isdigit():
        by_id = next((p for p in rows if int(p.get("id", -1)) == int(ref)), None)
        if by_id:
            return by_id
    return next(
        (p for p in rows if str(p.get("测点编号")) == str(ref) or str(p.get("测位名称")) == str(ref)),
        None,
    )


def _batch(ref: Any) -> dict[str, Any] | None:
    rows = store.rows("replacement_batch")
    if ref is None:
        return None
    text = str(ref)
    if text.isdigit():
        by_id = next((b for b in rows if int(b.get("id", -1)) == int(text)), None)
        if by_id:
            return by_id
    return next((b for b in rows if str(b.get("批次编号")) == text), None)


def _require_batch(ref: Any) -> dict[str, Any]:
    batch = _batch(ref)
    if batch is None:
        raise BatchError(f"换机批次 {ref} 不存在，请先在换机批次工作台建批", code="BATCH_NOT_FOUND")
    return batch


def resolve_point(
    测点编号: str | None = None,
    测位名称: str | None = None,
    关联隐患点: str | None = None,
) -> dict[str, Any]:
    """按测点编号或（隐患点 + 测位名称）定位测点；同名测位显式消歧。"""
    points = store.rows("measure_point")
    code = str(测点编号 or "").strip()
    name = str(测位名称 or "").strip()
    hp = str(关联隐患点 or "").strip()
    if code:
        point = next((p for p in points if str(p.get("测点编号")) == code), None)
        if point is None:
            raise BatchError(f"测点编号 {code} 不在测点档案中，无法办理换机", code="POINT_NOT_FOUND")
        if hp and point.get("关联隐患点") != hp:
            raise BatchError(
                f"测点 {code} 属于隐患点 {point.get('关联隐患点')}，与指定隐患点 {hp} 不一致",
                code="POINT_HP_MISMATCH",
            )
        return point
    if name:
        matches = [p for p in points if str(p.get("测位名称", "")).strip() == name]
        if hp:
            narrowed = [p for p in matches if p.get("关联隐患点") == hp]
            if len(narrowed) == 1:
                return narrowed[0]
            if not narrowed:
                candidates = "；".join(
                    f"{p.get('测点编号')}（{p.get('关联隐患点')}）" for p in matches
                ) or "无同名测位"
                raise BatchError(
                    f"隐患点 {hp} 下没有测位名称为「{name}」的测点；同名测位实际位于：{candidates}",
                    code="POINT_NOT_FOUND",
                )
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            candidates = "；".join(
                f"{p.get('测点编号')}（{p.get('关联隐患点')}，{p.get('位置描述', '')}）"
                for p in matches
            )
            raise BatchError(
                f"测位名称「{name}」在多个隐患点存在同名测位：{candidates}。"
                "请明确指定测点编号（如 CD-601 / CD-602）后再办理，系统不能替你猜是哪一个测位",
                code="AMBIGUOUS_POINT",
                extra={"candidates": [{"测点编号": p.get("测点编号"), "关联隐患点": p.get("关联隐患点")} for p in matches]},
            )
        raise BatchError(f"测点档案中没有测位名称为「{name}」的测点", code="POINT_NOT_FOUND")
    raise BatchError("办理换机必须指定测点编号或测位名称", code="POINT_REQUIRED")


# ─────────────────────────────────────────────────────────────────────────
# 批次创建 / 重投幂等
# ─────────────────────────────────────────────────────────────────────────

def _validate_line_item(
    item: dict[str, Any],
    index: int,
    point: dict[str, Any],
    devices: list[dict[str, Any]],
    batch_code: str,
    operator: str,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    old_code = str(item.get("旧设备编号") or "").strip()
    if not old_code:
        raise BatchError(f"第 {index} 行缺少旧设备编号", code="LINE_DEVICE_REQUIRED")
    old = next((d for d in devices if str(d.get("设备编号")) == old_code), None)
    if old is None:
        raise BatchError(
            f"第 {index} 行旧设备 {old_code} 在监测设备台账中不存在，这一台办不了",
            code="DEVICE_NOT_FOUND",
            extra={"device": old_code},
        )
    if str(old.get("status")) == "已停用":
        raise BatchError(
            f"设备 {old_code}（{old.get('设备类型')}，{old.get('关联隐患点')} {old.get('安装位置')}）"
            "已是「已停用」状态，不能作为换机旧机办理移交；请明确换用在役设备，或先完成设备启用/报废流程",
            code="DEVICE_STOPPED",
            extra={"device": old_code, "status": old.get("status")},
        )
    old_point = str(old.get("测点编号") or "").strip()
    if old_point and old_point != str(point.get("测点编号")):
        raise BatchError(
            f"设备 {old_code} 实际挂在测点 {old_point}（隐患点 {old.get('关联隐患点')}），"
            f"与本批次目标测点 {point.get('测点编号')}（隐患点 {point.get('关联隐患点')}）不是同一个测位，"
            f"因此 {old_code} 这一台不能在当前测点办理",
            code="DEVICE_POINT_MISMATCH",
            extra={"device": old_code, "device_point": old_point, "batch_point": point.get("测点编号")},
        )

    new_code = str(item.get("新设备编号") or "").strip()
    new = next((d for d in devices if str(d.get("设备编号")) == new_code), None) if new_code else None
    if new_code and new is None:
        raise BatchError(
            f"第 {index} 行新设备 {new_code} 未在监测设备台账建档，请先登记新仪器",
            code="NEW_DEVICE_NOT_FOUND",
            extra={"device": new_code},
        )
    if new is not None and str(new.get("status")) == "已停用":
        raise BatchError(f"新设备 {new_code} 已是停用状态，不能作为替换仪器", code="NEW_DEVICE_STOPPED")

    if new is None:
        # 未指定新仪器时按台账编号段自动建档，保证批次可继续办理
        new_code = f"MD-{_max_code_suffix(devices, '设备编号', 'MD-') + 1}"
        new = {
            "id": _next_id(devices),
            "status": "待安装", "pending": True, "abnormal": False,
            "设备编号": new_code,
            "设备类型": old.get("设备类型", "GNSS位移计"),
            "安装位置": f"{point.get('测点编号')}{point.get('测位名称')}（待换装）",
            "关联隐患点": point.get("关联隐患点", ""),
            "测点编号": point.get("测点编号", ""),
            "精度指标": old.get("精度指标", "±2mm"),
            "校准日期": "",
            "数据频率": old.get("数据频率", "每小时"),
            "负责人": operator or old.get("负责人", ""),
            "校准状态": str(item.get("新机状态") or "未到货"),
            "备注说明": f"批次 {batch_code} 换机新机（工作台自动建档），旧机 {old_code}",
        }
        devices.append(new)

    ready_state = str(item.get("新机状态") or "").strip()
    if not ready_state:
        ready_state = "复校完成" if str(new.get("校准状态", "")) in ("复校完成", "在役") or new.get("校准日期") else "复校中"
    line = {
        "line_no": index,
        "line_id": f"{batch_code}-L{index}",
        "旧设备编号": old_code,
        "旧设备类型": old.get("设备类型", ""),
        "新设备编号": new_code,
        "新设备类型": new.get("设备类型", ""),
        "新机状态": ready_state,
        "计划生效时间": str(item.get("计划生效时间") or payload_plan_default(item) or ""),
        "行状态": "待切换" if ready_state in ("已到场", "复校完成") else "等待复校",
        "实际生效时间": "",
        "受理明细ID": None,
        "结果说明": "新机已就绪，等待现场确认切换" if ready_state in ("已到场", "复校完成")
        else f"新仪器 {new_code} 状态为「{ready_state}」，暂不能确认切换",
    }
    return line, new


def payload_plan_default(item: dict[str, Any]) -> str:
    return str(item.get("计划生效时间") or "")


def create_batch(payload: dict[str, Any]) -> dict[str, Any]:
    """创建换机批次。批次编号已存在时幂等回查，绝不新建第二份移交。"""
    batches = store.rows("replacement_batch")
    devices = store.rows("monitor_device")
    raw_items = payload.get("items") or []
    if not isinstance(raw_items, list) or not raw_items:
        raise BatchError("换机批次至少包含一台设备的新旧对应（items 不能为空）", code="ITEMS_REQUIRED")

    code = str(payload.get("批次编号") or "").strip()
    if code:
        existing = next((b for b in batches if str(b.get("批次编号")) == code), None)
        if existing is not None:
            return {
                "ok": True,
                "replayed": True,
                "batch": existing,
                "message": (
                    f"批次 {code} 已存在（受理号 {existing.get('受理号') or '尚未受理'}，"
                    f"含 {len(existing.get('lines', []))} 台设备）；批次重投未新建移交，已回查原批次办理进度"
                ),
            }
    point = resolve_point(
        payload.get("测点编号"), payload.get("测位名称"), payload.get("关联隐患点")
    )
    # 内容指纹去重：同一测点 + 完全相同的（旧机→新机）明细视为同一次批次重投，
    # 即使调用方没带回批次编号，也不得新建第二份移交。
    fingerprint = (
        point.get("测点编号"),
        tuple(sorted(
            (str(it.get("旧设备编号") or "").strip(), str(it.get("新设备编号") or "").strip())
            for it in raw_items if isinstance(it, dict)
        )),
    )
    for existing in batches:
        if str(existing.get("测点编号")) != fingerprint[0]:
            continue
        existing_fp = tuple(sorted(
            (str(ln.get("旧设备编号") or ""), str(ln.get("新设备编号") or ""))
            for ln in existing.get("lines", [])
        ))
        if existing_fp == fingerprint[1]:
            return {
                "ok": True,
                "replayed": True,
                "batch": existing,
                "message": (
                    f"提交内容与批次 {existing.get('批次编号')}（受理号 {existing.get('受理号') or '尚未受理'}）"
                    "完全一致，按批次重投处理：未新建移交，已回查原批次"
                ),
            }
    if not code:
        code = f"SW-{_max_code_suffix(batches, '批次编号', 'SW-') + 1}"

    operator = str(payload.get("办理人") or "").strip()
    lines: list[dict[str, Any]] = []
    for index, item in enumerate(raw_items, start=1):
        if not isinstance(item, dict):
            raise BatchError(f"第 {index} 行设备明细格式不正确", code="BAD_ITEM")
        line, _new = _validate_line_item(item, index, point, devices, code, operator)
        lines.append(line)

    batch_type = str(payload.get("批次类型") or ("整组换机" if len(lines) > 1 else "单台换机"))
    batch = {
        "id": _next_id(batches),
        "status": "待受理", "pending": True, "abnormal": False,
        "批次编号": code,
        "受理号": "",
        "批次类型": batch_type,
        "测点编号": point.get("测点编号", ""),
        "测位名称": point.get("测位名称", ""),
        "关联隐患点": point.get("关联隐患点", ""),
        "办理人": operator or point.get("负责人", ""),
        "创建时间": now_str(),
        "受理时间": "",
        "计划生效时间": str(payload.get("计划生效时间") or ""),
        "工作台状态": "办理中",
        "中断时间": "", "中断原因": "", "恢复时间": "",
        "备注说明": str(payload.get("备注说明") or ""),
        "lines": lines,
    }
    batches.append(batch)

    updates: dict[str, list[dict[str, Any]]] = {"replacement_batch": batches, "monitor_device": devices}
    store.persist_many(updates)

    result: dict[str, Any] = {
        "ok": True, "replayed": False, "batch": batch,
        "message": f"换机批次 {code} 已建批（{batch_type}，测点 {point.get('测点编号')}，{len(lines)} 台设备），待受理发号",
    }
    if payload.get("auto_accept", True):
        accepted = accept_batch(code, {"remark": payload.get("受理备注")})
        result["batch"] = accepted["batch"]
        result["message"] = accepted["message"]
    return result


# ─────────────────────────────────────────────────────────────────────────
# 受理 / 中断 / 恢复
# ─────────────────────────────────────────────────────────────────────────

def _issue_accept_no(batches: list[dict[str, Any]]) -> str:
    seq = _max_code_suffix(
        [{"受理号": b.get("受理号", "")} for b in batches], "受理号", f"SL-{datetime.now():%Y%m%d}-"
    ) + 1
    return f"SL-{datetime.now():%Y%m%d}-{seq:03d}"


def accept_batch(ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = payload or {}
    batch = _require_batch(ref)
    batches = store.rows("replacement_batch")
    current = next(b for b in batches if b.get("id") == batch.get("id"))
    issued = bool(current.get("受理号"))
    if not issued:
        current["受理号"] = _issue_accept_no(batches)
        current["受理时间"] = now_str()
    current["status"] = "已受理"
    current["pending"] = True
    current["abnormal"] = False
    current.setdefault("工作台状态", "办理中")
    if current.get("工作台状态") not in ("办理中", "已中断"):
        current["工作台状态"] = "办理中"
    store.persist_many({"replacement_batch": batches})
    if issued:
        message = f"批次 {current['批次编号']} 已持有整组受理号 {current['受理号']}，受理动作幂等，未重复发号"
    else:
        message = (
            f"批次 {current['批次编号']} 已受理：{current['批次类型']}受理号 {current['受理号']}，"
            f"覆盖 {len(current.get('lines', []))} 台设备，可到现场按行确认切换"
        )
    return {"ok": True, "batch": current, "replayed": issued, "message": message}


def interrupt_batch(ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = payload or {}
    batch = _require_batch(ref)
    batches = store.rows("replacement_batch")
    current = next(b for b in batches if b.get("id") == batch.get("id"))
    if current.get("status") == "已完成":
        raise BatchError(f"批次 {current['批次编号']} 已全部移交完成，无需中断", code="BATCH_FINISHED")
    already = current.get("工作台状态") == "已中断"
    current["工作台状态"] = "已中断"
    current["status"] = "已中断"
    current["中断时间"] = current.get("中断时间") or now_str()
    current["中断原因"] = str(payload.get("reason") or payload.get("remark") or "工作台办理中断，等待现场条件")
    store.persist_many({"replacement_batch": batches})
    message = (
        f"批次 {current['批次编号']} 工作台已中断（{current['中断时间']}）：受理号 {current.get('受理号')} 保留，"
        "中断期间不能确认切换；现场条件具备后执行「恢复办理」续作"
        if not already else
        f"批次 {current['批次编号']} 本就处于中断状态，中断操作幂等"
    )
    return {"ok": True, "batch": current, "message": message}


def resume_batch(ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    _ = payload or {}
    batch = _require_batch(ref)
    batches = store.rows("replacement_batch")
    current = next(b for b in batches if b.get("id") == batch.get("id"))
    if current.get("status") == "已完成":
        return {"ok": True, "batch": current, "message": f"批次 {current['批次编号']} 已全部完成，无需恢复"}
    current["工作台状态"] = "办理中"
    current["恢复时间"] = now_str()
    done = [ln for ln in current.get("lines", []) if ln.get("行状态") == "已生效"]
    current["status"] = "部分移交" if done else "已受理"
    current["pending"] = current["status"] != "已完成"
    store.persist_many({"replacement_batch": batches})
    pending = [ln for ln in current.get("lines", []) if ln.get("行状态") != "已生效"]
    message = (
        f"批次 {current['批次编号']} 工作台已恢复（{current['恢复时间']}），可继续办理 {len(pending)} 个未完成行："
        + "、".join(f"{ln['旧设备编号']}→{ln['新设备编号']}（{ln.get('新机状态', '')}）" for ln in pending)
    )
    return {"ok": True, "batch": current, "message": message}


def mark_line_ready(ref: Any, line_ref: str, ready: bool = True, note: str | None = None) -> dict[str, Any]:
    """把批次行的新仪器标记为复校完成/已就绪，是未办设备的续作入口。"""
    batch = _require_batch(ref)
    batches = store.rows("replacement_batch")
    devices = store.rows("monitor_device")
    current = next(b for b in batches if b.get("id") == batch.get("id"))
    line = _find_line(current, line_ref)
    new_code = line.get("新设备编号")
    device = next((d for d in devices if str(d.get("设备编号")) == str(new_code)), None)
    if ready:
        line["新机状态"] = "复校完成"
        if line.get("行状态") == "等待复校":
            line["行状态"] = "待切换"
        line["结果说明"] = note or f"新仪器 {new_code} 已复校完成并就绪，可确认切换"
        if device is not None:
            device["校准状态"] = "复校完成"
            if not device.get("校准日期"):
                device["校准日期"] = datetime.now().strftime("%Y-%m-%d")
            if device.get("status") == "待安装":
                device["status"] = "待安装"  # 切换确认时才转正常运行
    else:
        line["新机状态"] = "复校中"
        line["行状态"] = "等待复校"
        line["结果说明"] = note or f"新仪器 {new_code} 仍在复校"
        if device is not None:
            device["校准状态"] = "复校中"
    store.persist_many({"replacement_batch": batches, "monitor_device": devices})
    return {
        "ok": True, "batch": current, "line": line,
        "message": f"批次 {current['批次编号']} 行 {line['line_id']}：新仪器 {new_code} 已标记为{'复校完成、可以切换' if ready else '复校中、继续等待'}",
    }


def _find_line(batch: dict[str, Any], line_ref: Any) -> dict[str, Any]:
    text = str(line_ref)
    for ln in batch.get("lines", []):
        if str(ln.get("line_id")) == text or str(ln.get("line_no")) == text:
            return ln
    raise BatchError(f"批次 {batch.get('批次编号')} 下找不到设备行 {line_ref}", code="LINE_NOT_FOUND")


# ─────────────────────────────────────────────────────────────────────────
# 确认切换：实际生效时段冲突裁决（核心）
# ─────────────────────────────────────────────────────────────────────────

def _active_winner(point_code: str, old_code: str, at: datetime) -> dict[str, Any] | None:
    """同一测点、同一旧设备在 at 时刻已有效（且覆盖该时刻）的受理对应。"""
    for h in store.rows("swap_handover"):
        if h.get("status") != "有效":
            continue
        if str(h.get("测点编号")) != str(point_code) or str(h.get("旧设备编号")) != str(old_code):
            continue
        start = parse_time(h.get("生效起始时间"))
        end = parse_time(h.get("生效结束时间")) if h.get("生效结束时间") else None
        if start is None:
            continue
        if start <= at and (end is None or at < end):
            return h
    return None


def confirm_batch(
    ref: Any,
    effective_time: str | None = None,
    line_ids: list[Any] | None = None,
    remark: str | None = None,
) -> dict[str, Any]:
    batch = _require_batch(ref)
    if batch.get("工作台状态") == "已中断" or batch.get("status") == "已中断":
        raise BatchError(
            f"批次 {batch['批次编号']} 工作台已中断（中断于 {batch.get('中断时间') or '未知'}），"
            "请先调用「恢复办理」恢复 SW 批次工作台，再确认切换",
            code="WORK_BENCH_INTERRUPTED",
            extra={"batch": batch["批次编号"]},
        )

    at = parse_time(effective_time) if effective_time else datetime.now()
    assert at is not None
    tstr = fmt_time(at)

    batches = store.rows("replacement_batch")
    hands = store.rows("swap_handover")
    devices = store.rows("monitor_device")
    current = next(b for b in batches if b.get("id") == batch.get("id"))
    lines = current.get("lines", [])

    if line_ids:
        wanted = {str(x) for x in line_ids}
        targets = [
            ln for ln in lines
            if str(ln.get("line_no")) in wanted or str(ln.get("line_id")) in wanted
        ]
        missing = wanted - {str(ln.get("line_no")) for ln in lines} - {str(ln.get("line_id")) for ln in lines}
        if missing:
            raise BatchError(f"批次 {current['批次编号']} 不存在行：{'、'.join(sorted(missing))}", code="LINE_NOT_FOUND")
    else:
        targets = [ln for ln in lines if ln.get("行状态") != "已生效"]
    if not targets:
        return {
            "ok": True, "batch": current, "results": [], "completed": [], "waiting": [], "conflicts": [],
            "message": f"批次 {current['批次编号']} 没有待确认的设备行（可能已全部生效）",
        }

    group_no = f"G-{current.get('测点编号')}-{at.strftime('%Y%m%d%H%M')}-{current['批次编号']}"
    results: list[dict[str, Any]] = []
    completed: list[dict[str, Any]] = []
    waiting: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    winner_refs: list[dict[str, Any]] = []

    for ln in targets:
        old_code = str(ln.get("旧设备编号"))
        new_code = str(ln.get("新设备编号"))
        old_dev = next((d for d in devices if str(d.get("设备编号")) == old_code), None)
        new_dev = next((d for d in devices if str(d.get("设备编号")) == new_code), None)

        if ln.get("行状态") == "已生效" and ln.get("受理明细ID"):
            ho = next((h for h in hands if h.get("id") == ln.get("受理明细ID")), None)
            results.append({"line_id": ln.get("line_id"), "旧设备编号": old_code, "新设备编号": new_code,
                            "outcome": "already_effective", "message": "该行此前已确认生效"})
            if ho:
                completed.append(ho)
            continue

        # 1) 新机就绪性：复校中的新仪器不能切换
        recalibrating = (
            ln.get("新机状态") == "复校中"
            or (new_dev is not None and new_dev.get("校准状态") == "复校中")
        )
        new_stopped = new_dev is not None and str(new_dev.get("status")) == "已停用"
        if recalibrating or new_stopped or ln.get("新机状态") not in ("已到场", "复校完成"):
            reason = "new_stopped" if new_stopped else "new_recalibrating"
            reason_text = "新仪器已停用" if new_stopped else f"新仪器 {new_code} 正在复校"
            msg = (
                f"{old_code}→{new_code}：{reason_text}，复校/启用完成前这一台办不了切换，"
                f"仍在等待 {new_code} 复校完成；续作方式：复校完成后标记行就绪，再恢复/确认批次"
            )
            ln["行状态"] = "等待复校"
            ln["结果说明"] = msg
            item = {
                "line_id": ln.get("line_id"), "旧设备编号": old_code, "新设备编号": new_code,
                "outcome": "waiting", "reason": reason, "reason_text": reason_text,
                "wait_for": f"{new_code} 复校完成并标记就绪", "message": msg,
            }
            results.append(item)
            waiting.append(item)
            continue

        # 2) 实际生效时段冲突：同测点同旧设备已有有效对应
        winner = _active_winner(current.get("测点编号"), old_code, at)
        if winner is not None:
            msg = (
                f"{old_code} 的新旧对应已由批次 {winner.get('批次编号')}（受理号 {winner.get('受理号')}）"
                f"于 {winner.get('生效起始时间')} 实际办成（{old_code}→{winner.get('新设备编号')}）；"
                f"同一测点 {current.get('测点编号')} 在该生效时段只能有一组有效新旧对应，"
                f"本批次 {current['批次编号']} 的该行不再新建移交"
            )
            ln["行状态"] = "冲突未办"
            ln["结果说明"] = msg
            item = {
                "line_id": ln.get("line_id"), "旧设备编号": old_code, "新设备编号": new_code,
                "outcome": "conflict", "message": msg,
                "winner": {
                    "批次编号": winner.get("批次编号"), "受理号": winner.get("受理号"),
                    "旧设备编号": winner.get("旧设备编号"), "新设备编号": winner.get("新设备编号"),
                    "生效起始时间": winner.get("生效起始时间"), "受理明细ID": winner.get("id"),
                },
            }
            results.append(item)
            conflicts.append(item)
            winner_refs.append(item["winner"])
            continue

        # 3) 裁决通过：落受理表（测点换机受理表），联动设备档案
        ho = {
            "id": _next_id(hands),
            "status": "有效", "pending": False, "abnormal": False,
            "受理号": current.get("受理号", ""),
            "批次编号": current["批次编号"],
            "批次行号": ln.get("line_no"),
            "对应组号": group_no,
            "测点编号": current.get("测点编号", ""),
            "测位名称": current.get("测位名称", ""),
            "关联隐患点": current.get("关联隐患点", ""),
            "旧设备编号": old_code,
            "旧设备类型": ln.get("旧设备类型", ""),
            "新设备编号": new_code,
            "新设备类型": ln.get("新设备类型", ""),
            "生效起始时间": tstr,
            "生效结束时间": "",
            "确认时间": tstr,
            "办理人": current.get("办理人", ""),
            "状态说明": remark or f"{current['批次编号']} 确认切换：{old_code}→{new_code} 自 {tstr} 起在 {current.get('测点编号')} 生效",
            "备注说明": "",
        }
        hands.append(ho)
        ln["行状态"] = "已生效"
        ln["实际生效时间"] = tstr
        ln["受理明细ID"] = ho["id"]
        ln["结果说明"] = ho["状态说明"]

        if old_dev is not None:
            old_dev["status"] = "已停用"
            old_dev["pending"] = False
            old_dev["abnormal"] = False
            old_dev["备注说明"] = (
                f"{old_dev.get('备注说明', '')}｜[换机移交 {tstr}] 由批次 {current['批次编号']}"
                f"（受理号 {current.get('受理号')}）交割，新机 {new_code} 接替，旧机退出该测位"
            ).strip("｜")
        if new_dev is not None:
            new_dev["status"] = "正常运行"
            new_dev["pending"] = False
            new_dev["abnormal"] = False
            new_dev["测点编号"] = current.get("测点编号") or new_dev.get("测点编号", "")
            new_dev["关联隐患点"] = current.get("关联隐患点") or new_dev.get("关联隐患点", "")
            new_dev["安装位置"] = f"{current.get('测点编号', '')}{current.get('测位名称', '')}"
            if new_dev.get("校准状态") == "复校中":
                new_dev["校准状态"] = "复校完成"
            if not new_dev.get("校准日期"):
                new_dev["校准日期"] = datetime.now().strftime("%Y-%m-%d")
            new_dev["备注说明"] = (
                f"{new_dev.get('备注说明', '')}｜[换机上岗 {tstr}] 批次 {current['批次编号']} "
                f"接替旧机 {old_code} 在 {current.get('测点编号')} 测位采集"
            ).strip("｜")
        completed.append(ho)
        results.append({
            "line_id": ln.get("line_id"), "旧设备编号": old_code, "新设备编号": new_code,
            "outcome": "success", "message": ho["状态说明"], "handover_id": ho["id"],
            "生效起始时间": tstr,
        })

    # 批次状态汇总
    states = [ln.get("行状态") for ln in lines]
    if states and all(s == "已生效" for s in states):
        current["status"] = "已完成"
        current["pending"] = False
    elif any(s == "已生效" for s in states):
        current["status"] = "部分移交"
        current["pending"] = True
    else:
        current["status"] = "已受理" if current.get("工作台状态") == "办理中" else current.get("status", "已受理")
        current["pending"] = True

    store.persist_many({
        "replacement_batch": batches,
        "swap_handover": hands,
        "monitor_device": devices,
    })

    message = _build_confirm_message(current, completed, waiting, conflicts, winner_refs)
    point_effective = [
        h for h in hands
        if h.get("status") == "有效" and h.get("测点编号") == current.get("测点编号")
    ]
    return {
        "ok": True,
        "message": message,
        "batch": current,
        "results": results,
        "completed": completed,
        "waiting": waiting,
        "conflicts": conflicts,
        "winner_refs": winner_refs,
        "point_effective": point_effective,
        "effective_time": tstr,
    }


def _build_confirm_message(
    batch: dict[str, Any],
    completed: list[dict[str, Any]],
    waiting: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
    winner_refs: list[dict[str, Any]],
) -> str:
    code = batch["批次编号"]
    parts: list[str] = []
    if completed:
        done = "、".join(
            f"{h['旧设备编号']}→{h['新设备编号']}（{h['批次编号']}，{h['生效起始时间']} 起生效）"
            for h in completed
        )
        parts.append(f"本批本次实际办成 {len(completed)} 台：{done}")
    if conflicts:
        for c in conflicts:
            w = c["winner"]
            parts.append(
                f"冲突行 {c['旧设备编号']}：实际办成的一台是 {w['旧设备编号']}→{w['新设备编号']}"
                f"（批次 {w['批次编号']}，受理号 {w['受理号']}，{w['生效起始时间']} 生效），"
                f"本批 {code} 不重复移交"
            )
    if waiting:
        wait_text = "；".join(
            f"{w['旧设备编号']}→{w['新设备编号']} 仍在等{w['reason_text']}（{w['wait_for']}）"
            for w in waiting
        )
        parts.append(f"另一台仍等什么：{wait_text}")
    if not parts:
        parts.append(f"批次 {code} 确认处理完成")
    return f"批次 {code} 确认结果：" + "；".join(parts) + "。"


# ─────────────────────────────────────────────────────────────────────────
# 查询：批次 / 受理表 / 测点详情
# ─────────────────────────────────────────────────────────────────────────

def list_batches(status: str | None = None, point: str | None = None, keyword: str | None = None) -> list[dict[str, Any]]:
    rows = store.rows("replacement_batch")
    if status:
        rows = [b for b in rows if b.get("status") == status or b.get("工作台状态") == status]
    if point:
        rows = [b for b in rows if str(b.get("测点编号")) == str(point) or str(b.get("测位名称")) == str(point)]
    if keyword:
        kw = str(keyword).casefold()
        rows = [
            b for b in rows
            if kw in str(b.get("批次编号", "")).casefold()
            or kw in str(b.get("受理号", "")).casefold()
            or kw in str(b.get("测点编号", "")).casefold()
        ]
    return rows


def batch_detail(ref: Any) -> dict[str, Any]:
    batch = _require_batch(ref)
    forms = [h for h in store.rows("swap_handover") if h.get("批次编号") == batch.get("批次编号")]
    return {"batch": batch, "forms": forms}


def list_forms(point: str | None = None, batch: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    rows = store.rows("swap_handover")
    if point:
        rows = [h for h in rows if str(h.get("测点编号")) == str(point) or str(h.get("测位名称")) == str(point)]
    if batch:
        rows = [h for h in rows if str(h.get("批次编号")) == str(batch) or str(h.get("受理号")) == str(batch)]
    if status:
        rows = [h for h in rows if h.get("status") == status]
    return rows


def point_detail(ref: str) -> dict[str, Any]:
    point = _point(ref)
    if point is None:
        raise BatchError(f"测点 {ref} 不存在", code="POINT_NOT_FOUND")
    code = point["测点编号"]
    devices = [d for d in store.rows("monitor_device") if str(d.get("测点编号")) == code]
    device_codes = {d.get("设备编号") for d in devices}
    batches = [b for b in store.rows("replacement_batch") if str(b.get("测点编号")) == code]
    forms = [h for h in store.rows("swap_handover") if str(h.get("测点编号")) == code]
    readings = [
        r for r in store.rows("displacement_data")
        if str(r.get("测点编号")) == code or r.get("关联设备") in device_codes
    ]
    readings.sort(key=lambda r: str(r.get("采集时间", "")), reverse=True)
    timeline: list[dict[str, Any]] = []
    for b in batches:
        timeline.append({"time": b.get("受理时间") or b.get("创建时间"), "type": "批次受理",
                         "text": f"{b['批次编号']} 领取受理号 {b.get('受理号') or '—'}（{b.get('批次类型')}）"})
        for ln in b.get("lines", []):
            if ln.get("实际生效时间"):
                timeline.append({"time": ln["实际生效时间"], "type": "切换生效",
                                 "text": f"{b['批次编号']} {ln['旧设备编号']}→{ln['新设备编号']} 交割生效"})
            elif ln.get("行状态") in ("等待复校", "冲突未办"):
                timeline.append({"time": b.get("创建时间"), "type": f"行{ln['行状态']}",
                                  "text": f"{b['批次编号']} {ln['line_id']}：{ln.get('结果说明', '')}"})
    for r in readings:
        timeline.append({"time": r.get("采集时间"), "type": "位移采集",
                         "text": f"{r.get('关联设备')} 采集 {r.get('合位移') or r.get('水平位移')}（{r.get('入账类别', '常规采集')}）"})
    timeline.sort(key=lambda x: str(x.get("time") or ""))
    return {
        "point": point,
        "devices": devices,
        "batches": batches,
        "forms": forms,
        "readings": readings,
        "effective_map": [h for h in forms if h.get("status") == "有效"],
        "timeline": timeline,
    }


def overview() -> dict[str, Any]:
    batches = store.rows("replacement_batch")
    forms = store.rows("swap_handover")
    points = store.rows("measure_point")
    waiting_lines = [
        {"batch": b.get("批次编号"), "line": ln.get("line_id"), "device": ln.get("旧设备编号"),
         "new_device": ln.get("新设备编号"), "state": ln.get("行状态"), "note": ln.get("结果说明")}
        for b in batches for ln in b.get("lines", []) if ln.get("行状态") in ("等待复校", "冲突未办")
    ]
    interrupted = [b.get("批次编号") for b in batches if b.get("工作台状态") == "已中断"]
    return {
        "points": len(points),
        "batches": len(batches),
        "accepted": sum(1 for b in batches if b.get("受理号")),
        "completed_batches": sum(1 for b in batches if b.get("status") == "已完成"),
        "effective_correspondences": sum(1 for h in forms if h.get("status") == "有效"),
        "interrupted_batches": interrupted,
        "pending_lines": waiting_lines,
    }


# ─────────────────────────────────────────────────────────────────────────
# 位移读数 × 受理表：设备有效性判定 + 新旧分账 + 旧读数补录
# ─────────────────────────────────────────────────────────────────────────

def _point_code_for_device(device_code: str) -> str | None:
    dev = _device(device_code)
    if dev and dev.get("测点编号"):
        return str(dev["测点编号"])
    ho = next((h for h in store.rows("swap_handover")
               if h.get("旧设备编号") == device_code or h.get("新设备编号") == device_code), None)
    return str(ho["测点编号"]) if ho else None


def resolve_device(
    point: str | None = None,
    device: str | None = None,
    time_value: str | None = None,
    reported_device: str | None = None,
) -> dict[str, Any]:
    """读测点换机受理表，判定某笔读数在指定时刻应在哪台设备上有效。"""
    at = parse_time(time_value) if time_value else datetime.now()
    assert at is not None
    tstr = fmt_time(at)

    point_code = str(point or "").strip()
    queried_device = str(reported_device or device or "").strip()
    if not point_code:
        if queried_device:
            point_code = _point_code_for_device(queried_device) or ""
        if not point_code:
            raise BatchError("必须提供测点编号，或提供可定位测点的设备编号", code="RESOLVE_PARAM_REQUIRED")
    point = _point(point_code)
    if point is None:
        raise BatchError(f"测点 {point_code} 不存在", code="POINT_NOT_FOUND")
    point_code = point["测点编号"]

    hands = [h for h in store.rows("swap_handover") if h.get("测点编号") == point_code and h.get("status") == "有效"]
    past_hands = [h for h in hands if (parse_time(h.get("生效起始时间")) or datetime.max) <= at]

    mappings: list[dict[str, Any]] = []
    for h in sorted(past_hands, key=lambda x: x.get("生效起始时间", "")):
        mappings.append({
            "旧设备编号": h.get("旧设备编号"),
            "当时有效设备": h.get("新设备编号"),
            "新设备编号": h.get("新设备编号"),
            "生效起始时间": h.get("生效起始时间"),
            "批次编号": h.get("批次编号"),
            "受理号": h.get("受理号"),
            "受理明细ID": h.get("id"),
        })

    answer: dict[str, Any] = {
        "测点编号": point_code, "测位名称": point.get("测位名称"), "判定时刻": tstr,
        "mappings": mappings,
    }

    target = queried_device or (device or "")
    if target:
        valid_device = target
        basis = "该设备在受理表中没有生效的新旧对应，按原采集设备继续有效"
        correspondence = None
        for h in sorted(hands, key=lambda x: x.get("生效起始时间", "")):
            start = parse_time(h.get("生效起始时间"))
            if start is None:
                continue
            if target == h.get("旧设备编号") and at >= start:
                valid_device = h.get("新设备编号")
                correspondence = h
                basis = (
                    f"受理表 {h.get('受理号')}（批次 {h.get('批次编号')}）载明 {h.get('旧设备编号')}→{h.get('新设备编号')} "
                    f"自 {h.get('生效起始时间')} 起在 {point_code} 生效；读数时刻 {tstr} 已在生效时段内"
                )
                break
            if target == h.get("新设备编号") and at >= start:
                valid_device = target
                correspondence = h
                basis = f"读数设备 {target} 正是受理表中 {h.get('生效起始时间')} 起生效的新设备"
                break
            if target == h.get("旧设备编号") and at < start:
                valid_device = target
                correspondence = h
                basis = (
                    f"读数时刻 {tstr} 早于受理对应生效时间 {h.get('生效起始时间')}（{h.get('批次编号')}），"
                    f"该笔读数在旧设备 {target} 上有效，补报也按原设备原时段办理"
                )
        is_valid = str(target) == str(valid_device)
        switch_start = parse_time(correspondence.get("生效起始时间")) if correspondence else None
        if correspondence is not None and target == correspondence.get("新设备编号"):
            account = "新设备采集账"
        elif correspondence is not None and target == correspondence.get("旧设备编号") and switch_start and at >= switch_start:
            account = "归属异常：该时刻旧设备已被新机接替，读数应改挂新设备时段"
        elif correspondence is not None and target == correspondence.get("旧设备编号"):
            account = "旧设备原时段账；若为交割后补到的迟报，计入「旧设备迟报账」"
        else:
            account = "原设备常规采集账"
        answer.update({
            "reported_device": target,
            "valid_device": valid_device,
            "reported_device_valid": is_valid,
            "basis": basis,
            "account_hint": account,
            "correspondence": {
                "受理号": correspondence.get("受理号"), "批次编号": correspondence.get("批次编号"),
                "旧设备编号": correspondence.get("旧设备编号"), "新设备编号": correspondence.get("新设备编号"),
                "生效起始时间": correspondence.get("生效起始时间"),
            } if correspondence else None,
        })
    return answer


def _numeric_rate(value: Any) -> float | None:
    if value is None:
        return None
    import re
    match = re.search(r"-?\d+(?:\.\d+)?", str(value))
    return float(match.group(0)) if match else None


def ledger(point_code: str) -> dict[str, Any]:
    point = _point(point_code)
    if point is None:
        raise BatchError(f"测点 {point_code} 不存在", code="POINT_NOT_FOUND")
    code = point["测点编号"]
    devices = store.rows("monitor_device")
    device_codes = {d.get("设备编号") for d in devices if str(d.get("测点编号")) == code}
    readings = [
        r for r in store.rows("displacement_data")
        if str(r.get("测点编号")) == code or r.get("关联设备") in device_codes
    ]
    hands = [h for h in store.rows("swap_handover") if h.get("测点编号") == code and h.get("status") == "有效"]

    old_late: list[dict[str, Any]] = []
    new_collection: list[dict[str, Any]] = []
    old_normal: list[dict[str, Any]] = []
    mismatched: list[dict[str, Any]] = []

    for r in sorted(readings, key=lambda x: str(x.get("采集时间", ""))):
        dev = str(r.get("关联设备", ""))
        t = parse_time(r.get("采集时间"))
        as_of = t or datetime.now()
        old_ho = next((h for h in hands if h.get("旧设备编号") == dev), None)
        new_ho = next((h for h in hands if h.get("新设备编号") == dev), None)
        item = dict(r)
        item["有效性判定"] = resolve_device(point=code, device=dev, time_value=r.get("采集时间"))

        is_late = str(r.get("入账类别", "")) == "旧设备迟报" or bool(r.get("补录时间"))
        if old_ho is not None:
            start = parse_time(old_ho.get("生效起始时间"))
            before_switch = start is None or as_of < start
            if before_switch and is_late:
                old_late.append(item)
            elif before_switch:
                old_normal.append(item)
            else:
                item["异常说明"] = (
                    f"采集时间 {r.get('采集时间')} 已晚于 {dev}→{old_ho.get('新设备编号')} "
                    f"生效时间 {old_ho.get('生效起始时间')}，旧设备 {dev} 该时段已无效，需核对归属"
                )
                mismatched.append(item)
        elif new_ho is not None:
            new_collection.append(item)
        elif str(r.get("入账类别", "")) == "新设备采集":
            new_collection.append(item)
        else:
            old_normal.append(item)

    def _sum_rate(items: list[dict[str, Any]], field: str) -> float:
        vals = [v for v in (_numeric_rate(it.get(field)) for it in items) if v is not None]
        return round(sum(vals), 2)

    return {
        "ok": True,
        "point": point,
        "accounts": {
            "old_device_late": {
                "账册名称": "旧设备迟报账",
                "说明": "换机交割后补到的旧读数，一律按原采集设备与原采集时段入账，不改挂新机",
                "count": len(old_late),
                "水平位移合计": _sum_rate(old_late, "水平位移"),
                "垂直位移合计": _sum_rate(old_late, "垂直位移"),
                "items": old_late,
            },
            "new_device_collection": {
                "账册名称": "新设备采集账",
                "说明": "切换生效后由新仪器采集的位移读数，按新设备入账",
                "count": len(new_collection),
                "水平位移合计": _sum_rate(new_collection, "水平位移"),
                "垂直位移合计": _sum_rate(new_collection, "垂直位移"),
                "items": new_collection,
            },
            "old_device_normal": {
                "账册名称": "旧设备换机前常规账",
                "说明": "切换前由旧设备按时采集、未迟报的读数",
                "count": len(old_normal),
                "items": old_normal,
            },
            "mismatched": {
                "账册名称": "归属异常待核",
                "count": len(mismatched),
                "items": mismatched,
            },
        },
        "effective_correspondences": hands,
    }


def supplement_reading(payload: dict[str, Any]) -> dict[str, Any]:
    """补录交割前的旧读数：锁定原采集设备与原时段，进入旧设备迟报账。"""
    old_code = str(payload.get("设备编号") or payload.get("关联设备") or "").strip()
    if not old_code:
        raise BatchError("补录旧读数必须填写原采集设备编号", code="DEVICE_REQUIRED")
    dev = _device(old_code)
    if dev is None:
        raise BatchError(f"原采集设备 {old_code} 不存在，无法补录", code="DEVICE_NOT_FOUND")
    collected = parse_time(payload.get("采集时间"))
    if collected is None:
        raise BatchError("补录旧读数必须填写原采集时间（YYYY-MM-DD HH:MM）", code="TIME_REQUIRED")
    tstr = fmt_time(collected)

    point_code = str(payload.get("测点编号") or dev.get("测点编号") or "").strip()
    if point_code:
        point = _point(point_code)
        if point is None:
            raise BatchError(f"测点 {point_code} 不存在", code="POINT_NOT_FOUND")
        point_code = point["测点编号"]
        ho = next(
            (h for h in store.rows("swap_handover")
             if h.get("测点编号") == point_code and h.get("旧设备编号") == old_code and h.get("status") == "有效"),
            None,
        )
        if ho is not None:
            start = parse_time(ho.get("生效起始时间"))
            if start is not None and collected >= start:
                raise BatchError(
                    f"采集时间 {tstr} 已在 {old_code}→{ho.get('新设备编号')}（{ho.get('批次编号')}，"
                    f"{ho.get('生效起始时间')} 生效）之后，该时段旧设备 {old_code} 不再有效；"
                    "交割前的旧读数才能按原设备补录",
                    code="PERIOD_AFTER_SWITCH",
                )

    rows = store.rows("displacement_data")
    h = _numeric_rate(payload.get("水平位移"))
    v = _numeric_rate(payload.get("垂直位移"))
    combined = str(payload.get("合位移") or "")
    if not combined and h is not None and v is not None:
        combined = f"{(h * h + v * v) ** 0.5:.1f}mm/d"
    row = {
        "id": _next_id(rows),
        "status": str(payload.get("status") or "已采集"),
        "pending": True, "abnormal": False,
        "关联设备": old_code,
        "关联隐患点": str(payload.get("关联隐患点") or dev.get("关联隐患点") or ""),
        "测点编号": point_code or str(dev.get("测点编号") or ""),
        "入账类别": "旧设备迟报",
        "水平位移": str(payload.get("水平位移") or ""),
        "垂直位移": str(payload.get("垂直位移") or ""),
        "合位移": combined,
        "方向角": str(payload.get("方向角") or ""),
        "采集时间": tstr,
        "数据质量": str(payload.get("数据质量") or "补录待核"),
        "补录时间": now_str(),
        "备注说明": str(payload.get("备注说明") or
                        f"补到的旧读数：按原采集设备 {old_code} 与原采集时段 {tstr} 办理，计入旧设备迟报账"),
    }
    rows.append(row)
    store.persist_many({"displacement_data": rows})
    attribution = resolve_device(point=point_code or None, device=old_code, time_value=tstr)
    return {
        "ok": True,
        "reading": row,
        "attribution": attribution,
        "message": (
            f"旧读数已按原采集设备 {old_code}、原采集时段 {tstr} 补录入账（旧设备迟报账）；"
            f"受理表判定该时刻有效设备为 {attribution.get('valid_device')}"
        ),
    }


# ─────────────────────────────────────────────────────────────────────────
# 通用资源路由适配（/api/replacement_batch/{id}/actions）
# ─────────────────────────────────────────────────────────────────────────

def generic_action(entry_id: int, action: str, payload: Any = None) -> tuple[dict[str, Any] | None, str]:
    try:
        batch = _batch(entry_id)
        if batch is None:
            return None, f"换机批次 {entry_id} 不存在或已归档"
        remark = getattr(payload, "remark", None) if payload is not None else None
        if action == "受理":
            res = accept_batch(batch["批次编号"], {"remark": remark})
            return res["batch"], res["message"]
        if action == "中断办理":
            res = interrupt_batch(batch["批次编号"], {"reason": remark})
            return res["batch"], res["message"]
        if action == "恢复办理":
            res = resume_batch(batch["批次编号"])
            return res["batch"], res["message"]
        if action in ("确认切换", "确认移交", "批量确认", "确认"):
            effective_time = getattr(payload, "effective_time", None) if payload is not None else None
            line_ids = getattr(payload, "line_ids", None) if payload is not None else None
            res = confirm_batch(batch["批次编号"], effective_time=effective_time, line_ids=line_ids, remark=remark)
            return res["batch"], res["message"]
        return None, f"动作「{action}」不属于换机批次可执行范围（受理/中断办理/恢复办理/确认切换）"
    except BatchError as exc:
        return None, exc.message
