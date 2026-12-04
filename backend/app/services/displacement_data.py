"""位移监测领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class DisplacementDataService(BaseModuleService):
    MODULE = "displacement_data"
    ENTITY = "位移数据"
    OPERATION_TERM = "采集录入"
    ACTION_HOLD = None
    LIST_FIELDS = ["关联设备", "关联隐患点", "测点编号", "入账类别", "水平位移", "垂直位移", "合位移", "方向角", "采集时间", "补录时间", "数据质量", "备注说明"]
    REQUIRED_FIELDS = ["关联设备", "水平位移", "垂直位移"]
    STATUS_ORDER = ["已采集", "正常范围", "加速变形", "临滑预警"]
    ACTION_RULES = {"采集录入": "正常范围", "标记正常": "加速变形", "加速警报": "临滑预警", "临滑预警": "已采集"}
    NEGATIVE_ACTIONS = []
