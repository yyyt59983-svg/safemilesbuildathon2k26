from pathlib import Path

from pydantic_settings import BaseSettings

_DB_PATH = (Path(__file__).resolve().parent.parent / "safemiles.db").as_posix()


class Settings(BaseSettings):
    app_name: str = "SafeMiles Telematics API"
    database_url: str = f"sqlite+aiosqlite:///{_DB_PATH}"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    open_meteo_url: str = "https://api.open-meteo.com/v1/forecast"
    r_min_meters: float = 250.0
    t_reaction_seconds: float = 12.0
    sos_radius_km: float = 15.0
    corridor_buffer_km: float = 40.0

    class Config:
        env_file = ".env"


settings = Settings()
