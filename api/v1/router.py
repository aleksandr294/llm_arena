from fastapi import APIRouter

from api.v1.endpoints import (
    auth,
    compressors,
    datasets,
    evaluations,
    experiments,
    health,
    mcp_servers,
    metrics,
    organizations,
    users,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(datasets.router)
api_v1_router.include_router(experiments.router)
api_v1_router.include_router(evaluations.router)
api_v1_router.include_router(mcp_servers.router)
api_v1_router.include_router(compressors.router)
api_v1_router.include_router(metrics.router)
api_v1_router.include_router(organizations.router)
api_v1_router.include_router(users.router)
