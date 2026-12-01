from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import router
from app.config import settings
from app.models import SessionLocal, init_db
from app.risk import get_risk_predictor
from app.routing import get_routing_engine
from app.schemas import RiskTelemetryRequest
from app.seed import seed_if_empty


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    async with SessionLocal() as db:
        await seed_if_empty(db)
    get_routing_engine()
    get_risk_predictor()
    yield


app = FastAPI(title=settings.app_name, version="2.4.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api/v1")


@app.get("/")
async def root():
    return {
        "name": "SafeMiles",
        "version": "2.4",
        "docs": "/docs",
        "motto": "Prevent collisions before they manifest",
    }


@app.post("/predict-risk")
async def predict_risk_root(payload: RiskTelemetryRequest):
    return get_risk_predictor().predict_point(
        lat=payload.lat,
        lon=payload.lon,
        speed_kmh=payload.speed_kmh,
        weather=payload.weather,
        visibility_m=payload.visibility_m,
        is_night=payload.is_night,
        curvature_deg=payload.curvature_deg,
    )
