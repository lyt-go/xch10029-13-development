"""测点换机受理表（新旧对应台账）服务。

台账行由换机批次确认流程写入，位移监测通过 replacement 领域的
resolve_device / ledger 读取；通用模块接口仅提供清单与详情。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class SwapHandoverService(BaseModuleService):
    MODULE = "swap_handover"
    ENTITY = "换机受理明细"
    OPERATION_TERM = "受理入账"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "受理号", "批次编号", "批次行号", "对应组号", "测点编号", "测位名称", "关联隐患点",
        "旧设备编号", "旧设备类型", "新设备编号", "新设备类型",
        "生效起始时间", "生效结束时间", "确认时间", "办理人", "状态说明", "备注说明",
    ]
    REQUIRED_FIELDS = ["受理号", "批次编号", "测点编号", "旧设备编号", "新设备编号"]
    STATUS_ORDER = ["待生效", "有效", "已被取代", "未办成"]
    ACTION_RULES = {}
    NEGATIVE_ACTIONS = []
