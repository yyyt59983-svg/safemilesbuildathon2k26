import { useMemo, useRef } from 'react'
import Map, { Layer, Marker, NavigationControl, Source } from 'react-map-gl/maplibre'
import 'maplibre-gl/dist/maplibre-gl.css'

/** Google hybrid (satellite + labels) — bright, high-detail 2D imagery. */
export const SATELLITE_STYLE = {
  version: 8,
  name: 'SafeMiles Google Hybrid',
  sources: {
    googleHybrid: {
      type: 'raster',
      tiles: [
        'https://mt0.google.com/vt/lyrs=y&x={x}&y={y}&z={z}',
        'https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}',
        'https://mt2.google.com/vt/lyrs=y&x={x}&y={y}&z={z}',
        'https://mt3.google.com/vt/lyrs=y&x={x}&y={y}&z={z}',
      ],
      tileSize: 256,
      attribution: '© Google',
      maxzoom: 20,
    },
  },
  layers: [
    {
      id: 'background',
      type: 'background',
      paint: { 'background-color': '#0d2a14' },
    },
    {
      id: 'satellite',
      type: 'raster',
      source: 'googleHybrid',
      paint: {
        'raster-opacity': 1,
        'raster-brightness-min': 0.28,
        'raster-brightness-max': 1,
        'raster-contrast': 0.35,
        'raster-saturation': 0.35,
      },
    },
  ],
}

/** Pure satellite without labels. */
export const SATELLITE_PURE_STYLE = {
  version: 8,
  name: 'SafeMiles Google Satellite',
  sources: {
    googleSat: {
      type: 'raster',
      tiles: [
        'https://mt0.google.com/vt/lyrs=s&x={x}&y={y}&z={z}',
        'https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}',
        'https://mt2.google.com/vt/lyrs=s&x={x}&y={y}&z={z}',
        'https://mt3.google.com/vt/lyrs=s&x={x}&y={y}&z={z}',
      ],
      tileSize: 256,
      attribution: '© Google',
      maxzoom: 20,
    },
  },
  layers: [
    {
      id: 'background',
      type: 'background',
      paint: { 'background-color': '#0d2a14' },
    },
    {
      id: 'satellite',
      type: 'raster',
      source: 'googleSat',
      paint: {
        'raster-opacity': 1,
        'raster-brightness-min': 0.3,
        'raster-brightness-max': 1,
        'raster-contrast': 0.38,
        'raster-saturation': 0.35,
      },
    },
  ],
}

const STREETS_STYLE = 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json'

const CATEGORY_COLOR = {
  BLACKSPOT: '#FF3B30',
  GHAT: '#FFD60A',
  LANDSLIDE: '#FF9500',
  THEFT: '#8E8E93',
  WEATHER: '#5AC8FA',
}

function circleCoords(lon, lat, radiusM, steps = 48) {
  const coords = []
  const cosLat = Math.max(0.1, Math.cos((lat * Math.PI) / 180))
  for (let i = 0; i <= steps; i++) {
    const a = (i / steps) * Math.PI * 2
    const dx = (radiusM * Math.cos(a)) / (111320 * cosLat)
    const dy = (radiusM * Math.sin(a)) / 110540
    coords.push([lon + dx, lat + dy])
  }
  return coords
}

function VehicleMarker({ longitude, latitude, heading }) {
  return (
    <Marker longitude={longitude} latitude={latitude} anchor="center" rotation={heading}>
      <div className="vehicle-marker">
        <svg width="36" height="36" viewBox="0 0 36 36">
          <circle cx="18" cy="18" r="16" fill="rgba(10,132,255,0.28)" />
          <circle cx="18" cy="18" r="10" fill="#0A84FF" stroke="#fff" strokeWidth="2.5" />
          <path d="M18 8 L24 22 L18 19 L12 22 Z" fill="#fff" />
        </svg>
      </div>
    </Marker>
  )
}

function HazardPin({ h, selected, onClick }) {
  const color = CATEGORY_COLOR[h.category] || '#FF3B30'
  return (
    <Marker
      longitude={h.longitude}
      latitude={h.latitude}
      anchor="bottom"
      onClick={(e) => {
        e.originalEvent.stopPropagation()
        onClick?.(h)
      }}
    >
      <div className={`hazard-pin ${selected || h.approaching ? 'hot' : ''}`} style={{ '--pin': color }}>
        <span className="hazard-pin__icon">
          <span>!</span>
        </span>
        {(selected || h.approaching) && (
          <span className="hazard-pin__label">
            {h.distance_m != null ? `${Math.round(h.distance_m)}m` : h.title}
          </span>
        )}
      </div>
    </Marker>
  )
}

