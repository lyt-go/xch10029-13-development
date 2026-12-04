"""监测设备领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class MonitorDeviceService(BaseModuleService):
    MODULE = "monitor_device"
    ENTITY = "仪器档案"
    OPERATION_TERM = "安装注册"
    ACTION_HOLD = None
    LIST_FIELDS = ["设备编号", "设备类型", "安装位置", "关联隐患点", "测点编号", "精度指标", "校准日期", "校准状态", "数据频率", "负责人", "备注说明"]
    REQUIRED_FIELDS = ["设备编号", "设备类型", "安装位置"]
    STATUS_ORDER = ["待安装", "正常运行", "数据异常", "已停用"]
    ACTION_RULES = {"安装注册": "正常运行", "校准登记": "数据异常", "故障报修": "已停用", "停用设备": "待安装"}
    NEGATIVE_ACTIONS = ["停用设备"]
