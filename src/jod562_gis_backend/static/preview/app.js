/**
 * JOD562 GIS Studio - Minimalist Enterprise Map API Inspector & Routing Client
 */

(function () {
  'use strict';

  // --- State ---
  let map = null;
  let interactionMode = 'view'; // 'view' | 'origin' | 'dest' | 'snap'
  let originCoord = null;
  let destCoord = null;
  let originMarker = null;
  let destMarker = null;
  let snapMarker = null;
  let currentRouteGeoJson = null;
  let calculatedRoutes = [];
  let selectedRouteIdx = 0;
  let selectedProfile = 'car';
  let isInspectRoadActive = false;

  // --- DOM Elements ---
  const elTopBar = document.getElementById('top-bar');
  const elStudioIsland = document.getElementById('studio-island');
  const elModeBadge = document.getElementById('mode-badge');
  const elModeText = document.getElementById('mode-text');
  const elAuthBadge = document.getElementById('auth-badge');
  const elAuthStatusText = document.getElementById('auth-status-text');
  const elBtnTheme = document.getElementById('btn-theme');
  const elThemeIconSun = document.getElementById('theme-icon-sun');
  const elThemeIconMoon = document.getElementById('theme-icon-moon');
  const elBtnToggleSidebar = document.getElementById('btn-toggle-sidebar');
  const elSelectStyleUrl = document.getElementById('select-style-url');
  const elBtnRefreshMap = document.getElementById('btn-refresh-map');
  const elBtnSetOrigin = document.getElementById('btn-set-origin');
  const elBtnSetDest = document.getElementById('btn-set-dest');
  const elBtnClearRoute = document.getElementById('btn-clear-route');
  const elDispOrigin = document.getElementById('disp-origin');
  const elDispDest = document.getElementById('disp-dest');
  const elSelectEngine = document.getElementById('select-engine');
  const elToggleAlternatives = document.getElementById('toggle-alternatives');
  const elBtnCalcRoute = document.getElementById('btn-calc-route');
  const elRouteResultsCard = document.getElementById('route-results-card');
  const elAltRoutesSection = document.getElementById('alt-routes-section');
  const elAltRoutesContainer = document.getElementById('alt-routes-container');
  const elResDistance = document.getElementById('res-distance');
  const elResDuration = document.getElementById('res-duration');
  const elResEngine = document.getElementById('res-engine');
  const elResCostLine = document.getElementById('res-cost-line');
  const elStepsContainer = document.getElementById('steps-container');
  const elBtnToggleInspectRoad = document.getElementById('btn-toggle-inspect-road');
  const elSnapResultCard = document.getElementById('snap-result-card');
  const elSnapName = document.getElementById('snap-name');
  const elSnapClass = document.getElementById('snap-class');
  const elSnapSpeed = document.getElementById('snap-speed');
  const elSnapDist = document.getElementById('snap-dist');
  const elSnapCoords = document.getElementById('snap-coords');
  const elAuthEnabledToggle = document.getElementById('auth-enabled-toggle');
  const elInputApiKey = document.getElementById('input-api-key');
  const elInputJwtToken = document.getElementById('input-jwt-token');
  const elBtnTestAuth = document.getElementById('btn-test-auth');
  const elHudCoords = document.getElementById('hud-coords');
  const elHudZoom = document.getElementById('hud-zoom');
  const elHudStatus = document.getElementById('hud-status');
  const elHudLatency = document.getElementById('hud-latency');
  const elToast = document.getElementById('toast');

  // --- Toast ---
  let toastTimer = null;
  function showToast(message, isError = false) {
    if (!elToast) return;
    elToast.textContent = message;
    elToast.style.borderColor = isError ? 'var(--rose)' : 'var(--border-medium)';
    elToast.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      elToast.classList.remove('show');
    }, 3200);
  }

  // --- Theme Management ---
  function initTheme() {
    const saved = localStorage.getItem('jod562_studio_theme') || 'dark';
    document.documentElement.setAttribute('data-theme', saved);
    updateThemeIcon(saved);
  }

  function toggleTheme() {
    const curr = document.documentElement.getAttribute('data-theme') || 'dark';
    const next = curr === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('jod562_studio_theme', next);
    updateThemeIcon(next);
  }

  function updateThemeIcon(theme) {
    if (theme === 'dark') {
      elThemeIconSun.style.display = 'block';
      elThemeIconMoon.style.display = 'none';
    } else {
      elThemeIconSun.style.display = 'none';
      elThemeIconMoon.style.display = 'block';
    }
  }

  // --- Auth Headers Helper ---
  function getAuthHeaders() {
    const headers = { 'Content-Type': 'application/json' };
    if (!elAuthEnabledToggle.checked) return headers;

    const apiKey = (elInputApiKey.value || '').trim();
    if (apiKey) {
      headers['X-API-Key'] = apiKey;
    }

    const jwtToken = (elInputJwtToken.value || '').trim();
    if (jwtToken) {
      headers['Authorization'] = `Bearer ${jwtToken.replace(/^Bearer\s+/i, '')}`;
    }

    return headers;
  }

  function updateAuthStatusBadge() {
    const enabled = elAuthEnabledToggle.checked;
    const hasKey = !!(elInputApiKey.value || '').trim();
    const hasJwt = !!(elInputJwtToken.value || '').trim();

    if (!enabled) {
      elAuthBadge.className = 'status-badge auth-unlocked';
      elAuthStatusText.textContent = 'Public Access';
    } else if (hasKey && hasJwt) {
      elAuthBadge.className = 'status-badge mode-active';
      elAuthStatusText.textContent = 'Dual-Auth Active';
    } else if (hasKey) {
      elAuthBadge.className = 'status-badge mode-active';
      elAuthStatusText.textContent = 'API Key Active';
    } else if (hasJwt) {
      elAuthBadge.className = 'status-badge mode-active';
      elAuthStatusText.textContent = 'JWT Bearer Active';
    } else {
      elAuthBadge.className = 'status-badge auth-locked';
      elAuthStatusText.textContent = 'Auth Enabled (No Key)';
    }
  }

  // --- Map Initialization & Styling ---
  let sessionNonce = Date.now();

  function getMapStyleDefinition(val) {
    if (val === 'osm-raster') {
      return {
        version: 8,
        sources: {
          'osm-raster': {
            type: 'raster',
            tiles: [
              'https://a.tile.openstreetmap.org/{z}/{x}/{y}.png',
              'https://b.tile.openstreetmap.org/{z}/{x}/{y}.png',
              'https://c.tile.openstreetmap.org/{z}/{x}/{y}.png'
            ],
            tileSize: 256,
            attribution: '&copy; OpenStreetMap contributors'
          }
        },
        layers: [
          {
            id: 'osm-raster-layer',
            type: 'raster',
            source: 'osm-raster',
            minzoom: 0,
            maxzoom: 19
          }
        ]
      };
    }
    return val;
  }

  function getVectorStyleUrl() {
    const val = elSelectStyleUrl.value;
    if (val === 'osm-raster') {
      return getMapStyleDefinition('osm-raster');
    }
    if (!val.startsWith('/v1/tiles')) {
      return val;
    }

    const params = [];
    const isAuth = elAuthEnabledToggle.checked;
    const apiKey = (elInputApiKey.value || '').trim();
    const el3dToggle = document.getElementById('layer-buildings-3d');

    if (el3dToggle && el3dToggle.checked) {
      params.push('buildings_3d=true');
    }
    if (isAuth && apiKey) {
      params.push('api_key=' + encodeURIComponent(apiKey));
    }
    if (sessionNonce) {
      params.push('_t=' + sessionNonce);
    }

    const qs = params.length > 0 ? '?' + params.join('&') : '';
    return `/v1/tiles/style.json${qs}`;
  }

  function refreshMapSource() {
    if (!map) return;
    sessionNonce = Date.now();
    const styleSource = getVectorStyleUrl();
    map.setStyle(styleSource);
    map.once('style.load', () => {
      initRouteLayers();
      initPoiInteractivity();
      syncLayerVisibility();
      if (currentRouteGeoJson && map.getSource('route-line-source')) {
        map.getSource('route-line-source').setData({
          type: 'FeatureCollection',
          features: [{ type: 'Feature', geometry: currentRouteGeoJson, properties: {} }]
        });
      }
    });
  }

  function initMap() {
    const styleSource = getVectorStyleUrl();

    map = new maplibregl.Map({
      container: 'map',
      style: styleSource,
      center: [72.5714, 23.0225], // Gujarat (Ahmedabad) default
      zoom: 12,
      pitch: 0,
      bearing: 0,
      attributionControl: true,
      localIdeographFontFamily: 'sans-serif',
      transformRequest: (url) => {
        const headers = {};
        const isAuth = elAuthEnabledToggle.checked;
        const apiKey = (elInputApiKey.value || '').trim();
        const jwt = (elInputJwtToken.value || '').trim();

        if (isAuth) {
          if (apiKey) headers['X-API-Key'] = apiKey;
          if (jwt) headers['Authorization'] = `Bearer ${jwt.replace(/^Bearer\s+/i, '')}`;
        }
        return { url, headers };
      }
    });

    map.addControl(new maplibregl.NavigationControl({ showCompass: true, visualizePitch: true }), 'top-right');

    map.on('mousemove', (e) => {
      elHudCoords.textContent = `${e.lngLat.lng.toFixed(5)}, ${e.lngLat.lat.toFixed(5)}`;
    });

    map.on('moveend', () => {
      elHudZoom.textContent = map.getZoom().toFixed(1);
    });

    map.on('load', () => {
      initRouteLayers();
      initPoiInteractivity();
      syncLayerVisibility();
      showToast('GIS Studio Map Ready');
    });

    map.on('click', handleMapClick);

    map.on('error', (e) => {
      console.warn('MapLibre error/fallback:', e);
      if (elSelectStyleUrl.value === '/v1/tiles/style.json' && (!e.error || e.error.status === 404)) {
        console.info('Switching to raster fallback...');
        elSelectStyleUrl.value = 'osm-raster';
        map.setStyle(getMapStyleDefinition('osm-raster'));
      }
    });
  }

  // --- Route GeoJSON Layers ---
  function initRouteLayers() {
    // 1. Alternative routes layers (rendered beneath primary)
    if (!map.getSource('alt-routes-source')) {
      map.addSource('alt-routes-source', {
        type: 'geojson',
        data: {
          type: 'FeatureCollection',
          features: []
        }
      });

      map.addLayer({
        id: 'alt-routes-casing',
        type: 'line',
        source: 'alt-routes-source',
        layout: {
          'line-join': 'round',
          'line-cap': 'round'
        },
        paint: {
          'line-color': '#0f172a',
          'line-width': 7,
          'line-opacity': 0.5
        }
      });

      map.addLayer({
        id: 'alt-routes-core',
        type: 'line',
        source: 'alt-routes-source',
        layout: {
          'line-join': 'round',
          'line-cap': 'round'
        },
        paint: {
          'line-color': '#94a3b8',
          'line-width': 4,
          'line-opacity': 0.75
        }
      });

      map.on('click', 'alt-routes-core', (e) => {
        if (e.features && e.features[0] && e.features[0].properties) {
          const routeIdx = e.features[0].properties.routeIndex;
          if (typeof routeIdx === 'number') {
            switchActiveRoute(routeIdx);
          }
        }
      });

      map.on('mouseenter', 'alt-routes-core', () => {
        if (interactionMode === 'view') map.getCanvas().style.cursor = 'pointer';
      });
      map.on('mouseleave', 'alt-routes-core', () => {
        if (interactionMode === 'view') map.getCanvas().style.cursor = '';
      });
    }

    // 2. Primary / Active route layers (rendered on top)
    if (!map.getSource('route-line-source')) {
      map.addSource('route-line-source', {
        type: 'geojson',
        data: {
          type: 'FeatureCollection',
          features: []
        }
      });

      // Route casing glow
      map.addLayer({
        id: 'route-line-casing',
        type: 'line',
        source: 'route-line-source',
        layout: {
          'line-join': 'round',
          'line-cap': 'round'
        },
        paint: {
          'line-color': '#0284c7',
          'line-width': 8,
          'line-opacity': 0.4
        }
      });

      // Route main polyline
      map.addLayer({
        id: 'route-line-core',
        type: 'line',
        source: 'route-line-source',
        layout: {
          'line-join': 'round',
          'line-cap': 'round'
        },
        paint: {
          'line-color': '#38bdf8',
          'line-width': 4,
          'line-opacity': 0.95
        }
      });
    }
  }

  // --- POI Layer Interactivity ---
  const poiLayerIds = ['pois-transit-landmarks', 'pois-commercial', 'pois-local'];

  function initPoiInteractivity() {
    poiLayerIds.forEach((layerId) => {
      if (!map.getLayer(layerId)) return;

      map.on('mouseenter', layerId, () => {
        if (interactionMode === 'view') {
          map.getCanvas().style.cursor = 'pointer';
        }
      });

      map.on('mouseleave', layerId, () => {
        if (interactionMode === 'view') {
          map.getCanvas().style.cursor = '';
        }
      });

      map.on('click', layerId, (e) => {
        if (interactionMode !== 'view') return;
        const feature = e.features && e.features[0];
        if (!feature) return;

        const props = feature.properties || {};
        const name = props.place_name || props.name || 'Unnamed Place';
        const type = props.place_type || 'Point of Interest';
        const group = props.category_group || '';

        const badgeHtml = group
          ? `<span style="display:inline-block;padding:2px 8px;font-size:10px;font-weight:600;text-transform:uppercase;border-radius:12px;background:rgba(56,189,248,0.15);color:#38bdf8;border:1px solid rgba(56,189,248,0.3);">${group}</span>`
          : '';

        const safeName = name.replace(/'/g, "\\'").replace(/"/g, '&quot;');
        const popupHtml = `
          <div style="font-family:inherit;min-width:180px;padding:6px 2px;">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;gap:8px;">
              <span style="font-size:11px;color:#94a3b8;font-weight:500;">${type}</span>
              ${badgeHtml}
            </div>
            <div style="font-size:14px;font-weight:600;color:#f8fafc;margin-bottom:10px;line-height:1.3;">
              ${name}
            </div>
            <div style="display:flex;gap:6px;margin-top:6px;">
              <button onclick="window.jodSetOriginFromPoi(${e.lngLat.lng}, ${e.lngLat.lat}, '${safeName}')" style="flex:1;font-size:11px;font-weight:500;padding:5px 8px;border-radius:6px;border:1px solid rgba(255,255,255,0.15);background:rgba(255,255,255,0.08);color:#f8fafc;cursor:pointer;">Start Here</button>
              <button onclick="window.jodSetDestFromPoi(${e.lngLat.lng}, ${e.lngLat.lat}, '${safeName}')" style="flex:1;font-size:11px;font-weight:500;padding:5px 8px;border-radius:6px;border:1px solid rgba(255,255,255,0.15);background:rgba(255,255,255,0.08);color:#f8fafc;cursor:pointer;">End Here</button>
            </div>
          </div>
        `;

        new maplibregl.Popup({ closeButton: true, closeOnClick: true, maxWidth: '280px', className: 'poi-map-popup' })
          .setLngLat(e.lngLat)
          .setHTML(popupHtml)
          .addTo(map);
      });
    });
  }

  window.jodSetOriginFromPoi = function (lng, lat, name) {
    placeOrigin(lng, lat);
    showToast(`Origin: ${name}`);
  };

  window.jodSetDestFromPoi = function (lng, lat, name) {
    placeDestination(lng, lat);
    showToast(`Destination: ${name}`);
  };

  // --- Mode Handling & Map Clicks ---
  function setInteractionMode(mode) {
    interactionMode = mode;
    elBtnSetOrigin.classList.toggle('active', mode === 'origin');
    elBtnSetDest.classList.toggle('active', mode === 'dest');

    if (mode === 'origin') {
      elModeBadge.classList.add('mode-active');
      elModeText.textContent = 'Click map for Origin';
      map.getCanvas().style.cursor = 'crosshair';
    } else if (mode === 'dest') {
      elModeBadge.classList.add('mode-active');
      elModeText.textContent = 'Click map for Destination';
      map.getCanvas().style.cursor = 'crosshair';
    } else if (mode === 'snap') {
      elModeBadge.classList.add('mode-active');
      elModeText.textContent = 'Click to Snap Road';
      map.getCanvas().style.cursor = 'crosshair';
    } else {
      elModeBadge.classList.remove('mode-active');
      elModeText.textContent = 'Map View';
      map.getCanvas().style.cursor = '';
    }
  }

  function handleMapClick(e) {
    const { lng, lat } = e.lngLat;

    if (interactionMode === 'origin') {
      placeOrigin(lng, lat);
      setInteractionMode('view');
    } else if (interactionMode === 'dest') {
      placeDestination(lng, lat);
      setInteractionMode('view');
    } else if (interactionMode === 'snap' || isInspectRoadActive) {
      inspectNearestRoad(lng, lat);
    }
  }

  function placeOrigin(lng, lat) {
    originCoord = { lng, lat };
    elDispOrigin.textContent = `${lng.toFixed(5)}, ${lat.toFixed(5)}`;

    if (!originMarker) {
      const el = document.createElement('div');
      el.className = 'origin-marker-pin';
      originMarker = new maplibregl.Marker({ element: el }).setLngLat([lng, lat]).addTo(map);
    } else {
      originMarker.setLngLat([lng, lat]);
    }
    checkCanCalculateRoute();
    showToast('Origin point set');
  }

  function placeDestination(lng, lat) {
    destCoord = { lng, lat };
    elDispDest.textContent = `${lng.toFixed(5)}, ${lat.toFixed(5)}`;

    if (!destMarker) {
      const el = document.createElement('div');
      el.className = 'dest-marker-pin';
      destMarker = new maplibregl.Marker({ element: el }).setLngLat([lng, lat]).addTo(map);
    } else {
      destMarker.setLngLat([lng, lat]);
    }
    checkCanCalculateRoute();
    showToast('Destination point set');
  }

  function checkCanCalculateRoute() {
    elBtnCalcRoute.disabled = !(originCoord && destCoord);
  }

  function clearRoute() {
    originCoord = null;
    destCoord = null;
    if (originMarker) {
      originMarker.remove();
      originMarker = null;
    }
    if (destMarker) {
      destMarker.remove();
      destMarker = null;
    }
    if (snapMarker) {
      snapMarker.remove();
      snapMarker = null;
    }
    elDispOrigin.textContent = "Click 'Set Origin' to place";
    elDispDest.textContent = "Click 'Set Destination' to place";
    elRouteResultsCard.style.display = 'none';
    elSnapResultCard.style.display = 'none';
    if (elAltRoutesSection) elAltRoutesSection.style.display = 'none';
    elBtnCalcRoute.disabled = true;
    calculatedRoutes = [];
    selectedRouteIdx = 0;

    if (map && map.getSource('route-line-source')) {
      map.getSource('route-line-source').setData({
        type: 'FeatureCollection',
        features: []
      });
    }
    if (map && map.getSource('alt-routes-source')) {
      map.getSource('alt-routes-source').setData({
        type: 'FeatureCollection',
        features: []
      });
    }
    setInteractionMode('view');
    showToast('Route & waypoints cleared');
  }

  // --- Route Calculation ---
  async function calculateRoute() {
    if (!originCoord || !destCoord) return;

    elBtnCalcRoute.disabled = true;
    elBtnCalcRoute.querySelector('span').textContent = 'Calculating...';

    const payload = {
      origin: { lng: originCoord.lng, lat: originCoord.lat },
      destination: { lng: destCoord.lng, lat: destCoord.lat },
      profile: selectedProfile,
      engine_override: elSelectEngine.value || undefined,
      alternatives: elToggleAlternatives ? elToggleAlternatives.checked : true,
      max_alternatives: 2
    };

    const startTime = performance.now();
    try {
      const res = await fetch('/v1/route/directions', {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload)
      });

      const elapsed = Math.round(performance.now() - startTime);
      elHudLatency.textContent = `${elapsed} ms`;
      elHudStatus.textContent = `${res.status} ${res.statusText || 'OK'}`;
      elHudStatus.className = res.ok ? 'hud-val mono status-ok' : 'hud-val mono';

      const json = await res.json();
      if (!res.ok) {
        throw new Error(json?.detail?.message || json?.detail || 'Route calculation failed');
      }

      const routeData = json.data || json;
      renderRoute(routeData);
      showToast('Route calculated successfully');
    } catch (err) {
      console.error('Route error:', err);
      showToast(err.message, true);
    } finally {
      elBtnCalcRoute.disabled = false;
      elBtnCalcRoute.querySelector('span').textContent = 'Calculate Route';
    }
  }

  function renderRoute(data) {
    if (!data) return;

    calculatedRoutes = [
      { ...data, isPrimary: true, routeLabel: 'Route 1 (Fastest)' }
    ];

    if (Array.isArray(data.alternatives)) {
      data.alternatives.forEach((alt, idx) => {
        calculatedRoutes.push({
          ...alt,
          isPrimary: false,
          routeLabel: `Route ${idx + 2} (Alternative)`
        });
      });
    }

    selectedRouteIdx = 0;
    renderRouteCards();
    displayActiveRoute(0, true);
  }

  function renderRouteCards() {
    if (!elAltRoutesContainer) return;
    elAltRoutesContainer.innerHTML = '';

    if (calculatedRoutes.length <= 1) {
      if (elAltRoutesSection) elAltRoutesSection.style.display = 'none';
      return;
    }

    if (elAltRoutesSection) elAltRoutesSection.style.display = 'flex';

    calculatedRoutes.forEach((r, idx) => {
      const card = document.createElement('div');
      card.className = `alt-route-card ${idx === selectedRouteIdx ? 'active' : ''}`;
      card.onclick = () => switchActiveRoute(idx);

      const distKm = (Number(r.total_distance_meters || 0) / 1000).toFixed(1);
      const durMin = Math.round(Number(r.total_duration_seconds || 0) / 60);

      let deltaText = '';
      if (!r.isPrimary && r.delta_duration_seconds !== undefined) {
        const deltaMin = Math.round(r.delta_duration_seconds / 60);
        const deltaKm = (r.delta_distance_meters / 1000).toFixed(1);
        const signMin = deltaMin >= 0 ? `+${deltaMin}` : `${deltaMin}`;
        const signKm = Number(deltaKm) >= 0 ? `+${deltaKm}` : `${deltaKm}`;
        deltaText = `${signMin} min, ${signKm} km`;
      } else {
        deltaText = 'Fastest route';
      }

      card.innerHTML = `
        <div class="alt-route-info">
          <div class="alt-route-title">
            <span>${r.routeLabel}</span>
            <span class="alt-route-badge ${r.isPrimary ? 'primary' : 'alt'}">${r.isPrimary ? 'Primary' : 'Alt'}</span>
          </div>
          <div class="alt-route-desc">${r.summary || 'Standard road network'}</div>
        </div>
        <div class="alt-route-metrics">
          <div class="alt-route-time mono">${durMin} min • ${distKm} km</div>
          <div class="alt-route-delta mono">${deltaText}</div>
        </div>
      `;
      elAltRoutesContainer.appendChild(card);
    });
  }

  function switchActiveRoute(index) {
    if (index < 0 || index >= calculatedRoutes.length) return;
    selectedRouteIdx = index;
    renderRouteCards();
    displayActiveRoute(index, false);
    showToast(`Switched to ${calculatedRoutes[index].routeLabel}`);
  }

  function displayActiveRoute(index, fitBounds = false) {
    const route = calculatedRoutes[index];
    if (!route) return;

    // 1. Update Metrics
    const totalDist = route.total_distance_meters ?? 0;
    const totalDur = route.total_duration_seconds ?? 0;
    const distKm = (Number(totalDist) / 1000).toFixed(1);
    const durMin = Math.round(Number(totalDur) / 60);
    const engineUsed = (route.engine_used || 'default').toUpperCase();

    elResDistance.textContent = `${distKm} km`;
    elResDuration.textContent = `${durMin} min`;
    elResEngine.textContent = engineUsed;

    if (route.cost_overlay) {
      const fuelInr = route.cost_overlay.fuel_cost_inr ? `₹${Math.round(route.cost_overlay.fuel_cost_inr)}` : '';
      const fuelL = route.cost_overlay.fuel_liters ? `${route.cost_overlay.fuel_liters.toFixed(1)}L` : '';
      elResCostLine.textContent = `Fuel Cost: ${fuelInr} (${fuelL}) • Profile: ${selectedProfile.toUpperCase()}`;
    } else {
      elResCostLine.textContent = `Profile: ${selectedProfile.toUpperCase()}`;
    }

    // 2. Turn-by-Turn Steps
    elStepsContainer.innerHTML = '';
    const steps = [];
    (route.legs || []).forEach((leg) => {
      (leg.steps || []).forEach((s) => steps.push(s));
    });

    if (steps.length === 0) {
      elStepsContainer.innerHTML = '<div class="step-item"><span class="step-instruction">Follow designated route.</span></div>';
    } else {
      steps.forEach((st, idx) => {
        const item = document.createElement('div');
        item.className = 'step-item';
        const distStr = st.distance_meters > 1000 ? `${(st.distance_meters / 1000).toFixed(1)} km` : `${Math.round(st.distance_meters)} m`;
        item.innerHTML = `
          <span style="font-size: 10px; color: var(--text-muted);">${idx + 1}.</span>
          <span class="step-instruction">${st.instruction || 'Continue'}</span>
          <span class="step-dist mono">${distStr}</span>
        `;
        elStepsContainer.appendChild(item);
      });
    }

    elRouteResultsCard.style.display = 'flex';

    // 3. Update Map Polylines
    // Primary / Active Route
    if (route.geojson && map.getSource('route-line-source')) {
      currentRouteGeoJson = route.geojson;
      map.getSource('route-line-source').setData({
        type: 'FeatureCollection',
        features: [
          {
            type: 'Feature',
            geometry: route.geojson,
            properties: { active: true }
          }
        ]
      });
    }

    // Inactive Alternative Routes
    if (map.getSource('alt-routes-source')) {
      const altFeatures = [];
      calculatedRoutes.forEach((r, idx) => {
        if (idx !== index && r.geojson) {
          altFeatures.push({
            type: 'Feature',
            geometry: r.geojson,
            properties: {
              routeIndex: idx,
              summary: r.summary || ''
            }
          });
        }
      });
      map.getSource('alt-routes-source').setData({
        type: 'FeatureCollection',
        features: altFeatures
      });
    }

    // 4. Fit Bounds if requested
    if (fitBounds && route.geojson && route.geojson.coordinates && route.geojson.coordinates.length > 0) {
      const bounds = new maplibregl.LngLatBounds();
      calculatedRoutes.forEach((r) => {
        if (r.geojson && r.geojson.coordinates) {
          r.geojson.coordinates.forEach((c) => bounds.extend(c));
        }
      });
      map.fitBounds(bounds, { padding: 80, duration: 600 });
    }
  }

  // --- Road Snapping ---
  async function inspectNearestRoad(lng, lat) {
    if (!snapMarker) {
      const el = document.createElement('div');
      el.className = 'snap-marker-pin';
      snapMarker = new maplibregl.Marker({ element: el }).setLngLat([lng, lat]).addTo(map);
    } else {
      snapMarker.setLngLat([lng, lat]);
    }

    const startTime = performance.now();
    try {
      const res = await fetch(`/v1/roads/nearest?lat=${lat}&lng=${lng}&radius=200`, {
        headers: getAuthHeaders()
      });

      const elapsed = Math.round(performance.now() - startTime);
      elHudLatency.textContent = `${elapsed} ms`;
      elHudStatus.textContent = `${res.status} ${res.statusText || 'OK'}`;

      const json = await res.json();
      if (!res.ok) throw new Error(json?.detail?.message || json?.error?.message || 'Nearest road query failed');

      const data = json.data || json;
      elSnapName.textContent = data.road_name || data.name || 'Unnamed Road';
      elSnapClass.textContent = data.road_class || data.highway || 'local';
      elSnapSpeed.textContent = data.speed_limit_kmh ? `${data.speed_limit_kmh} km/h` : 'Default';
      elSnapDist.textContent = data.distance_meters !== undefined ? `${Number(data.distance_meters).toFixed(1)} m` : '--';
      const snCoord = data.snapped_coordinate || { lat, lng };
      elSnapCoords.textContent = `${Number(snCoord.lng).toFixed(5)}, ${Number(snCoord.lat).toFixed(5)}`;

      elSnapResultCard.style.display = 'flex';
      showToast('Snapped to nearest road segment');
    } catch (err) {
      console.warn('Snap error:', err);
      showToast(err.message, true);
    }
  }

  // --- Event Listeners Wiring ---
  function setupEventListeners() {
    // Theme toggle
    elBtnTheme.addEventListener('click', toggleTheme);

    // Sidebar collapse toggle
    elBtnToggleSidebar.addEventListener('click', () => {
      elStudioIsland.classList.toggle('collapsed');
    });

    // Tab buttons
    document.querySelectorAll('.tab-button').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.tab-button').forEach((b) => b.classList.remove('active'));
        document.querySelectorAll('.tab-panel').forEach((p) => p.classList.remove('active'));

        btn.classList.add('active');
        const targetId = btn.getAttribute('data-tab');
        const panel = document.getElementById(targetId);
        if (panel) panel.classList.add('active');
      });
    });

    // Basemap style switcher
    elSelectStyleUrl.addEventListener('change', () => {
      if (map) {
        map.setStyle(getMapStyleDefinition(elSelectStyleUrl.value));
        map.once('style.load', () => {
          initRouteLayers();
          if (currentRouteGeoJson && map.getSource('route-line-source')) {
            map.getSource('route-line-source').setData({
              type: 'FeatureCollection',
              features: [{ type: 'Feature', geometry: currentRouteGeoJson, properties: {} }]
            });
          }
        });
      }
    });

    // Reload map button
    elBtnRefreshMap.addEventListener('click', () => {
      refreshMapSource();
      showToast('Map source refreshed');
    });

    // Layer toggles
    const layerMapping = {
      'layer-roads': (id) => ['road', 'highway', 'transportation', 'railway'].some((p) => id.includes(p)),
      'layer-buildings': (id) => id.includes('building') && !id.includes('3d') && !id.includes('extrusion'),
      'layer-buildings-3d': (id) => id.includes('building-footprints-3d') || id.includes('3d') || id.includes('extrusion'),
      'layer-water': (id) => ['water', 'waterway'].some((p) => id.includes(p)),
      'layer-landuse': (id) => ['landuse', 'landcover', 'park', 'lulc'].some((p) => id.includes(p)),
      'layer-labels': (id) => ['label', 'place', 'poi'].some((p) => id.includes(p))
    };

    function syncLayerVisibility() {
      if (!map) return;
      const layers = map.getStyle()?.layers || [];
      Object.entries(layerMapping).forEach(([elemId, matcher]) => {
        const toggle = document.getElementById(elemId);
        if (!toggle) return;
        const visibility = toggle.checked ? 'visible' : 'none';
        layers.forEach((ly) => {
          if (matcher(ly.id.toLowerCase())) {
            map.setLayoutProperty(ly.id, 'visibility', visibility);
          }
        });
      });
    }

    Object.entries(layerMapping).forEach(([elemId, matcher]) => {
      const toggle = document.getElementById(elemId);
      if (!toggle) return;
      toggle.addEventListener('change', (e) => {
        if (!map) return;
        const visible = e.target.checked;
        const visibility = visible ? 'visible' : 'none';
        const layers = map.getStyle()?.layers || [];
        layers.forEach((ly) => {
          if (matcher(ly.id.toLowerCase())) {
            map.setLayoutProperty(ly.id, 'visibility', visibility);
          }
        });
        if (elemId === 'layer-buildings-3d' && visible && map.getPitch() < 25) {
          map.easeTo({ pitch: 50, duration: 800 });
        }
      });
    });

    // Bookmarks fly-to
    document.querySelectorAll('.chip-item[data-flyto]').forEach((chip) => {
      chip.addEventListener('click', () => {
        const [lng, lat, zoom] = chip.getAttribute('data-flyto').split(',').map(Number);
        if (map) {
          map.flyTo({ center: [lng, lat], zoom: zoom || 12, duration: 1200 });
        }
      });
    });

    // Placement buttons
    elBtnSetOrigin.addEventListener('click', () => {
      setInteractionMode(interactionMode === 'origin' ? 'view' : 'origin');
    });

    elBtnSetDest.addEventListener('click', () => {
      setInteractionMode(interactionMode === 'dest' ? 'view' : 'dest');
    });

    elBtnClearRoute.addEventListener('click', clearRoute);

    // Profile buttons
    document.querySelectorAll('.profile-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.profile-btn').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        selectedProfile = btn.getAttribute('data-profile');
      });
    });

    // Calculate route
    elBtnCalcRoute.addEventListener('click', calculateRoute);

    // Road snapping toggle
    elBtnToggleInspectRoad.addEventListener('click', () => {
      isInspectRoadActive = !isInspectRoadActive;
      elBtnToggleInspectRoad.classList.toggle('active', isInspectRoadActive);
      setInteractionMode(isInspectRoadActive ? 'snap' : 'view');
    });

    // Auth toggles & inputs
    elAuthEnabledToggle.addEventListener('change', () => {
      updateAuthStatusBadge();
      refreshMapSource();
      showToast(elAuthEnabledToggle.checked ? 'Auth active (Watermark removed)' : 'Auth disabled (Watermark active)');
    });
    elInputApiKey.addEventListener('change', () => {
      updateAuthStatusBadge();
      refreshMapSource();
    });
    elInputJwtToken.addEventListener('change', () => {
      updateAuthStatusBadge();
      refreshMapSource();
    });
    elInputApiKey.addEventListener('input', updateAuthStatusBadge);
    elInputJwtToken.addEventListener('input', updateAuthStatusBadge);

    // Test auth button
    elBtnTestAuth.addEventListener('click', async () => {
      const startTime = performance.now();
      try {
        const res = await fetch('/v1/tiles/tilejson.json', {
          headers: getAuthHeaders()
        });
        const elapsed = Math.round(performance.now() - startTime);
        elHudLatency.textContent = `${elapsed} ms`;
        elHudStatus.textContent = `${res.status} ${res.statusText || 'OK'}`;
        elHudStatus.className = res.ok ? 'hud-val mono status-ok' : 'hud-val mono';

        if (res.ok) {
          showToast(`Auth verification: ${res.status} OK`);
        } else {
          showToast(`Auth check returned HTTP ${res.status}`, true);
        }
      } catch (err) {
        showToast(`Auth test error: ${err.message}`, true);
      }
    });
  }

  // --- Initialization ---
  document.addEventListener('DOMContentLoaded', () => {
    initTheme();
    // Pre-populate built-in dev key so verification tools work on 1st click
    elAuthEnabledToggle.checked = true;
    elInputApiKey.value = 'jod_test_key_1';
    setupEventListeners();
    initMap();
    updateAuthStatusBadge();
  });
})();
