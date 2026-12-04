"""业务路由汇总：启动凭证固定路径在前，通用资源动态路径在后。"""
from __future__ import annotations

from app.routers import resource, startup

ROUTERS = [startup, resource]
