"""业务路由汇总：换机受理专用路由先于通用资源路由注册，避免动态段抢先匹配。"""
from __future__ import annotations

from app.routers import replacement, resource

ROUTERS = [replacement, resource]
