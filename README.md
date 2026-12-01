# SafeMiles Telematics Platform v2.4

Offline-first vehicular telematics: velocity-scaled hazard geofencing, dual-sensor driver vigilance, voice HUD, and hyper-local roadside SOS commerce.

## Architecture

| Layer | Stack |
|-------|--------|
| Spatial API | FastAPI + SQLAlchemy (PostGIS-compatible schema) |
| Map HUD | React + Vite + MapLibre GL (2D Google-style basemap) |
| Edge vigilance | Webcam EAR heuristic + DeviceMotion / synthetic 50 Hz IMU |
| Voice HUD | Web Speech Synthesis with priority ducking |
| Offline | Corridor cache → localStorage (40 km buffer) |

## Spec coverage

- Velocity-scaled trigger radius: `R = max(250 m, v × 12 s)`
- Hazard categories: BLACKSPOT, GHAT, LANDSLIDE, WEATHER
- EAR & weaving escalation Levels 1–3
- SOS dispatch to merchants within 15 km + transparent fees
- Open-Meteo precipitation hazard endpoint
- Offline transit POIs (dhaba, rest stop, truck park, clinic)

## Run locally

### Backend

```bash
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

API docs: http://127.0.0.1:8000/docs

### Frontend

```bash
cd frontend
npm install
npm run dev
```

App: http://localhost:5173

## Demo flow

1. **Start demo drive** — simulated NH-48 (Khandala–Pune) corridor at ~90 km/h
2. Approach hazards → velocity-scaled alert + voice HUD
3. **Edge vigilance** — allow camera; optional **Sim fatigue** for micro-sleep alerts
4. **Cache offline** — store 40 km corridor package
5. **SOS** — dispatch nearest verified roadside vendor with fee disclosure
