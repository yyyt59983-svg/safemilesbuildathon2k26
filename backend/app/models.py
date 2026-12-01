from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, Integer, Numeric, String, Text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.config import settings


class Base(DeclarativeBase):
    pass


class HazardGeofence(Base):
    """Matches production schema: hazard_geofences (PostGIS Point → lat/lon)."""

    __tablename__ = "hazard_geofences"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)  # BLACKSPOT|GHAT|LANDSLIDE|WEATHER
    elevation_delta: Mapped[float] = mapped_column(Float, default=0.0)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    base_radius_meters: Mapped[int] = mapped_column(Integer, default=350)
    voice_script: Mapped[str] = mapped_column(Text, default="")


class RoadsideMerchant(Base):
    """Matches production schema: roadside_merchants."""

    __tablename__ = "roadside_merchants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    business_name: Mapped[str] = mapped_column(String(150), nullable=False)
    service_domain: Mapped[str] = mapped_column(String(50), nullable=False)
    phone_verified: Mapped[str] = mapped_column(String(20), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    callout_fee_standard: Mapped[float] = mapped_column(Numeric(8, 2), default=0.00)
    emergency_surcharge: Mapped[float] = mapped_column(Numeric(8, 2), default=0.00)
    is_24_7: Mapped[bool] = mapped_column(Boolean, default=True)
    rating: Mapped[float] = mapped_column(Float, default=4.5)


class TransitPOI(Base):
    """Offline-cached highway amenities."""

    __tablename__ = "transit_pois"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    poi_type: Mapped[str] = mapped_column(String(40), nullable=False)  # DHABA|REST_STOP|TRUCK_PARK|CLINIC
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    is_24_7: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default="")


class SOSDispatch(Base):
    __tablename__ = "sos_dispatches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    vehicle_model: Mapped[str] = mapped_column(String(100), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    diagnostic_code: Mapped[str] = mapped_column(String(40), default="GENERAL")
    merchant_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="DISPATCHED")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


engine = create_async_engine(settings.database_url, echo=False)
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db():
    async with SessionLocal() as session:
        yield session


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
