"""换机批次模块服务：通用资源路由分派到 replacement 领域逻辑。

富办理流程（建批/受理/中断/恢复/按行确认/冲突裁决）在
app/services/replacement.py 与 app/routers/replacement.py；
本类只负责把 /api/replacement_batch 通用 CRUD/动作接口接进来。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import replacement as domain


class ReplacementBatchService(BaseModuleService):
    MODULE = "replacement_batch"
    ENTITY = "换机批次"
    OPERATION_TERM = "批次办理"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "批次编号", "受理号", "批次类型", "测点编号", "测位名称", "关联隐患点",
        "办理人", "创建时间", "受理时间", "计划生效时间", "工作台状态", "中断时间", "备注说明",
    ]
    REQUIRED_FIELDS = ["批次编号", "测点编号"]
    STATUS_ORDER = ["待受理", "已受理", "已中断", "部分移交", "已完成"]
    ACTION_RULES = {"受理": "已受理", "中断办理": "已中断", "恢复办理": "已受理"}
    NEGATIVE_ACTIONS = ["中断办理"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 工作台富表单携带 items 时走批次领域建批（含设备校验、幂等重投、自动受理）
        if isinstance(values, dict) and values.get("items"):
            try:
                result = domain.create_batch(values)
                return result["batch"], []
            except domain.BatchError as exc:
                return None, [exc.message]
        return super().create_entry(values)

    def run_action(self, entry_id: int, action: str, payload: Any = None):
        return domain.generic_action(entry_id, action, payload)
