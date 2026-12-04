"""测点档案领域服务：位移监测测位主数据，设备与位移按测点编号关联。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class MeasurePointService(BaseModuleService):
    MODULE = "measure_point"
    ENTITY = "测点档案"
    OPERATION_TERM = "测点登记"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "测点编号", "测位名称", "关联隐患点", "监测类型", "位置描述",
        "负责人", "启用日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["测点编号", "测位名称", "关联隐患点"]
    STATUS_ORDER = ["待启用", "正常监测", "已停用"]
    ACTION_RULES = {"启用测点": "正常监测", "停用测点": "已停用"}
    NEGATIVE_ACTIONS = ["停用测点"]
