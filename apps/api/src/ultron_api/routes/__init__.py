"""Modular FastAPI routers for ULTRON API."""

from ultron_api.routes.agents import router as agents_router
from ultron_api.routes.auth import router as auth_router
from ultron_api.routes.backtests import router as backtests_router
from ultron_api.routes.broker import router as broker_router
from ultron_api.routes.calendar import router as calendar_router
from ultron_api.routes.downloads import router as downloads_router
from ultron_api.routes.experiments import router as experiments_router
from ultron_api.routes.health import metrics_router
from ultron_api.routes.health import router as health_router
from ultron_api.routes.intelligence import router as intelligence_router
from ultron_api.routes.journal import router as journal_router
from ultron_api.routes.market import router as market_router
from ultron_api.routes.orders import router as orders_router
from ultron_api.routes.portfolio import router as portfolio_router
from ultron_api.routes.positions import router as positions_router
from ultron_api.routes.registry import router as registry_router
from ultron_api.routes.reports import router as reports_router
from ultron_api.routes.risk import router as risk_router
from ultron_api.routes.settings import router as settings_router
from ultron_api.routes.shadow import router as shadow_router
from ultron_api.routes.signals import router as signals_router
from ultron_api.routes.strategies import router as strategies_router

ALL_API_ROUTERS = (
    auth_router,
    health_router,
    metrics_router,
    broker_router,
    downloads_router,
    market_router,
    intelligence_router,
    agents_router,
    strategies_router,
    signals_router,
    risk_router,
    orders_router,
    positions_router,
    portfolio_router,
    journal_router,
    backtests_router,
    experiments_router,
    shadow_router,
    registry_router,
    calendar_router,
    reports_router,
    settings_router,
)

__all__ = ["ALL_API_ROUTERS"]
