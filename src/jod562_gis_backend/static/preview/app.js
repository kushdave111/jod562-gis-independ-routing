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

  // --- Turn-by-Turn Live Navigation Preview State ---
  let isNavActive = false;
  let currentNavStepIdx = 0;
  let navSteps = [];
  let isSimulating = false;
  let simulationTimer = null;
  let navVehicleMarker = null;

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
  const elBtnStartNav = document.getElementById('btn-start-nav');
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

  // --- Navigation Preview DOM Elements ---
  const elNavOverlay = document.getElementById('nav-overlay');
  const elNavIconBox = document.getElementById('nav-icon-box');
  const elNavStepDist = document.getElementById('nav-step-dist');
  const elNavStepInstruction = document.getElementById('nav-step-instruction');
  const elNavSubBanner = document.getElementById('nav-sub-banner');
  const elNavThenIcon = document.getElementById('nav-then-icon');
  const elNavThenText = document.getElementById('nav-then-text');
  const elNavThenDist = document.getElementById('nav-then-dist');
  const elNavSummaryTime = document.getElementById('nav-summary-time');
  const elNavSummaryDist = document.getElementById('nav-summary-dist');
  const elNavSummaryEta = document.getElementById('nav-summary-eta');
  const elNavStepCounter = document.getElementById('nav-step-counter');
  const elNavBtnPrev = document.getElementById('nav-btn-prev');
  const elNavBtnPlay = document.getElementById('nav-btn-play');
  const elNavIconPlay = document.getElementById('nav-icon-play');
  const elNavIconPause = document.getElementById('nav-icon-pause');
  const elNavBtnNext = document.getElementById('nav-btn-next');
  const elNavBtnSpeak = document.getElementById('nav-btn-speak');
  const elNavBtnExit = document.getElementById('nav-btn-exit');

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
          ? `<span class="poi-popup-badge">${group}</span>`
          : '';

        const safeName = name.replace(/'/g, "\\'").replace(/"/g, '&quot;');
        const popupHtml = `
          <div class="poi-popup-card">
            <div class="poi-popup-header">
              <span class="poi-popup-type">${type}</span>
              ${badgeHtml}
            </div>
            <div class="poi-popup-title">
              ${name}
            </div>
            <div class="poi-popup-actions">
              <button class="poi-popup-btn btn-start" onclick="window.jodSetOriginFromPoi(${e.lngLat.lng}, ${e.lngLat.lat}, '${safeName}')">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polygon points="10 8 16 12 10 16 10 8" fill="currentColor"/></svg>
                Start Here
              </button>
              <button class="poi-popup-btn btn-end" onclick="window.jodSetDestFromPoi(${e.lngLat.lng}, ${e.lngLat.lat}, '${safeName}')">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/></svg>
                End Here
              </button>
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
    exitNavigationPreview();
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
    navSteps = steps;

    if (steps.length === 0) {
      elStepsContainer.innerHTML = '<div class="step-item"><span class="step-instruction">Follow designated route.</span></div>';
    } else {
      steps.forEach((st, idx) => {
        const item = document.createElement('div');
        item.className = 'step-item clickable';
        item.title = 'Click to preview this maneuver';
        item.onclick = () => {
          if (!isNavActive) startNavigationPreview();
          updateNavDisplay(idx, true);
        };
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

  // --- Turn-by-Turn Navigation Preview ---

  function getManeuverIconSvg(maneuver, size = 32) {
    const type = (maneuver?.type || 'turn').toLowerCase();
    const mod = (maneuver?.modifier || '').toLowerCase().replace('-', '_');

    // U-turn
    if (mod === 'uturn' || type === 'uturn') {
      return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <polyline points="9 10 4 15 9 20"></polyline>
        <path d="M20 4v7a4 4 0 0 1-4 4H4"></path>
      </svg>`;
    }
    // Slight Right / Bear Right
    if (mod.includes('slight_right') || mod.includes('slight right')) {
      return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <line x1="7" y1="17" x2="17" y2="7"></line>
        <polyline points="7 7 17 7 17 17"></polyline>
      </svg>`;
    }
    // Sharp Right
    if (mod.includes('sharp_right') || mod.includes('sharp right')) {
      return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <polyline points="16 16 20 12 16 8"></polyline>
        <path d="M4 20v-5a3 3 0 0 1 3-3h13"></path>
      </svg>`;
    }
    // Turn Right
    if (mod === 'right') {
      return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <polyline points="14 7 19 12 14 17"></polyline>
        <path d="M5 20v-5a3 3 0 0 1 3-3h11"></path>
      </svg>`;
    }
    // Slight Left / Bear Left
    if (mod.includes('slight_left') || mod.includes('slight left')) {
      return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <line x1="17" y1="17" x2="7" y2="7"></line>
        <polyline points="17 7 7 7 7 17"></polyline>
      </svg>`;
    }
    // Sharp Left
    if (mod.includes('sharp_left') || mod.includes('sharp left')) {
      return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <polyline points="8 16 4 12 8 8"></polyline>
        <path d="M20 20v-5a3 3 0 0 0-3-3H4"></path>
      </svg>`;
    }
    // Turn Left
    if (mod === 'left') {
      return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <polyline points="10 7 5 12 10 17"></polyline>
        <path d="M19 20v-5a3 3 0 0 0-3-3H5"></path>
      </svg>`;
    }
    // Arrive
    if (type === 'arrive') {
      return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 22s-8-4.5-8-11.8A8 8 0 0 1 12 2a8 8 0 0 1 8 8.2c0 7.3-8 11.8-8 11.8z"></path>
        <circle cx="12" cy="10" r="3"></circle>
      </svg>`;
    }
    // Roundabout
    if (type.includes('roundabout')) {
      return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <circle cx="12" cy="12" r="7"></circle>
        <polyline points="12 5 12 2 15 2"></polyline>
      </svg>`;
    }
    // Straight / Continue / Depart
    return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
      <line x1="12" y1="19" x2="12" y2="5"></line>
      <polyline points="5 12 12 5 19 12"></polyline>
    </svg>`;
  }

  function startNavigationPreview() {
    if (!navSteps || navSteps.length === 0) {
      showToast('No turn-by-turn route available', true);
      return;
    }

    isNavActive = true;
    document.body.classList.add('nav-mode-active');
    if (elNavOverlay) elNavOverlay.style.display = 'flex';
    currentNavStepIdx = 0;
    updateNavDisplay(0, true);
    showToast('Navigation Preview active');
  }

  function updateNavDisplay(stepIdx, speak = false) {
    if (!navSteps || navSteps.length === 0) return;
    currentNavStepIdx = Math.max(0, Math.min(stepIdx, navSteps.length - 1));
    const curStep = navSteps[currentNavStepIdx];
    if (!curStep) return;

    // 1. Top Maneuver Banner
    if (elNavIconBox) elNavIconBox.innerHTML = getManeuverIconSvg(curStep.maneuver, 32);
    const distM = curStep.distance_meters || 0;
    if (elNavStepDist) elNavStepDist.textContent = distM > 1000 ? `${(distM / 1000).toFixed(1)} km` : `${Math.round(distM)} m`;
    if (elNavStepInstruction) elNavStepInstruction.textContent = curStep.instruction || 'Continue on route';

    // 2. Secondary 'THEN' Sub-Banner
    if (currentNavStepIdx + 1 < navSteps.length) {
      const nextStep = navSteps[currentNavStepIdx + 1];
      if (elNavSubBanner) elNavSubBanner.style.display = 'flex';
      if (elNavThenIcon) elNavThenIcon.innerHTML = getManeuverIconSvg(nextStep.maneuver, 14);
      if (elNavThenText) elNavThenText.textContent = nextStep.instruction || 'Follow route';
      const nextDistM = nextStep.distance_meters || 0;
      if (elNavThenDist) elNavThenDist.textContent = nextDistM > 1000 ? `${(nextDistM / 1000).toFixed(1)} km` : `${Math.round(nextDistM)} m`;
    } else {
      if (elNavSubBanner) elNavSubBanner.style.display = 'none';
    }

    // 3. Bottom Summary Bar
    let remDist = 0;
    let remDur = 0;
    for (let i = currentNavStepIdx; i < navSteps.length; i++) {
      remDist += navSteps[i].distance_meters || 0;
      remDur += navSteps[i].duration_seconds || 0;
    }
    const remKm = (remDist / 1000).toFixed(1);
    const remMin = Math.max(1, Math.round(remDur / 60));
    const now = new Date();
    now.setSeconds(now.getSeconds() + remDur);
    const etaStr = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

    if (elNavSummaryTime) elNavSummaryTime.textContent = `${remMin} min`;
    if (elNavSummaryDist) elNavSummaryDist.textContent = `${remKm} km`;
    if (elNavSummaryEta) elNavSummaryEta.textContent = `ETA ${etaStr}`;
    if (elNavStepCounter) elNavStepCounter.textContent = `Step ${currentNavStepIdx + 1}/${navSteps.length}`;

    // Update Route Progress Fill Bar
    const elNavProgressFill = document.getElementById('nav-progress-fill');
    if (elNavProgressFill) {
      const progressPct = navSteps.length > 1 ? Math.round((currentNavStepIdx / (navSteps.length - 1)) * 100) : 100;
      elNavProgressFill.style.width = `${progressPct}%`;
    }

    // 4. Highlight active step in sidebar list
    if (elStepsContainer) {
      const stepItems = elStepsContainer.querySelectorAll('.step-item');
      stepItems.forEach((el, i) => {
        el.classList.toggle('active-nav-step', i === currentNavStepIdx);
        if (i === currentNavStepIdx) {
          el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      });
    }

    // 5. Vehicle Map Marker & Dynamic Camera Follow
    const loc = curStep.maneuver?.location;
    if (loc && map) {
      const lngLat = [loc.lng, loc.lat];
      const bearing = curStep.maneuver?.bearing_after ?? 0;

      if (!navVehicleMarker) {
        const el = document.createElement('div');
        el.className = 'vehicle-nav-marker';
        el.innerHTML = `<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 2L4.5 20.29l.71.71L12 18l6.79 3 .71-.71z"/></svg>`;
        navVehicleMarker = new maplibregl.Marker({ element: el }).setLngLat(lngLat).addTo(map);
      } else {
        navVehicleMarker.setLngLat(lngLat);
      }

      const markerEl = navVehicleMarker.getElement();
      if (markerEl) {
        markerEl.style.transform = `${markerEl.style.transform.replace(/rotate\([^)]*\)/, '')} rotate(${bearing}deg)`;
      }

      map.easeTo({
        center: lngLat,
        zoom: 17,
        bearing: bearing,
        pitch: 45,
        duration: 900
      });
    }

    // 6. Audio Guidance (Speech Synthesis)
    if (speak && 'speechSynthesis' in window) {
      try {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(curStep.instruction);
        utterance.rate = 1.0;
        window.speechSynthesis.speak(utterance);
      } catch (e) {
        console.warn('Speech synthesis error:', e);
      }
    }
  }

  function nextNavStep(speak = false) {
    if (currentNavStepIdx < navSteps.length - 1) {
      updateNavDisplay(currentNavStepIdx + 1, speak);
    } else {
      showToast('Final step: Destination reached');
    }
  }

  function prevNavStep(speak = false) {
    if (currentNavStepIdx > 0) {
      updateNavDisplay(currentNavStepIdx - 1, speak);
    }
  }

  function toggleNavSimulation() {
    isSimulating = !isSimulating;
    if (elNavIconPlay) elNavIconPlay.style.display = isSimulating ? 'none' : 'block';
    if (elNavIconPause) elNavIconPause.style.display = isSimulating ? 'block' : 'none';

    if (isSimulating) {
      showToast('Drive simulation started');
      if (currentNavStepIdx >= navSteps.length - 1) {
        currentNavStepIdx = 0;
        updateNavDisplay(0, true);
      } else {
        updateNavDisplay(currentNavStepIdx, true);
      }

      simulationTimer = setInterval(() => {
        if (currentNavStepIdx < navSteps.length - 1) {
          nextNavStep(true);
        } else {
          toggleNavSimulation();
          showToast('You have reached your destination!');
        }
      }, 3600);
    } else {
      if (simulationTimer) {
        clearInterval(simulationTimer);
        simulationTimer = null;
      }
      showToast('Drive simulation paused');
    }
  }

  function exitNavigationPreview() {
    isNavActive = false;
    document.body.classList.remove('nav-mode-active');
    if (isSimulating) {
      toggleNavSimulation();
    }
    if ('speechSynthesis' in window) {
      try {
        window.speechSynthesis.cancel();
      } catch (e) {}
    }
    if (elNavOverlay) {
      elNavOverlay.style.display = 'none';
    }
    if (navVehicleMarker) {
      navVehicleMarker.remove();
      navVehicleMarker = null;
    }
    if (map) {
      map.easeTo({ pitch: 0, bearing: 0, duration: 600 });
    }
    if (elStepsContainer) {
      const stepItems = elStepsContainer.querySelectorAll('.step-item');
      stepItems.forEach((el) => el.classList.remove('active-nav-step'));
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

    // Turn-by-turn navigation preview
    if (elBtnStartNav) elBtnStartNav.addEventListener('click', startNavigationPreview);
    if (elNavBtnNext) elNavBtnNext.addEventListener('click', () => nextNavStep(true));
    if (elNavBtnPrev) elNavBtnPrev.addEventListener('click', () => prevNavStep(true));
    if (elNavBtnPlay) elNavBtnPlay.addEventListener('click', toggleNavSimulation);
    if (elNavBtnSpeak) elNavBtnSpeak.addEventListener('click', () => {
      if (navSteps[currentNavStepIdx]) updateNavDisplay(currentNavStepIdx, true);
    });
    if (elNavBtnExit) elNavBtnExit.addEventListener('click', exitNavigationPreview);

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
