/**
 * JOD562 GIS Studio - Minimalist Enterprise Map API Inspector & Routing Client
 */

(function () {
  'use strict';

  // --- State ---
  let map = null;
  let interactionMode = 'view'; // 'view' | 'origin' | 'dest' | 'snap'
  let originCoord = null;
  let originName = '';
  let destCoord = null;
  let destName = '';
  let intermediateStops = [];
  let stopIdSeq = 0;
  let activeInputTarget = 'origin'; // 'origin' | 'dest' | 'stop_N'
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

  // Connected Route Card DOM Elements
  const elRouteTrackCol = document.getElementById('route-track-col');
  const elStopsTrackNodes = document.getElementById('stops-track-nodes');
  const elInputOrigin = document.getElementById('input-origin');
  const elBtnGpsOrigin = document.getElementById('btn-gps-origin');
  const elBtnClearOrigin = document.getElementById('btn-clear-origin');
  const elDropdownOrigin = document.getElementById('dropdown-origin');
  const elStopsContainerFields = document.getElementById('stops-container-fields');
  const elInputDest = document.getElementById('input-dest');
  const elBtnClearDest = document.getElementById('btn-clear-dest');
  const elDropdownDest = document.getElementById('dropdown-dest');
  const elBtnSwapLocations = document.getElementById('btn-swap-locations');
  const elBtnAddStop = document.getElementById('btn-add-stop');
  const elActivePickIndicator = document.getElementById('active-pick-indicator');
  const elPickTargetName = document.getElementById('pick-target-name');
  const elBtnClearRoute = document.getElementById('btn-clear-route');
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
  const elHudElev = document.getElementById('hud-elev');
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
    if (val === 'sentinel2-pure') {
      return {
        version: 8,
        sources: {
          's2cloudless': {
            type: 'raster',
            tiles: [
              '/v1/tiles/satellite/{z}/{x}/{y}.jpg'
            ],
            tileSize: 256,
            maxzoom: 14,
            attribution: '&copy; JOD562 Self-Hosted Copernicus Sentinel-2 (CC BY 4.0)'
          }
        },
        layers: [
          {
            id: 's2cloudless-layer',
            type: 'raster',
            source: 's2cloudless',
            minzoom: 0,
            maxzoom: 24
          }
        ]
      };
    }
    return val;
  }

  function getVectorStyleUrl() {
    const val = elSelectStyleUrl.value;
    if (val === 'osm-raster' || val === 'sentinel2-pure') {
      return getMapStyleDefinition(val);
    }
    if (!val.startsWith('/v1/tiles')) {
      return val;
    }

    const params = [];
    const isAuth = elAuthEnabledToggle.checked;
    const apiKey = (elInputApiKey.value || '').trim();
    const el3dToggle = document.getElementById('layer-buildings-3d');
    const elTerrainToggle = document.getElementById('layer-terrain-3d');

    if (el3dToggle && el3dToggle.checked) {
      params.push('buildings_3d=true');
    }
    if (elTerrainToggle && elTerrainToggle.checked) {
      params.push('terrain_3d=true');
    }
    if (isAuth && apiKey) {
      params.push('api_key=' + encodeURIComponent(apiKey));
    }
    if (sessionNonce) {
      params.push('_t=' + sessionNonce);
    }

    const [basePath, existingQs] = val.split('?');
    if (existingQs) {
      params.unshift(existingQs);
    }

    const qs = params.length > 0 ? '?' + params.join('&') : '';
    return `${basePath}${qs}`;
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
      syncTerrainState();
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
      maxZoom: 22,
      pitch: 0,
      bearing: 0,
      attributionControl: true,
      localIdeographFontFamily: 'sans-serif',
      transformRequest: (url) => {
        const headers = {};
        const isAuth = elAuthEnabledToggle.checked;
        const apiKey = (elInputApiKey.value || '').trim();
        const jwt = (elInputJwtToken.value || '').trim();

        // Only attach internal auth credentials to our own API origin / relative endpoints
        let isInternal = false;
        try {
          if (url.startsWith('/')) {
            isInternal = true;
          } else {
            const parsedUrl = new URL(url);
            isInternal = parsedUrl.origin === window.location.origin;
          }
        } catch {
          isInternal = false;
        }

        if (isAuth && isInternal) {
          if (apiKey) headers['X-API-Key'] = apiKey;
          if (jwt) headers['Authorization'] = `Bearer ${jwt.replace(/^Bearer\s+/i, '')}`;
        }
        return { url, headers };
      }
    });

    map.addControl(new maplibregl.NavigationControl({ showCompass: true, visualizePitch: true }), 'top-right');

    map.on('mousemove', (e) => {
      elHudCoords.textContent = `${e.lngLat.lng.toFixed(5)}, ${e.lngLat.lat.toFixed(5)}`;
      if (elHudElev) {
        if (map.getTerrain && map.getTerrain()) {
          const elev = map.queryTerrainElevation([e.lngLat.lng, e.lngLat.lat]);
          elHudElev.textContent = (elev != null && !isNaN(elev)) ? `${Math.round(elev).toLocaleString()} m` : '-- m';
        } else {
          elHudElev.textContent = '-- m';
        }
      }
    });

    map.on('moveend', () => {
      elHudZoom.textContent = map.getZoom().toFixed(1);
    });

    map.on('load', () => {
      initRouteLayers();
      initPoiInteractivity();
      syncLayerVisibility();
      syncTerrainState();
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
          'line-color': '#5B21B6',
          'line-width': 8,
          'line-opacity': 0.4
        }
      });

      // Route main polyline (Brand Route Violet #7C3AED)
      map.addLayer({
        id: 'route-line-core',
        type: 'line',
        source: 'route-line-source',
        layout: {
          'line-join': 'round',
          'line-cap': 'round'
        },
        paint: {
          'line-color': '#7C3AED',
          'line-width': 5,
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
    placeOrigin(lng, lat, name);
  };

  window.jodSetDestFromPoi = function (lng, lat, name) {
    placeDestination(lng, lat, name);
  };

  function escapeHtml(str) {
    if (!str) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  // --- Focus & Target Management ---
  function setActiveTarget(target) {
    activeInputTarget = target;

    if (elInputOrigin) elInputOrigin.classList.remove('is-active');
    if (elInputDest) elInputDest.classList.remove('is-active');
    intermediateStops.forEach((s) => {
      if (s.inputEl) s.inputEl.classList.remove('is-active');
    });

    if (target === 'origin') {
      if (elInputOrigin) elInputOrigin.classList.add('is-active');
      if (elPickTargetName) elPickTargetName.textContent = 'Origin';
      setInteractionMode('origin');
    } else if (target === 'dest') {
      if (elInputDest) elInputDest.classList.add('is-active');
      if (elPickTargetName) elPickTargetName.textContent = 'Destination';
      setInteractionMode('dest');
    } else {
      const stop = intermediateStops.find((s) => s.id === target);
      if (stop && stop.inputEl) stop.inputEl.classList.add('is-active');
      const idx = intermediateStops.findIndex((s) => s.id === target);
      if (elPickTargetName) elPickTargetName.textContent = `Stop ${idx + 1}`;
      setInteractionMode('origin');
    }
  }

  // --- Mode Handling & Map Clicks ---
  function setInteractionMode(mode) {
    interactionMode = mode;

    if (mode === 'origin') {
      if (elModeBadge) elModeBadge.classList.add('mode-active');
      if (elModeText) elModeText.textContent = 'Click map for Origin';
      if (map) map.getCanvas().style.cursor = 'crosshair';
    } else if (mode === 'dest') {
      if (elModeBadge) elModeBadge.classList.add('mode-active');
      if (elModeText) elModeText.textContent = 'Click map for Destination';
      if (map) map.getCanvas().style.cursor = 'crosshair';
    } else if (mode === 'snap') {
      if (elModeBadge) elModeBadge.classList.add('mode-active');
      if (elModeText) elModeText.textContent = 'Click to Snap Road';
      if (map) map.getCanvas().style.cursor = 'crosshair';
    } else {
      if (elModeBadge) elModeBadge.classList.remove('mode-active');
      if (elModeText) elModeText.textContent = 'Map View';
      if (map) map.getCanvas().style.cursor = '';
    }
  }

  function handleMapClick(e) {
    const { lng, lat } = e.lngLat;

    if (interactionMode === 'snap' || isInspectRoadActive) {
      inspectNearestRoad(lng, lat);
      return;
    }

    // Attempt to extract place name from rendered vector tile features under cursor
    let placeName = null;
    try {
      const features = map.queryRenderedFeatures(e.point);
      for (const f of features) {
        const p = f.properties;
        if (p) {
          const candidate = p.place_name || p.name || p.name_en;
          if (candidate && typeof candidate === 'string' && candidate.trim()) {
            placeName = candidate.trim();
            break;
          }
        }
      }
    } catch (err) {
      // non-critical fallback
    }

    if (activeInputTarget === 'origin') {
      placeOrigin(lng, lat, placeName);
    } else if (activeInputTarget === 'dest') {
      placeDestination(lng, lat, placeName);
    } else if (activeInputTarget && activeInputTarget.startsWith('stop_')) {
      placeStop(activeInputTarget, lng, lat, placeName);
    } else {
      if (!originCoord) {
        placeOrigin(lng, lat, placeName);
      } else if (!destCoord) {
        placeDestination(lng, lat, placeName);
      } else {
        placeDestination(lng, lat, placeName);
      }
    }
  }

  function placeOrigin(lng, lat, name = null) {
    originCoord = { lng, lat };
    originName = name || `${lng.toFixed(5)}, ${lat.toFixed(5)}`;

    if (elInputOrigin) {
      elInputOrigin.value = originName;
    }
    if (elBtnClearOrigin) elBtnClearOrigin.style.display = 'flex';
    if (elBtnGpsOrigin) elBtnGpsOrigin.style.display = 'none';

    if (!originMarker) {
      const el = document.createElement('div');
      el.className = 'origin-marker-pin';
      originMarker = new maplibregl.Marker({ element: el }).setLngLat([lng, lat]).addTo(map);
    } else {
      originMarker.setLngLat([lng, lat]);
    }

    checkCanCalculateRoute();
    showToast(`Origin: ${originName}`);

    if (!destCoord) {
      setActiveTarget('dest');
      if (elInputDest) elInputDest.focus();
    } else {
      calculateRoute();
    }
  }

  function placeDestination(lng, lat, name = null) {
    destCoord = { lng, lat };
    destName = name || `${lng.toFixed(5)}, ${lat.toFixed(5)}`;

    if (elInputDest) {
      elInputDest.value = destName;
    }
    if (elBtnClearDest) elBtnClearDest.style.display = 'flex';

    if (!destMarker) {
      const el = document.createElement('div');
      el.className = 'dest-marker-pin';
      destMarker = new maplibregl.Marker({ element: el }).setLngLat([lng, lat]).addTo(map);
    } else {
      destMarker.setLngLat([lng, lat]);
    }

    checkCanCalculateRoute();
    showToast(`Destination: ${destName}`);

    if (originCoord) {
      calculateRoute();
    }
  }

  function placeStop(stopId, lng, lat, name = null) {
    const stop = intermediateStops.find((s) => s.id === stopId);
    if (!stop) return;

    stop.coord = { lng, lat };
    stop.name = name || `${lng.toFixed(5)}, ${lat.toFixed(5)}`;
    if (stop.inputEl) {
      stop.inputEl.value = stop.name;
    }

    if (!stop.marker) {
      const el = document.createElement('div');
      el.className = 'stop-marker-pin';
      stop.marker = new maplibregl.Marker({ element: el }).setLngLat([lng, lat]).addTo(map);
    } else {
      stop.marker.setLngLat([lng, lat]);
    }

    checkCanCalculateRoute();
    showToast(`Stop: ${stop.name}`);

    if (originCoord && destCoord) {
      calculateRoute();
    }
  }

  function addIntermediateStop() {
    stopIdSeq++;
    const stopId = `stop_${stopIdSeq}`;
    const stopIndex = intermediateStops.length + 1;

    // 1. Left track node & connector line
    const trackNode = document.createElement('div');
    trackNode.className = 'track-node stop-node';
    trackNode.id = `track-node-${stopId}`;
    trackNode.title = `Stop ${stopIndex}`;

    const trackLine = document.createElement('div');
    trackLine.className = 'track-line';
    trackLine.id = `track-line-${stopId}`;

    if (elStopsTrackNodes) {
      elStopsTrackNodes.appendChild(trackNode);
      elStopsTrackNodes.appendChild(trackLine);
    }

    // 2. Middle input wrapper
    const wrapEl = document.createElement('div');
    wrapEl.className = 'stop-field-wrapper';
    wrapEl.id = `wrap-${stopId}`;

    const inputEl = document.createElement('input');
    inputEl.type = 'text';
    inputEl.className = 'route-search-input';
    inputEl.id = `input-${stopId}`;
    inputEl.placeholder = `Choose stop ${stopIndex}`;
    inputEl.autocomplete = 'off';
    inputEl.spellcheck = false;

    const btnRemove = document.createElement('button');
    btnRemove.type = 'button';
    btnRemove.className = 'btn-remove-stop';
    btnRemove.title = 'Remove stop';
    btnRemove.innerHTML = '&times;';

    const dropdownEl = document.createElement('div');
    dropdownEl.className = 'search-autocomplete-dropdown';
    dropdownEl.id = `dropdown-${stopId}`;
    dropdownEl.style.display = 'none';

    wrapEl.appendChild(inputEl);
    wrapEl.appendChild(btnRemove);
    wrapEl.appendChild(dropdownEl);

    if (elStopsContainerFields) {
      elStopsContainerFields.appendChild(wrapEl);
    }

    const stopObj = {
      id: stopId,
      coord: null,
      name: '',
      marker: null,
      wrapEl,
      inputEl,
      dropdownEl,
      trackNodeEl: trackNode,
      trackLineEl: trackLine
    };
    intermediateStops.push(stopObj);

    inputEl.addEventListener('focus', () => {
      setActiveTarget(stopId);
    });

    btnRemove.addEventListener('click', (ev) => {
      ev.stopPropagation();
      removeIntermediateStop(stopId);
    });

    attachAutocomplete(inputEl, dropdownEl, (lng, lat, name) => {
      placeStop(stopId, lng, lat, name);
    });

    setActiveTarget(stopId);
    inputEl.focus();
  }

  function removeIntermediateStop(stopId) {
    const idx = intermediateStops.findIndex((s) => s.id === stopId);
    if (idx === -1) return;
    const [stop] = intermediateStops.splice(idx, 1);

    if (stop.marker) {
      stop.marker.remove();
    }
    if (stop.wrapEl && stop.wrapEl.parentNode) {
      stop.wrapEl.parentNode.removeChild(stop.wrapEl);
    }
    if (stop.trackNodeEl && stop.trackNodeEl.parentNode) {
      stop.trackNodeEl.parentNode.removeChild(stop.trackNodeEl);
    }
    if (stop.trackLineEl && stop.trackLineEl.parentNode) {
      stop.trackLineEl.parentNode.removeChild(stop.trackLineEl);
    }

    // Refresh remaining stop numbers
    intermediateStops.forEach((s, i) => {
      if (s.inputEl && !s.inputEl.value) {
        s.inputEl.placeholder = `Choose stop ${i + 1}`;
      }
      if (s.trackNodeEl) {
        s.trackNodeEl.title = `Stop ${i + 1}`;
      }
    });

    if (activeInputTarget === stopId) {
      setActiveTarget('dest');
    }

    checkCanCalculateRoute();
    if (originCoord && destCoord) {
      calculateRoute();
    }
  }

  function clearOriginInput() {
    originCoord = null;
    originName = '';
    if (elInputOrigin) elInputOrigin.value = '';
    if (elBtnClearOrigin) elBtnClearOrigin.style.display = 'none';
    if (elBtnGpsOrigin) elBtnGpsOrigin.style.display = 'flex';
    if (originMarker) {
      originMarker.remove();
      originMarker = null;
    }
    checkCanCalculateRoute();
    clearRouteLineOnly();
    setActiveTarget('origin');
    if (elInputOrigin) elInputOrigin.focus();
  }

  function clearDestInput() {
    destCoord = null;
    destName = '';
    if (elInputDest) elInputDest.value = '';
    if (elBtnClearDest) elBtnClearDest.style.display = 'none';
    if (destMarker) {
      destMarker.remove();
      destMarker = null;
    }
    checkCanCalculateRoute();
    clearRouteLineOnly();
    setActiveTarget('dest');
    if (elInputDest) elInputDest.focus();
  }

  function clearRouteLineOnly() {
    exitNavigationPreview();
    calculatedRoutes = [];
    selectedRouteIdx = 0;
    if (elRouteResultsCard) elRouteResultsCard.style.display = 'none';
    if (elAltRoutesSection) elAltRoutesSection.style.display = 'none';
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
  }

  function swapLocations() {
    if (elBtnSwapLocations) {
      elBtnSwapLocations.classList.add('rotating');
      setTimeout(() => elBtnSwapLocations.classList.remove('rotating'), 300);
    }

    const tmpCoord = originCoord;
    originCoord = destCoord;
    destCoord = tmpCoord;

    const tmpName = originName;
    originName = destName;
    destName = tmpName;

    if (elInputOrigin) elInputOrigin.value = originName || '';
    if (elInputDest) elInputDest.value = destName || '';

    if (elBtnClearOrigin) elBtnClearOrigin.style.display = originCoord ? 'flex' : 'none';
    if (elBtnGpsOrigin) elBtnGpsOrigin.style.display = originCoord ? 'none' : 'flex';
    if (elBtnClearDest) elBtnClearDest.style.display = destCoord ? 'flex' : 'none';

    // Update map markers
    if (originMarker) {
      originMarker.remove();
      originMarker = null;
    }
    if (destMarker) {
      destMarker.remove();
      destMarker = null;
    }
    if (originCoord) {
      const el = document.createElement('div');
      el.className = 'origin-marker-pin';
      originMarker = new maplibregl.Marker({ element: el }).setLngLat([originCoord.lng, originCoord.lat]).addTo(map);
    }
    if (destCoord) {
      const el = document.createElement('div');
      el.className = 'dest-marker-pin';
      destMarker = new maplibregl.Marker({ element: el }).setLngLat([destCoord.lng, destCoord.lat]).addTo(map);
    }

    if (intermediateStops.length > 1) {
      intermediateStops.reverse();
      if (elStopsContainerFields) {
        intermediateStops.forEach((s) => elStopsContainerFields.appendChild(s.wrapEl));
      }
      if (elStopsTrackNodes) {
        intermediateStops.forEach((s) => {
          elStopsTrackNodes.appendChild(s.trackNodeEl);
          elStopsTrackNodes.appendChild(s.trackLineEl);
        });
      }
    }

    checkCanCalculateRoute();
    showToast('Swapped starting point and destination');

    if (originCoord && destCoord) {
      calculateRoute();
    }
  }

  function handleGpsOrigin() {
    if ('geolocation' in navigator) {
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          const lat = pos.coords.latitude;
          const lng = pos.coords.longitude;
          placeOrigin(lng, lat, 'My Current Location');
          if (map) map.flyTo({ center: [lng, lat], zoom: 15 });
        },
        (err) => {
          console.warn('Geolocation unavailable/denied, falling back to Easycater HQ:', err);
          useEasycaterHqOrigin();
        },
        { timeout: 3500 }
      );
    } else {
      useEasycaterHqOrigin();
    }
  }

  function useEasycaterHqOrigin() {
    const lat = 22.317076;
    const lng = 73.168173;
    const name = 'EASYCATER SERVICES PLATFORM PRIVATE LIMITED';
    placeOrigin(lng, lat, name);
    if (map) map.flyTo({ center: [lng, lat], zoom: 15.5 });
  }

  // --- Live Autocomplete Typeahead ---
  function attachAutocomplete(inputEl, dropdownEl, onSelect) {
    let debounceTimer = null;
    let currentSuggestions = [];
    let selectedIdx = -1;

    function closeDropdown() {
      dropdownEl.style.display = 'none';
      dropdownEl.innerHTML = '';
      currentSuggestions = [];
      selectedIdx = -1;
    }

    function renderSuggestions(suggestions) {
      dropdownEl.innerHTML = '';
      currentSuggestions = suggestions;
      selectedIdx = -1;

      if (!suggestions || suggestions.length === 0) {
        const empty = document.createElement('div');
        empty.className = 'ac-empty';
        empty.textContent = 'No matching places found';
        dropdownEl.appendChild(empty);
        dropdownEl.style.display = 'block';
        return;
      }

      suggestions.forEach((s, idx) => {
        const item = document.createElement('div');
        item.className = 'ac-item';
        item.dataset.index = idx;

        const placeType = (s.place_type || '').toLowerCase();
        const isLandmark = ['roundabout', 'traffic_circle', 'junction', 'rotary', 'locality', 'landmark'].includes(placeType);
        const isBuilding = placeType === 'building' || (s.id && s.id.startsWith('bld_'));

        let badgeClass = 'ac-badge-poi';
        let badgeLabel = s.category || placeType || 'Place';
        let iconSvg = '';

        if (isLandmark) {
          badgeClass = 'ac-badge-landmark';
          badgeLabel = placeType === 'roundabout' ? 'Roundabout' : 'Landmark';
          iconSvg = `
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#38bdf8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <circle cx="12" cy="12" r="8"></circle>
              <path d="M12 2v4M12 18v4M2 12h4M18 12h4"></path>
            </svg>
          `;
        } else if (isBuilding) {
          badgeClass = 'ac-badge-building';
          badgeLabel = 'Building / Office';
          iconSvg = `
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#94a3b8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <rect x="4" y="2" width="16" height="20" rx="2" ry="2"></rect>
              <line x1="9" y1="22" x2="9" y2="12"></line>
              <line x1="15" y1="22" x2="15" y2="12"></line>
            </svg>
          `;
        } else {
          iconSvg = `
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#16a34a" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"></path>
              <circle cx="12" cy="10" r="3"></circle>
            </svg>
          `;
        }

        const iconBox = document.createElement('div');
        iconBox.className = 'ac-icon';
        iconBox.innerHTML = iconSvg;

        const content = document.createElement('div');
        content.className = 'ac-content';

        const titleRow = document.createElement('div');
        titleRow.className = 'ac-title-row';

        const titleText = document.createElement('span');
        titleText.className = 'ac-title-text';
        titleText.textContent = s.name || s.primary_text || 'Place';

        const badge = document.createElement('span');
        badge.className = `ac-badge ${badgeClass}`;
        badge.textContent = badgeLabel;

        titleRow.appendChild(titleText);
        titleRow.appendChild(badge);
        content.appendChild(titleRow);

        const subText = s.secondary_text || s.formatted_address || s.place_type;
        if (subText) {
          const sub = document.createElement('div');
          sub.className = 'ac-sub';
          sub.textContent = subText;
          content.appendChild(sub);
        }

        item.appendChild(iconBox);
        item.appendChild(content);

        item.addEventListener('click', (ev) => {
          ev.stopPropagation();
          const place = currentSuggestions[idx];
          if (place && place.location) {
            closeDropdown();
            onSelect(place.location.lng, place.location.lat, place.name || place.primary_text);
          }
        });

        dropdownEl.appendChild(item);
      });

      dropdownEl.style.display = 'block';
    }

    inputEl.addEventListener('input', () => {
      const q = inputEl.value.trim();
      clearTimeout(debounceTimer);

      if (q.length < 1) {
        closeDropdown();
        return;
      }

      debounceTimer = setTimeout(async () => {
        try {
          let url = `/v1/places/autocomplete?q=${encodeURIComponent(q)}&limit=6`;
          if (originCoord) {
            url += `&lat=${originCoord.lat}&lng=${originCoord.lng}`;
          } else if (map) {
            const center = map.getCenter();
            url += `&lat=${center.lat}&lng=${center.lng}`;
          }

          const res = await fetch(url, { headers: getAuthHeaders() });
          if (!res.ok) return;
          const json = await res.json();
          const suggestions = (json.data && json.data.suggestions) || [];
          renderSuggestions(suggestions);
        } catch (err) {
          console.warn('Autocomplete fetch error:', err);
        }
      }, 200);
    });

    inputEl.addEventListener('keydown', (e) => {
      if (dropdownEl.style.display !== 'block' || !currentSuggestions.length) return;

      if (e.key === 'ArrowDown') {
        e.preventDefault();
        selectedIdx = (selectedIdx + 1) % currentSuggestions.length;
        highlightItem();
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        selectedIdx = (selectedIdx - 1 + currentSuggestions.length) % currentSuggestions.length;
        highlightItem();
      } else if (e.key === 'Enter') {
        e.preventDefault();
        if (selectedIdx >= 0 && selectedIdx < currentSuggestions.length) {
          const place = currentSuggestions[selectedIdx];
          if (place && place.location) {
            closeDropdown();
            onSelect(place.location.lng, place.location.lat, place.name || place.primary_text);
          }
        }
      } else if (e.key === 'Escape') {
        closeDropdown();
      }
    });

    function highlightItem() {
      const items = dropdownEl.querySelectorAll('.ac-item');
      items.forEach((it, i) => {
        it.classList.toggle('ac-selected', i === selectedIdx);
        if (i === selectedIdx) {
          it.scrollIntoView({ block: 'nearest' });
        }
      });
    }

    document.addEventListener('click', (e) => {
      if (!inputEl.contains(e.target) && !dropdownEl.contains(e.target)) {
        closeDropdown();
      }
    });
  }

  function checkCanCalculateRoute() {
    const hasOrigin = originCoord && originCoord.lng != null && originCoord.lat != null;
    const hasDest = destCoord && destCoord.lng != null && destCoord.lat != null;
    if (elBtnCalcRoute) {
      elBtnCalcRoute.disabled = !(hasOrigin && hasDest);
    }
  }

  function clearRoute() {
    exitNavigationPreview();
    originCoord = null;
    originName = '';
    destCoord = null;
    destName = '';

    if (elInputOrigin) elInputOrigin.value = '';
    if (elInputDest) elInputDest.value = '';
    if (elBtnClearOrigin) elBtnClearOrigin.style.display = 'none';
    if (elBtnGpsOrigin) elBtnGpsOrigin.style.display = 'flex';
    if (elBtnClearDest) elBtnClearDest.style.display = 'none';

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

    intermediateStops.forEach((s) => {
      if (s.marker) s.marker.remove();
    });
    intermediateStops = [];
    if (elStopsContainerFields) elStopsContainerFields.innerHTML = '';
    if (elStopsTrackNodes) elStopsTrackNodes.innerHTML = '';

    if (elRouteResultsCard) elRouteResultsCard.style.display = 'none';
    if (elSnapResultCard) elSnapResultCard.style.display = 'none';
    if (elAltRoutesSection) elAltRoutesSection.style.display = 'none';
    if (elBtnCalcRoute) elBtnCalcRoute.disabled = true;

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

    setActiveTarget('origin');
    showToast('Route & waypoints cleared');
  }

  // --- Route Calculation ---
  async function calculateRoute() {
    if (!originCoord || !destCoord) return;

    if (elBtnCalcRoute) {
      elBtnCalcRoute.disabled = true;
      const span = elBtnCalcRoute.querySelector('span');
      if (span) span.textContent = 'Calculating...';
    }

    const waypoints = intermediateStops
      .filter((s) => s.coord && s.coord.lng != null && s.coord.lat != null)
      .map((s) => ({ lng: s.coord.lng, lat: s.coord.lat }));

    const payload = {
      origin: { lng: originCoord.lng, lat: originCoord.lat },
      destination: { lng: destCoord.lng, lat: destCoord.lat },
      waypoints: waypoints,
      profile: selectedProfile,
      engine_override: elSelectEngine ? elSelectEngine.value || undefined : undefined,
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
      if (elHudLatency) elHudLatency.textContent = `${elapsed} ms`;
      if (elHudStatus) {
        elHudStatus.textContent = `${res.status} ${res.statusText || 'OK'}`;
        elHudStatus.className = res.ok ? 'hud-val mono status-ok' : 'hud-val mono';
      }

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
      if (elBtnCalcRoute) {
        elBtnCalcRoute.disabled = false;
        const span = elBtnCalcRoute.querySelector('span');
        if (span) span.textContent = 'Calculate Route';
      }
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
      refreshMapSource();
    });

    // Reload map button
    elBtnRefreshMap.addEventListener('click', () => {
      refreshMapSource();
      showToast('Map source refreshed');
    });

    // Vadodara QA Quick-Jump Bookmarks (Alkapuri, Vadiwadi, Sayajigunj)
    const btnAlkapuri = document.getElementById('btn-jump-alkapuri');
    if (btnAlkapuri) {
      btnAlkapuri.addEventListener('click', () => {
        if (map) map.flyTo({ center: [73.1705, 22.3106], zoom: 16, essential: true });
        showToast('Jumped to Alkapuri, Vadodara');
      });
    }
    const btnVadiwadi = document.getElementById('btn-jump-vadiwadi');
    if (btnVadiwadi) {
      btnVadiwadi.addEventListener('click', () => {
        if (map) map.flyTo({ center: [73.1662, 22.3168], zoom: 16, essential: true });
        showToast('Jumped to Vadiwadi, Vadodara');
      });
    }
    const btnSayajigunj = document.getElementById('btn-jump-sayajigunj');
    if (btnSayajigunj) {
      btnSayajigunj.addEventListener('click', () => {
        if (map) map.flyTo({ center: [73.1860, 22.3100], zoom: 16, essential: true });
        showToast('Jumped to Sayajigunj, Vadodara');
      });
    }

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

    function syncTerrainState() {
      if (!map) return;
      const elTerrainToggle = document.getElementById('layer-terrain-3d');
      if (elTerrainToggle && elTerrainToggle.checked) {
        if (!map.getSource('terrain-rgb')) {
          map.addSource('terrain-rgb', {
            type: 'raster-dem',
            url: window.location.origin + '/v1/tiles/terrain/tilejson.json',
            tileSize: 256,
            encoding: 'mapbox'
          });
        }
        try {
          map.setTerrain({ source: 'terrain-rgb', exaggeration: 1.5 });
          if (map.getPitch() < 30) {
            map.easeTo({ pitch: 55, duration: 800 });
          }
        } catch (e) {
          console.warn('Terrain activation notice:', e);
        }
      } else {
        try {
          map.setTerrain(null);
        } catch (e) {}
      }
    }

    const elTerrainToggle = document.getElementById('layer-terrain-3d');
    if (elTerrainToggle) {
      elTerrainToggle.addEventListener('change', syncTerrainState);
    }

    // Bookmarks fly-to with auto 3D tilt
    document.querySelectorAll('.chip-item[data-flyto]').forEach((chip) => {
      chip.addEventListener('click', () => {
        const [lng, lat, zoom] = chip.getAttribute('data-flyto').split(',').map(Number);
        if (map) {
          const elTerrain = document.getElementById('layer-terrain-3d');
          const isTerrainOn = elTerrain && elTerrain.checked;
          const targetPitch = isTerrainOn ? Math.max(map.getPitch(), 55) : map.getPitch();
          map.flyTo({ center: [lng, lat], zoom: zoom || 12, pitch: targetPitch, duration: 1200 });
        }
      });
    });

    // Connected Route Card Events
    if (elInputOrigin) {
      elInputOrigin.addEventListener('focus', () => setActiveTarget('origin'));
      attachAutocomplete(elInputOrigin, elDropdownOrigin, (lng, lat, name) => {
        placeOrigin(lng, lat, name);
      });
    }

    if (elInputDest) {
      elInputDest.addEventListener('focus', () => setActiveTarget('dest'));
      attachAutocomplete(elInputDest, elDropdownDest, (lng, lat, name) => {
        placeDestination(lng, lat, name);
      });
    }

    if (elBtnGpsOrigin) {
      elBtnGpsOrigin.addEventListener('click', (e) => {
        e.stopPropagation();
        handleGpsOrigin();
      });
    }

    if (elBtnClearOrigin) {
      elBtnClearOrigin.addEventListener('click', (e) => {
        e.stopPropagation();
        clearOriginInput();
      });
    }

    if (elBtnClearDest) {
      elBtnClearDest.addEventListener('click', (e) => {
        e.stopPropagation();
        clearDestInput();
      });
    }

    if (elBtnSwapLocations) {
      elBtnSwapLocations.addEventListener('click', (e) => {
        e.stopPropagation();
        swapLocations();
      });
    }

    if (elBtnAddStop) {
      elBtnAddStop.addEventListener('click', (e) => {
        e.stopPropagation();
        addIntermediateStop();
      });
    }

    if (elBtnClearRoute) {
      elBtnClearRoute.addEventListener('click', clearRoute);
    }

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