const MERCHANT_ICON = {
  PUNCTURE: '🛞',
  MECHANIC: '🔧',
  CRANE: '🏗️',
  CLINIC: '🏥',
}

const POI_ICON = {
  FUEL_PUMP: '⛽',
  DHABA: '🍽️',
  REST_STOP: '🛏️',
  TRUCK_PARK: '🅿️',
}

function osmPinMeta(cat = '') {
  const c = String(cat).toLowerCase()
  if (c.includes('restaurant') || c.includes('fast_food') || c.includes('food')) return { cls: 'food', icon: '🍽️' }
  if (c.includes('cafe') || c.includes('coffee')) return { cls: 'food', icon: '☕' }
  if (c.includes('bakery')) return { cls: 'food', icon: '🥐' }
  if (c.includes('pharmacy')) return { cls: 'health', icon: '💊' }
  if (c.includes('hospital') || c.includes('clinic')) return { cls: 'health', icon: '🏥' }
  if (c.includes('supermarket') || c.includes('convenience') || c.includes('shop') || c.includes('store') || c.includes('mall')) {
    return { cls: 'shop', icon: '🛍️' }
  }
  if (c.includes('fuel') || c.includes('gas')) return { cls: 'service', icon: '⛽' }
  if (c.includes('car_repair') || c.includes('mechanic')) return { cls: 'service', icon: '🔧' }
  if (c.includes('atm') || c.includes('bank')) return { cls: 'finance', icon: '🏦' }
  return { cls: 'shop', icon: '📍' }
}

function styleForMode(mode) {
  if (mode === 'streets') return STREETS_STYLE
  if (mode === 'satellite-pure') return SATELLITE_PURE_STYLE
  return SATELLITE_STYLE
}

const ALT_COLORS = ['#FFD60A', '#30D158', '#AF52DE', '#FF9F0A', '#64D2FF', '#FF375F', '#BF5AF2', '#32ADE6']

