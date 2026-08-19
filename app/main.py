"""FastAPI 入口：uvicorn app.main:app（开发：uvicorn app.main:app --reload --port 8600）。

create_app 支持注入已装配的 TaskService/db（测试用）；生产默认装配真实组件。
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import agents as agents_api
from app.api import connectors as connectors_api
from app.api import eval as eval_api
from app.api import gateway as gateway_api
from app.api import health, knowledge, marketplace, memory, metadata, requirements, tasks
from app.db.db import Database

_WEB_DIR = Path(__file__).parent / "web"
_DEFAULT_DB = Path("data") / "app.db"


def create_app(task_service=None, db: Optional[Database] = None, eval_service=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.db = db if db is not None else Database(str(_DEFAULT_DB))
        if task_service is not None:
            app.state.tasks = task_service
        else:
            from app.services.task_service import build_task_service

            app.state.tasks = build_task_service(app.state.db)
        if eval_service is not None:
            app.state.eval = eval_service
        else:
            from circuit_agent.config import get_settings

            from app.services.eval_service import EvalService

            app.state.eval = EvalService(app.state.db, pdk_dir=get_settings().pdk_dir)
        from circuit_agent.config import get_settings

        from app.services.knowledge_service import KnowledgeService

        app.state.kb = KnowledgeService(get_settings().docs_dir)
        # M-A3：网关暴露（任务路由策略/成本报表/流式 SSE 的数据源）
        app.state.gateway = getattr(app.state.tasks, "gateway", None)
        # M-A4：Marketplace（目录 + 一键导入）
        from app.services.marketplace_service import MarketplaceService

        app.state.marketplace = MarketplaceService(app.state.db, app.state.tasks)
        # M-E1：统一元数据（产物链关系图）；runs/memory 路径与 TaskService 一致
        from app.services.metadata_service import MetadataService

        runs_root = getattr(app.state.tasks, "runs_root", Path("data") / "runs")
        app.state.metadata = MetadataService(
            app.state.db, runs_root=runs_root, memory_dir=runs_root.parent / "memory"
        )
        # M-E2：连接器适配层（EDA/PLM/ERP 模拟数据源 + 元数据图桥接）
        from app.services.connector_service import (
            ConnectorService, EDAConnector, ERPConnector, PLMConnector,
        )

        app.state.connectors = ConnectorService(
            [EDAConnector(), PLMConnector(), ERPConnector()], app.state.metadata
        )
        # M-D2：需求模板（自然语言→规格，LLM 复用任务编排同一 client）
        from app.services.requirement_service import RequirementService

        app.state.requirements = RequirementService(getattr(app.state.tasks.factory, "llm", None))
        yield
        app.state.db.close()

    app = FastAPI(title="circuit-agent", version="1.0.0", lifespan=lifespan)
    app.include_router(tasks.router, prefix="/api")
    app.include_router(eval_api.router, prefix="/api")
    app.include_router(memory.router, prefix="/api")
    app.include_router(agents_api.router, prefix="/api")
    app.include_router(knowledge.router, prefix="/api")
    app.include_router(gateway_api.router, prefix="/api")
    app.include_router(marketplace.router, prefix="/api")
    app.include_router(metadata.router, prefix="/api")
    app.include_router(connectors_api.router, prefix="/api")
    app.include_router(requirements.router, prefix="/api")
    app.include_router(health.router)
    if _WEB_DIR.is_dir():
        app.mount("/", StaticFiles(directory=str(_WEB_DIR), html=True), name="web")
    return app


app = create_app()
