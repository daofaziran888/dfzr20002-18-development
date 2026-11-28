"""业务路由汇总：通用资源路由 + 跨模块会展引擎 + 现场调度。"""
from __future__ import annotations

from app.routers.dispatch_routes import dispatch_router
from app.routers.exhibition_routes import exhibition_router
from app.routers.resource import router as resource_router

# Match fixed exhibition / dispatch paths before /api/{module}/{entry_id}.
ROUTERS = [dispatch_router, exhibition_router, resource_router]