export default function SafeMap({
  viewState,
  onMove,
  vehicle,
  hazards,
  merchants,
  pois,
  osmPlaces = [],
  triggerRadiusM,
  selectedId,
  onSelectHazard,
  routeCoords,
  altRoutes = [],
  selectedRouteIdx = 0,
  onSelectRouteIdx,
  networkEdges = [],
  closedEdges = [],
  originNode = null,
  destNode = null,
  selectedPlace = null,
  onSelectPlace,
  hmmMatch = null,
  onMapClick,
  mapMode = 'satellite',
}) {
  const mapRef = useRef(null)
  const style = styleForMode(mapMode)

  const networkGeo = useMemo(
    () => ({
      type: 'FeatureCollection',
      features: networkEdges
        .filter((e) => e.id.endsWith('_fwd'))
        .map((e) => ({
          type: 'Feature',
          properties: {
            id: e.id,
            closed: closedEdges.includes(e.id) || closedEdges.includes(e.id.replace('_fwd', '_rev')),
            roadClass: e.road_class,
          },
          geometry: { type: 'LineString', coordinates: e.geometry || [] },
        })),
    }),
    [networkEdges, closedEdges],
  )

  const altRoutesGeo = useMemo(
    () => ({
      type: 'FeatureCollection',
      features: altRoutes
        .map((r, idx) => ({ r, idx }))
        .filter(({ r, idx }) => idx !== selectedRouteIdx && r.geometry?.length > 1)
        .map(({ r, idx }) => ({
          type: 'Feature',
          properties: {
            idx,
            color: ALT_COLORS[idx % ALT_COLORS.length],
          },
          geometry: { type: 'LineString', coordinates: r.geometry },
        })),
    }),
    [altRoutes, selectedRouteIdx],
  )

  const hmmRawGeo = useMemo(() => {
    if (!hmmMatch?.matched_points?.length) return null
    return {
      type: 'FeatureCollection',
      features: hmmMatch.matched_points.map((pt, i) => ({
        type: 'Feature',
        properties: { idx: i, offset: pt.offset_m },
        geometry: { type: 'Point', coordinates: [pt.raw_lon, pt.raw_lat] },
      })),
    }
  }, [hmmMatch])

  const hmmSnappedGeo = useMemo(() => {
    if (!hmmMatch?.geometry?.length) return null
    return {
      type: 'Feature',
      properties: {},
      geometry: { type: 'LineString', coordinates: hmmMatch.geometry },
    }
  }, [hmmMatch])

  const merchantGeo = useMemo(
    () => ({
      type: 'FeatureCollection',
      features: merchants.map((m) => ({
        type: 'Feature',
        properties: { id: m.id, name: m.business_name, domain: m.service_domain },
        geometry: { type: 'Point', coordinates: [m.longitude, m.latitude] },
      })),
    }),
    [merchants],
  )

  const poiGeo = useMemo(
    () => ({
      type: 'FeatureCollection',
      features: pois.map((p) => ({
        type: 'Feature',
        properties: { id: p.id, name: p.name, type: p.poi_type },
        geometry: { type: 'Point', coordinates: [p.longitude, p.latitude] },
      })),
    }),
    [pois],
  )

  const routeGeo = useMemo(
    () => ({
      type: 'Feature',
      properties: {},
      geometry: { type: 'LineString', coordinates: routeCoords || [] },
    }),
    [routeCoords],
  )

  const hazardZonesGeo = useMemo(() => {
    const ghatOuter = []
    const ghatInner = []
    const accOuter = []
    const accRing = []
    const slideOuter = []
    const slideInner = []
    const theftOuter = []
    const theftInner = []

    for (const h of hazards || []) {
      const r = Math.max(350, h.base_radius_meters || 450)
      if (h.category === 'GHAT') {
        ghatOuter.push({
          type: 'Feature',
          properties: { id: h.id, title: h.title, kind: 'ghat' },
          geometry: { type: 'Polygon', coordinates: [circleCoords(h.longitude, h.latitude, r * 1.45)] },
        })
        ghatInner.push({
          type: 'Feature',
          properties: { id: h.id, title: h.title, kind: 'ghat' },
          geometry: { type: 'Polygon', coordinates: [circleCoords(h.longitude, h.latitude, r * 0.85)] },
        })
      } else if (h.category === 'LANDSLIDE') {
        slideOuter.push({
          type: 'Feature',
          properties: { id: h.id, title: h.title, kind: 'landslide' },
          geometry: { type: 'Polygon', coordinates: [circleCoords(h.longitude, h.latitude, r * 1.4)] },
        })
        slideInner.push({
          type: 'Feature',
          properties: { id: h.id, title: h.title, kind: 'landslide' },
          geometry: { type: 'Polygon', coordinates: [circleCoords(h.longitude, h.latitude, r * 0.85)] },
        })
      } else if (h.category === 'THEFT') {
        theftOuter.push({
          type: 'Feature',
          properties: { id: h.id, title: h.title, kind: 'theft' },
          geometry: { type: 'Polygon', coordinates: [circleCoords(h.longitude, h.latitude, r * 1.35)] },
        })
        theftInner.push({
          type: 'Feature',
          properties: { id: h.id, title: h.title, kind: 'theft' },
          geometry: { type: 'Polygon', coordinates: [circleCoords(h.longitude, h.latitude, r * 0.85)] },
        })
      } else if (h.category === 'BLACKSPOT') {
        accOuter.push({
          type: 'Feature',
          properties: { id: h.id, title: h.title, kind: 'accident' },
          geometry: { type: 'Polygon', coordinates: [circleCoords(h.longitude, h.latitude, r * 1.35)] },
        })
        accRing.push({
          type: 'Feature',
          properties: { id: h.id, title: h.title, kind: 'accident' },
          geometry: { type: 'Polygon', coordinates: [circleCoords(h.longitude, h.latitude, r)] },
        })
      }
    }

    return {
      ghatOuter: { type: 'FeatureCollection', features: ghatOuter },
      ghatInner: { type: 'FeatureCollection', features: ghatInner },
      accOuter: { type: 'FeatureCollection', features: accOuter },
      accRing: { type: 'FeatureCollection', features: accRing },
      slideOuter: { type: 'FeatureCollection', features: slideOuter },
      slideInner: { type: 'FeatureCollection', features: slideInner },
      theftOuter: { type: 'FeatureCollection', features: theftOuter },
      theftInner: { type: 'FeatureCollection', features: theftInner },
    }
  }, [hazards])

  const radiusGeo = useMemo(() => {
    if (!vehicle) return null
    const r = triggerRadiusM || 250
    return {
      type: 'Feature',
      properties: {},
      geometry: { type: 'Polygon', coordinates: [circleCoords(vehicle.longitude, vehicle.latitude, r, 64)] },
    }
  }, [vehicle, triggerRadiusM])

  const handleClick = (evt) => {
    const routeFeat = evt.features?.find((f) => f.layer?.id === 'alt-routes-line')
    if (routeFeat && onSelectRouteIdx) {
      onSelectRouteIdx(Number(routeFeat.properties.idx))
      return
    }
    const zoneFeat = evt.features?.find((f) =>
      ['acc-zone-outer-fill', 'ghat-zone-outer-fill', 'landslide-zone-outer-fill', 'theft-zone-outer-fill'].includes(
        f.layer?.id,
      ),
    )
    if (zoneFeat && onSelectHazard) {
      const hz = hazards.find((h) => h.id === zoneFeat.properties.id)
      if (hz) {
        onSelectHazard(hz)
        return
      }
    }
    if (onMapClick && evt.lngLat) {
      onMapClick({ lat: evt.lngLat.lat, lon: evt.lngLat.lng })
    }
  }

  return (
    <Map
      key={mapMode}
      ref={mapRef}
      {...viewState}
      onMove={onMove}
      onClick={handleClick}
      interactiveLayerIds={[
        'alt-routes-line',
        'acc-zone-outer-fill',
        'ghat-zone-outer-fill',
        'landslide-zone-outer-fill',
        'theft-zone-outer-fill',
      ]}
      mapStyle={style}
      style={{ width: '100%', height: '100%' }}
      attributionControl={false}
      maxPitch={0}
      reuseMaps={false}
    >
      <NavigationControl position="bottom-right" showCompass visualizePitch={false} />

      {closedEdges.length > 0 && networkGeo.features.length > 0 && (
        <Source id="road-network" type="geojson" data={networkGeo}>
          <Layer
            id="road-network-closed"
            type="line"
            filter={['==', ['get', 'closed'], true]}
            paint={{
              'line-color': '#FF3B30',
              'line-width': 5,
              'line-dasharray': [2, 1],
              'line-opacity': 0.95,
            }}
          />
        </Source>
      )}

      {altRoutesGeo.features.length > 0 && (
        <Source id="alt-routes" type="geojson" data={altRoutesGeo}>
          <Layer
            id="alt-routes-line"
            type="line"
            layout={{ 'line-cap': 'round', 'line-join': 'round' }}
            paint={{
              'line-color': ['get', 'color'],
              'line-width': 4.5,
              'line-opacity': 0.68,
            }}
          />
        </Source>
      )}

      {routeCoords?.length > 1 && (
        <Source id="route" type="geojson" data={routeGeo}>
          <Layer
            id="route-glow"
            type="line"
            layout={{ 'line-cap': 'round', 'line-join': 'round' }}
            paint={{
              'line-color': '#0A84FF',
              'line-width': 16,
              'line-opacity': 0.42,
              'line-blur': 3,
            }}
          />
          <Layer
            id="route-line"
            type="line"
            layout={{ 'line-cap': 'round', 'line-join': 'round' }}
            paint={{
              'line-color': '#5AC8FA',
              'line-width': 7,
              'line-opacity': 1,
            }}
          />
        </Source>
      )}

      {hmmSnappedGeo && (
        <Source id="hmm-snapped" type="geojson" data={hmmSnappedGeo}>
          <Layer
            id="hmm-snapped-line"
            type="line"
            paint={{
              'line-color': '#30D158',
              'line-width': 5,
              'line-opacity': 0.95,
            }}
          />
        </Source>
      )}

      {hmmRawGeo && (
        <Source id="hmm-raw" type="geojson" data={hmmRawGeo}>
          <Layer
            id="hmm-raw-pts"
            type="circle"
            paint={{
              'circle-radius': 5.5,
              'circle-color': '#FF3B30',
              'circle-stroke-width': 2,
              'circle-stroke-color': '#fff',
            }}
          />
        </Source>
      )}

      {hazardZonesGeo.ghatOuter.features.length > 0 && (
        <>
          <Source id="ghat-zones-outer" type="geojson" data={hazardZonesGeo.ghatOuter}>
            <Layer
              id="ghat-zone-outer-fill"
              type="fill"
              paint={{ 'fill-color': '#FFD60A', 'fill-opacity': 0.16 }}
            />
            <Layer
              id="ghat-zone-outer-blur"
              type="line"
              paint={{
                'line-color': '#FFD60A',
                'line-width': 10,
                'line-blur': 6,
                'line-opacity': 0.42,
              }}
            />
          </Source>
          <Source id="ghat-zones-inner" type="geojson" data={hazardZonesGeo.ghatInner}>
            <Layer
              id="ghat-zone-inner-fill"
              type="fill"
              paint={{ 'fill-color': '#FFCC00', 'fill-opacity': 0.28 }}
            />
            <Layer
              id="ghat-zone-inner-ring"
              type="line"
              paint={{
                'line-color': '#FFE640',
                'line-width': 2.5,
                'line-opacity': 0.8,
              }}
            />
          </Source>
        </>
      )}

      {hazardZonesGeo.accOuter.features.length > 0 && (
        <>
          <Source id="acc-zones-outer" type="geojson" data={hazardZonesGeo.accOuter}>
            <Layer
              id="acc-zone-outer-fill"
              type="fill"
              paint={{ 'fill-color': '#FF3B30', 'fill-opacity': 0.14 }}
            />
            <Layer
              id="acc-zone-outer-blur"
              type="line"
              paint={{
                'line-color': '#FF3B30',
                'line-width': 14,
                'line-blur': 8,
                'line-opacity': 0.46,
              }}
            />
          </Source>
          <Source id="acc-zones-ring" type="geojson" data={hazardZonesGeo.accRing}>
            <Layer
              id="acc-zone-ring-glow"
              type="line"
              paint={{
                'line-color': '#FF2D20',
                'line-width': 6,
                'line-blur': 3,
                'line-opacity': 0.72,
              }}
            />
            <Layer
              id="acc-zone-ring-core"
              type="line"
              paint={{
                'line-color': '#FF453A',
                'line-width': 2.5,
                'line-opacity': 0.95,
              }}
            />
          </Source>
        </>
      )}

      {hazardZonesGeo.slideOuter.features.length > 0 && (
        <>
          <Source id="landslide-zones-outer" type="geojson" data={hazardZonesGeo.slideOuter}>
            <Layer
              id="landslide-zone-outer-fill"
              type="fill"
              paint={{ 'fill-color': '#FF9500', 'fill-opacity': 0.16 }}
            />
            <Layer
              id="landslide-zone-outer-blur"
              type="line"
              paint={{
                'line-color': '#FF9500',
                'line-width': 10,
                'line-blur': 6,
                'line-opacity': 0.48,
              }}
            />
          </Source>
          <Source id="landslide-zones-inner" type="geojson" data={hazardZonesGeo.slideInner}>
            <Layer
              id="landslide-zone-inner-fill"
              type="fill"
              paint={{ 'fill-color': '#FF7A00', 'fill-opacity': 0.28 }}
            />
            <Layer
              id="landslide-zone-inner-ring"
              type="line"
              paint={{
                'line-color': '#FFB340',
                'line-width': 2.5,
                'line-opacity': 0.85,
              }}
            />
          </Source>
        </>
      )}

      {hazardZonesGeo.theftOuter.features.length > 0 && (
        <>
          <Source id="theft-zones-outer" type="geojson" data={hazardZonesGeo.theftOuter}>
            <Layer
              id="theft-zone-outer-fill"
              type="fill"
              paint={{ 'fill-color': '#8E8E93', 'fill-opacity': 0.2 }}
            />
            <Layer
              id="theft-zone-outer-blur"
              type="line"
              paint={{
                'line-color': '#8E8E93',
                'line-width': 10,
                'line-blur': 6,
                'line-opacity': 0.5,
              }}
            />
          </Source>
          <Source id="theft-zones-inner" type="geojson" data={hazardZonesGeo.theftInner}>
            <Layer
              id="theft-zone-inner-fill"
              type="fill"
              paint={{ 'fill-color': '#636366', 'fill-opacity': 0.3 }}
            />
            <Layer
              id="theft-zone-inner-ring"
              type="line"
              paint={{
                'line-color': '#AEAEB2',
                'line-width': 2.5,
                'line-opacity': 0.88,
              }}
            />
          </Source>
        </>
      )}

      {radiusGeo && (
        <Source id="trigger-r" type="geojson" data={radiusGeo}>
          <Layer
            id="trigger-fill"
            type="fill"
            paint={{ 'fill-color': '#0A84FF', 'fill-opacity': 0.14 }}
          />
          <Layer
            id="trigger-outline"
            type="line"
            paint={{
              'line-color': '#ffffff',
              'line-width': 2.5,
              'line-dasharray': [2, 2],
              'line-opacity': 0.9,
            }}
          />
        </Source>
      )}

      {originNode && (
        <Marker longitude={originNode.lon} latitude={originNode.lat} anchor="bottom">
          <div className="endpoint-pin origin">A</div>
        </Marker>
      )}

      {destNode && (
        <Marker longitude={destNode.lon} latitude={destNode.lat} anchor="bottom">
          <div className="endpoint-pin dest">B</div>
        </Marker>
      )}

      {(merchants || []).map((m) => {
        const isSel = selectedPlace?.kind === 'merchant' && selectedPlace?.id === m.id
        return (
          <Marker
            key={`m-${m.id}`}
            longitude={m.longitude}
            latitude={m.latitude}
            anchor="center"
            onClick={(e) => {
              e.originalEvent.stopPropagation()
              onSelectPlace?.({
                kind: 'merchant',
                id: m.id,
                name: m.business_name,
                category: m.service_domain.toLowerCase(),
                category_label: m.service_domain.replace('_', ' '),
                address: `${m.latitude.toFixed(4)}, ${m.longitude.toFixed(4)}`,
                subtitle: `${m.service_domain} · ₹${Math.round(m.callout_fee_standard || 0)}${m.is_24_7 ? ' · 24/7' : ''}`,
                phone: m.phone_verified,
                opening_hours: m.is_24_7 ? 'Open 24 hours' : 'Standard hours',
                description: `Verified roadside partner · Rating ★ ${(m.rating || 4.6).toFixed(1)}`,
                rating: m.rating,
                fee: m.callout_fee_standard,
                is_24_7: m.is_24_7,
                lat: m.latitude,
                lon: m.longitude,
                data: m,
              })
            }}
          >
            <button
              type="button"
              className={`map-shop-pin merchant ${m.service_domain === 'CLINIC' ? 'clinic' : ''} ${isSel ? 'selected' : ''}`}
              title={`${m.business_name} (${m.service_domain})`}
            >
              <span>{MERCHANT_ICON[m.service_domain] || '🔧'}</span>
            </button>
          </Marker>
        )
      })}

      {(pois || []).map((p) => {
        const isSel = selectedPlace?.kind === 'poi' && selectedPlace?.id === p.id
        return (
          <Marker
            key={`p-${p.id}`}
            longitude={p.longitude}
            latitude={p.latitude}
            anchor="center"
            onClick={(e) => {
              e.originalEvent.stopPropagation()
              onSelectPlace?.({
                kind: 'poi',
                id: p.id,
                name: p.name,
                category: p.poi_type.toLowerCase(),
                category_label: p.poi_type.replace('_', ' '),
                address: `${p.latitude.toFixed(4)}, ${p.longitude.toFixed(4)}`,
                subtitle: `${p.poi_type.replace('_', ' ')}${p.notes ? ` · ${p.notes}` : ''}`,
                opening_hours: p.is_24_7 ? 'Open 24 hours' : undefined,
                description: p.notes,
                is_24_7: p.is_24_7,
                lat: p.latitude,
                lon: p.longitude,
                data: p,
              })
            }}
          >
            <button
              type="button"
              className={`map-shop-pin poi ${isSel ? 'selected' : ''}`}
              title={`${p.name} (${p.poi_type})`}
            >
              <span>{POI_ICON[p.poi_type] || '📍'}</span>
            </button>
          </Marker>
        )
      })}

      {(osmPlaces || []).map((op) => {
        const meta = osmPinMeta(op.category)
        const isSel = selectedPlace?.id === op.id
        const showLabel = (viewState?.zoom || 0) >= 13.0 || isSel
        return (
          <Marker
            key={op.id}
            longitude={op.lon}
            latitude={op.lat}
            anchor="left"
            onClick={(e) => {
              e.originalEvent.stopPropagation()
              onSelectPlace?.(op)
            }}
          >
            <button type="button" className={`osm-pin-wrap ${isSel ? 'selected' : ''}`} title={op.name}>
              <span className={`osm-pin-dot ${meta.cls}`}>{meta.icon}</span>
              {showLabel && <span className="osm-pin-lbl">{op.name}</span>}
            </button>
          </Marker>
        )
      })}

      {vehicle && (
        <VehicleMarker
          longitude={vehicle.longitude}
          latitude={vehicle.latitude}
          heading={vehicle.heading || 0}
        />
      )}
    </Map>
  )
}
