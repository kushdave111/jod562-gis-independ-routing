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
  const elBtnSwapWaypoints = document.getElementById('btn-swap-waypoints');
  const elDispOrigin = document.getElementById('disp-origin');
  const elDispDest = document.getElementById('disp-dest');
  const elSelectEngine = document.getElementById('select-engine');
  const elSelectAlgorithm = document.getElementById('select-algorithm');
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
  const elBtnStartNav = document.getElementById('btn-start-nav');
  const elNavHudTop = document.getElementById('nav-hud-top');
  const elNavHudBottom = document.getElementById('nav-hud-bottom');
  const elNavManeuverIcon = document.getElementById('nav-maneuver-icon');
  const elNavInstructionDist = document.getElementById('nav-instruction-dist');
  const elNavInstructionText = document.getElementById('nav-instruction-text');
  const elNavBtnCloseHud = document.getElementById('nav-btn-close-hud');
  const elNavMetricTime = document.getElementById('nav-metric-time');
  const elNavMetricDist = document.getElementById('nav-metric-distance');
  const elNavMetricEta = document.getElementById('nav-metric-eta');
  const elNavMetricSpeed = document.getElementById('nav-metric-speed');
  const elNavBtnPlayPause = document.getElementById('nav-btn-play-pause');
  const elNavIconPause = document.getElementById('nav-icon-pause');
  const elNavIconPlay = document.getElementById('nav-icon-play');
  const elNavBtnModeGps = document.getElementById('nav-btn-mode-gps');
  const elNavBtnRecenter = document.getElementById('nav-btn-recenter');
  const elNavBtnExit = document.getElementById('nav-btn-exit');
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
      if (currentRouteGeoJson && map.getSource('route-line-source')) {
        map.getSource('route-line-source').setData({
          type: 'FeatureCollection',
          features: buildRouteFeatures(currentRouteGeoJson.coordinates || [], true, selectedRouteIdx)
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
      showToast('GIS Studio Map Ready');
    });

    map.on('click', handleMapClick);

    map.on('dragstart', () => {
      if (isNavActive) {
        isCameraLocked = false;
        if (elNavBtnRecenter) elNavBtnRecenter.classList.add('active');
      }
    });

    let lastTileErrorToastAt = 0;
    map.on('error', (e) => {
      console.warn('MapLibre error/fallback:', e);
      const status = e && e.error && e.error.status;
      if (status && status >= 500) {
        const now = Date.now();
        if (now - lastTileErrorToastAt > 5000) {
          lastTileErrorToastAt = now;
          showToast(`Vector tile server error (HTTP ${status}) — check PostGIS/DB connection or switch to OpenStreetMap raster in Layers.`, true);
        }
        if (elHudStatus) {
          elHudStatus.textContent = `${status} TILE ERR`;
          elHudStatus.className = 'hud-val mono';
        }
        return;
      }
      if (elSelectStyleUrl.value === '/v1/tiles/style.json' && (!e.error || status === 404)) {
        console.info('Switching to raster fallback...');
        elSelectStyleUrl.value = 'osm-raster';
        map.setStyle(getMapStyleDefinition('osm-raster'));
      }
    });
  }

  // --- Route Geometry Helpers for Dotted Walking Access ---
  function coordDistMeters(c1, c2) {
    if (!c1 || !c2) return 0;
    const R = 6371000;
    const dLat = (c2[1] - c1[1]) * Math.PI / 180;
    const dLng = (c2[0] - c1[0]) * Math.PI / 180;
    const a = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
              Math.cos(c1[1] * Math.PI / 180) * Math.cos(c2[1] * Math.PI / 180) *
              Math.sin(dLng / 2) * Math.sin(dLng / 2);
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  function calculateBearing(c1, c2) {
    if (!c1 || !c2) return 0;
    const lat1 = c1[1] * Math.PI / 180;
    const lat2 = c2[1] * Math.PI / 180;
    const dLng = (c2[0] - c1[0]) * Math.PI / 180;
    const y = Math.sin(dLng) * Math.cos(lat2);
    const x = Math.cos(lat1) * Math.sin(lat2) - Math.sin(lat1) * Math.cos(lat2) * Math.cos(dLng);
    const brng = Math.atan2(y, x) * 180 / Math.PI;
    return (brng + 360) % 360;
  }

  function getManeuverIconSvg(modifier, type) {
    const mod = (modifier || '').toLowerCase();
    const t = (type || '').toLowerCase();

    if (t === 'arrive' || t.includes('dest')) {
      return `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"></path><line x1="4" y1="22" x2="4" y2="15"></line></svg>`;
    }
    if (mod.includes('uturn') || mod.includes('u-turn')) {
      return `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M9 10v6a4 4 0 0 0 8 0v-9"></path><polyline points="14 10 17 7 20 10"></polyline></svg>`;
    }
    if (mod.includes('sharp_right') || mod === 'sharp right') {
      return `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 7 21 7 21 12"></polyline><path d="M3 17a9 9 0 0 1 18-10"></path></svg>`;
    }
    if (mod.includes('sharp_left') || mod === 'sharp left') {
      return `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="8 7 3 7 3 12"></polyline><path d="M21 17a9 9 0 0 0-18-10"></path></svg>`;
    }
    if (mod.includes('slight_right') || mod === 'slight right') {
      return `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="19" x2="16" y2="7"></line><polyline points="10 6 17 6 18 13"></polyline></svg>`;
    }
    if (mod.includes('slight_left') || mod === 'slight left') {
      return `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="19" x2="8" y2="7"></line><polyline points="14 6 7 6 6 13"></polyline></svg>`;
    }
    if (mod.includes('right')) {
      return `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 6 21 6 21 12"></polyline><path d="M5 20v-7a7 7 0 0 1 7-7h9"></path></svg>`;
    }
    if (mod.includes('left')) {
      return `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 6 3 6 3 12"></polyline><path d="M19 20v-7a7 7 0 0 0-7-7H3"></path></svg>`;
    }
    return `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="19" x2="12" y2="5"></line><polyline points="5 12 12 5 19 12"></polyline></svg>`;
  }

  function buildRouteFeatures(coords, isPrimary = true, routeIndex = 0, summary = '', walkOpts = null) {
    if (!coords || coords.length < 2) return [];
    const features = [];
    let driveStartIdx = 0;
    let driveEndIdx = coords.length - 1;
    const routeMeta = walkOpts || calculatedRoutes[routeIndex] || {};
    const hasExplicitStart = typeof routeMeta.has_start_walk === 'boolean';
    const hasExplicitEnd = typeof routeMeta.has_end_walk === 'boolean';
    const shouldStartWalk = hasExplicitStart
      ? routeMeta.has_start_walk
      : (coords.length >= 3 && coordDistMeters(coords[0], coords[1]) > 1.5);
    const shouldEndWalk = hasExplicitEnd
      ? routeMeta.has_end_walk
      : (coords.length >= 4 && coordDistMeters(coords[coords.length - 2], coords[coords.length - 1]) > 1.5);

    // Start walking segment (only when origin pin is off-road)
    if (shouldStartWalk && driveEndIdx - driveStartIdx >= 2) {
      driveStartIdx = 1;
      features.push({
        type: 'Feature',
        geometry: {
          type: 'LineString',
          coordinates: [coords[0], coords[1]]
        },
        properties: {
          segment: 'walk',
          role: 'start-walk',
          isPrimary,
          routeIndex,
          summary
        }
      });
    }

    // End walking segment (only when destination pin is off-road)
    if (shouldEndWalk && driveEndIdx - driveStartIdx >= 2) {
      driveEndIdx = coords.length - 2;
      features.push({
        type: 'Feature',
        geometry: {
          type: 'LineString',
          coordinates: [coords[coords.length - 2], coords[coords.length - 1]]
        },
        properties: {
          segment: 'walk',
          role: 'end-walk',
          isPrimary,
          routeIndex,
          summary
        }
      });
    }

    // Solid driving route along road network
    features.push({
      type: 'Feature',
      geometry: {
        type: 'LineString',
        coordinates: coords.slice(driveStartIdx, driveEndIdx + 1)
      },
      properties: {
        segment: 'drive',
        isPrimary,
        routeIndex,
        summary,
        active: isPrimary
      }
    });

    return features;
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

      // Alt routes driving casing
      map.addLayer({
        id: 'alt-routes-casing',
        type: 'line',
        source: 'alt-routes-source',
        filter: ['!=', ['get', 'segment'], 'walk'],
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

      // Alt routes driving core
      map.addLayer({
        id: 'alt-routes-core',
        type: 'line',
        source: 'alt-routes-source',
        filter: ['!=', ['get', 'segment'], 'walk'],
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

      // Alt routes dotted walking access
      map.addLayer({
        id: 'alt-routes-walk',
        type: 'line',
        source: 'alt-routes-source',
        filter: ['==', ['get', 'segment'], 'walk'],
        layout: {
          'line-join': 'round',
          'line-cap': 'round'
        },
        paint: {
          'line-color': '#94a3b8',
          'line-width': 3,
          'line-dasharray': [1.5, 2],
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

      // Route casing glow (driving)
      map.addLayer({
        id: 'route-line-casing',
        type: 'line',
        source: 'route-line-source',
        filter: ['!=', ['get', 'segment'], 'walk'],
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

      // Route main polyline (driving)
      map.addLayer({
        id: 'route-line-core',
        type: 'line',
        source: 'route-line-source',
        filter: ['!=', ['get', 'segment'], 'walk'],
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

      // Dotted walking access casing
      map.addLayer({
        id: 'route-walk-casing',
        type: 'line',
        source: 'route-line-source',
        filter: ['==', ['get', 'segment'], 'walk'],
        layout: {
          'line-join': 'round',
          'line-cap': 'round'
        },
        paint: {
          'line-color': '#0284c7',
          'line-width': 7,
          'line-opacity': 0.3
        }
      });

      // Dotted walking access core (dashed line)
      map.addLayer({
        id: 'route-walk-core',
        type: 'line',
        source: 'route-line-source',
        filter: ['==', ['get', 'segment'], 'walk'],
        layout: {
          'line-join': 'round',
          'line-cap': 'round'
        },
        paint: {
          'line-color': '#38bdf8',
          'line-width': 4,
          'line-dasharray': [1.5, 2],
          'line-opacity': 0.95
        }
      });

      // Traveled route layer (dimmed path behind the moving vehicle)
      if (!map.getSource('route-traveled-source')) {
        map.addSource('route-traveled-source', {
          type: 'geojson',
          data: {
            type: 'FeatureCollection',
            features: []
          }
        });

        map.addLayer({
          id: 'route-traveled-core',
          type: 'line',
          source: 'route-traveled-source',
          layout: {
            'line-join': 'round',
            'line-cap': 'round'
          },
          paint: {
            'line-color': '#64748b',
            'line-width': 4.5,
            'line-opacity': 0.5
          }
        }, 'route-line-casing');
      }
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

  function syncWaypointUi() {
    if (originCoord) {
      elDispOrigin.textContent = `${originCoord.lng.toFixed(5)}, ${originCoord.lat.toFixed(5)}`;
      if (!originMarker) {
        const el = document.createElement('div');
        el.className = 'origin-marker-pin';
        originMarker = new maplibregl.Marker({ element: el }).setLngLat([originCoord.lng, originCoord.lat]).addTo(map);
      } else {
        originMarker.setLngLat([originCoord.lng, originCoord.lat]);
      }
    } else {
      elDispOrigin.textContent = "Click 'Set Origin' to place";
      if (originMarker) {
        originMarker.remove();
        originMarker = null;
      }
    }

    if (destCoord) {
      elDispDest.textContent = `${destCoord.lng.toFixed(5)}, ${destCoord.lat.toFixed(5)}`;
      if (!destMarker) {
        const el = document.createElement('div');
        el.className = 'dest-marker-pin';
        destMarker = new maplibregl.Marker({ element: el }).setLngLat([destCoord.lng, destCoord.lat]).addTo(map);
      } else {
        destMarker.setLngLat([destCoord.lng, destCoord.lat]);
      }
    } else {
      elDispDest.textContent = "Click 'Set Destination' to place";
      if (destMarker) {
        destMarker.remove();
        destMarker = null;
      }
    }

    checkCanCalculateRoute();
  }

  function placeOrigin(lng, lat) {
    originCoord = { lng, lat };
    syncWaypointUi();
    showToast('Origin point set');
  }

  function placeDestination(lng, lat) {
    destCoord = { lng, lat };
    syncWaypointUi();
    showToast('Destination point set');
  }

  function swapWaypoints() {
    if (!originCoord && !destCoord) return;
    const prevOrigin = originCoord;
    originCoord = destCoord;
    destCoord = prevOrigin;
    stopNavigation();
    syncWaypointUi();
    if (originCoord && destCoord) {
      calculateRoute();
    } else {
      showToast('Waypoints reversed');
    }
  }

  function checkCanCalculateRoute() {
    elBtnCalcRoute.disabled = !(originCoord && destCoord);
    if (elBtnSwapWaypoints) {
      elBtnSwapWaypoints.disabled = !(originCoord || destCoord);
    }
  }

  function clearRoute() {
    originCoord = null;
    destCoord = null;
    syncWaypointUi();
    if (snapMarker) {
      snapMarker.remove();
      snapMarker = null;
    }
    elRouteResultsCard.style.display = 'none';
    elSnapResultCard.style.display = 'none';
    if (elAltRoutesSection) elAltRoutesSection.style.display = 'none';
    calculatedRoutes = [];
    selectedRouteIdx = 0;
    stopNavigation();

    if (map && map.getSource('route-line-source')) {
      map.getSource('route-line-source').setData({
        type: 'FeatureCollection',
        features: []
      });
    }
    if (map && map.getSource('route-traveled-source')) {
      map.getSource('route-traveled-source').setData({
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
      algorithm: elSelectAlgorithm ? elSelectAlgorithm.value : 'bidirectional_dijkstra',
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

    const rawRoutes = [
      {
        ...data,
        routeLabel: data.summary || 'Shortest route'
      }
    ];

    if (Array.isArray(data.alternatives)) {
      data.alternatives.forEach((alt, idx) => {
        rawRoutes.push({
          ...alt,
          routeLabel: alt.summary || `Alternative ${idx + 1}`
        });
      });
    }

    // Sort routes strictly by shortest physical distance first (tie-break by duration)
    rawRoutes.sort((a, b) => {
      const distDiff = Number(a.total_distance_meters || 0) - Number(b.total_distance_meters || 0);
      if (Math.abs(distDiff) > 0.5) return distDiff;
      return Number(a.total_duration_seconds || 0) - Number(b.total_duration_seconds || 0);
    });

    const baseDist = Number(rawRoutes[0].total_distance_meters || 0);
    const baseDur = Number(rawRoutes[0].total_duration_seconds || 0);
    const minDur = Math.min(...rawRoutes.map((r) => Number(r.total_duration_seconds || 0)));

    calculatedRoutes = rawRoutes.map((r, idx) => {
      const isPrimary = idx === 0;
      const rDur = Number(r.total_duration_seconds || 0);
      const isFastestAlt = !isPrimary && rDur === minDur && rDur < baseDur - 30;
      return {
        ...r,
        isPrimary,
        isFastestAlt,
        delta_distance_meters: isPrimary ? 0 : Math.round((Number(r.total_distance_meters || 0) - baseDist) * 10) / 10,
        delta_duration_seconds: isPrimary ? 0 : Math.round((rDur - baseDur) * 10) / 10,
        badgeLabel: isPrimary ? 'Shortest' : (isFastestAlt ? 'Fastest' : 'Alt'),
        badgeClass: isPrimary ? 'primary' : (isFastestAlt ? 'fastest' : 'alt'),
        routeDesc: isPrimary
          ? 'Shortest physical distance'
          : (isFastestAlt ? 'Fastest route by ETA' : 'Alternative corridor option')
      };
    });

    selectedRouteIdx = 0;
    renderRouteCards();
    displayActiveRoute(0, true);
  }

  function formatDurationMinutes(totalMinutes) {
    if (totalMinutes < 60) {
      return `${totalMinutes} min`;
    }
    if (totalMinutes >= 1440) {
      const days = Math.floor(totalMinutes / 1440);
      const remHours = Math.floor((totalMinutes % 1440) / 60);
      return remHours > 0 ? `${days} d ${remHours} hr` : `${days} d`;
    }
    const hours = Math.floor(totalMinutes / 60);
    const remMins = totalMinutes % 60;
    return remMins > 0 ? `${hours} hr ${remMins} min` : `${hours} hr`;
  }

  function formatDurationText(seconds) {
    const sec = Math.max(0, Number(seconds || 0));
    const totalMins = Math.round(sec / 60);
    if (sec > 0 && totalMins === 0) return '< 1 min';
    return formatDurationMinutes(totalMins);
  }

  function formatDeltaDurationText(deltaSeconds) {
    const deltaMins = Math.round(Number(deltaSeconds || 0) / 60);
    if (deltaMins === 0) return '0 min';
    const sign = deltaMins > 0 ? '+' : '-';
    return `${sign}${formatDurationMinutes(Math.abs(deltaMins))}`;
  }

  function renderRouteCards() {
    if (!elAltRoutesContainer) return;
    elAltRoutesContainer.innerHTML = '';

    if (calculatedRoutes.length === 0) {
      if (elAltRoutesSection) elAltRoutesSection.style.display = 'none';
      return;
    }

    if (elAltRoutesSection) elAltRoutesSection.style.display = 'flex';

    calculatedRoutes.forEach((r, idx) => {
      const card = document.createElement('div');
      card.className = `alt-route-card ${idx === selectedRouteIdx ? 'active' : ''}`;
      card.onclick = () => switchActiveRoute(idx);

      const distKm = (Number(r.total_distance_meters || 0) / 1000).toFixed(1);
      const durText = formatDurationText(r.total_duration_seconds);

      let deltaText = '';
      if (!r.isPrimary && r.delta_duration_seconds !== undefined) {
        const deltaMin = Math.round(r.delta_duration_seconds / 60);
        const deltaKm = (r.delta_distance_meters / 1000).toFixed(1);
        const signDur = formatDeltaDurationText(r.delta_duration_seconds);
        const signKm = Number(deltaKm) > 0 ? `+${deltaKm}` : `${deltaKm}`;
        if (deltaMin === 0 && Number(deltaKm) === 0) {
          deltaText = 'Similar ETA';
        } else if (deltaMin === 0) {
          deltaText = `${signKm} km`;
        } else if (Number(deltaKm) === 0) {
          deltaText = signDur;
        } else {
          deltaText = `${signDur}, ${signKm} km`;
        }
      } else {
        deltaText = 'Shortest route';
      }

      card.innerHTML = `
        <div class="alt-route-info">
          <div class="alt-route-title">
            <span style="font-weight: 600;">${r.routeLabel}</span>
            <span class="alt-route-badge ${r.badgeClass || (r.isPrimary ? 'primary' : 'alt')}">${r.badgeLabel || (r.isPrimary ? 'Shortest' : 'Alt')}</span>
          </div>
          <div class="alt-route-desc">${r.routeDesc || (r.isPrimary ? 'Shortest physical distance' : 'Alternative corridor option')}</div>
        </div>
        <div class="alt-route-metrics">
          <div class="alt-route-time mono">${durText} • ${distKm} km</div>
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
    const durText = formatDurationText(totalDur);
    const engineUsed = (route.engine_used || 'default').toUpperCase();

    elResDistance.textContent = `${distKm} km`;
    elResDuration.textContent = durText;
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
      const primaryFeatures = buildRouteFeatures(route.geojson.coordinates || [], true, index, route.summary || '', route);
      map.getSource('route-line-source').setData({
        type: 'FeatureCollection',
        features: primaryFeatures
      });
    }

    // Inactive Alternative Routes
    if (map.getSource('alt-routes-source')) {
      const altFeatures = [];
      calculatedRoutes.forEach((r, idx) => {
        if (idx !== index && r.geojson && r.geojson.coordinates) {
          const feats = buildRouteFeatures(r.geojson.coordinates, false, idx, r.summary || '', r);
          altFeatures.push(...feats);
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

  // ==========================================================================
  // Google Maps Style Turn-by-Turn Live Navigation Engine
  // ==========================================================================
  let isNavActive = false;
  let isNavPaused = false;
  let isNavGpsMode = false;
  let navSpeedMultiplier = 1;
  let navCurrentDist = 0;
  let navTotalDist = 0;
  let navCumulDists = [];
  let navCoords = [];
  let navSteps = [];
  let navPuckMarker = null;
  let navPuckBodyEl = null;
  let navAnimFrameId = null;
  let navLastTimestamp = 0;
  let navWatchId = null;
  let isCameraLocked = true;
  let currentNavBearing = 0;
  let navActiveStepIdx = -1;

  function startNavigation() {
    if (!calculatedRoutes || calculatedRoutes.length === 0) {
      showToast('Please calculate a route first', true);
      return;
    }

    const route = calculatedRoutes[selectedRouteIdx] || calculatedRoutes[0];
    if (!route || !route.geojson || !route.geojson.coordinates || route.geojson.coordinates.length < 2) {
      showToast('No valid route geometry available', true);
      return;
    }

    stopNavigation();

    navCoords = route.geojson.coordinates;
    navCumulDists = [0];
    for (let i = 1; i < navCoords.length; i++) {
      navCumulDists.push(navCumulDists[i - 1] + coordDistMeters(navCoords[i - 1], navCoords[i]));
    }
    navTotalDist = navCumulDists[navCumulDists.length - 1];

    if (navTotalDist <= 1) {
      showToast('Route distance is too short for navigation', true);
      return;
    }

    navSteps = [];
    let accStepDist = 0;
    (route.legs || []).forEach((leg) => {
      (leg.steps || []).forEach((st) => {
        const stepDist = Number(st.distance_meters || 0);
        accStepDist += stepDist;
        navSteps.push({
          instruction: st.instruction || 'Continue',
          distance: stepDist,
          targetDist: accStepDist,
          maneuver: st.maneuver || { type: 'continue', modifier: 'straight' }
        });
      });
    });

    if (navSteps.length === 0) {
      navSteps.push({
        instruction: 'Follow route to destination',
        distance: navTotalDist,
        targetDist: navTotalDist,
        maneuver: { type: 'depart', modifier: 'straight' }
      });
    }

    isNavActive = true;
    isNavPaused = false;
    isNavGpsMode = false;
    navSpeedMultiplier = 1;
    navCurrentDist = 0;
    isCameraLocked = true;
    navActiveStepIdx = -1;

    // Create Vehicle Marker Puck
    const puckContainer = document.createElement('div');
    puckContainer.className = 'nav-puck-container';
    puckContainer.innerHTML = `
      <div class="nav-puck-pulse"></div>
      <div class="nav-puck-body" id="nav-puck-body">
        <div class="nav-puck-arrow"></div>
      </div>
    `;
    navPuckBodyEl = puckContainer.querySelector('.nav-puck-body');

    navPuckMarker = new maplibregl.Marker({ element: puckContainer, anchor: 'center' })
      .setLngLat(navCoords[0])
      .addTo(map);

    currentNavBearing = calculateBearing(navCoords[0], navCoords[1]);
    if (navPuckBodyEl) {
      navPuckBodyEl.style.transform = `rotate(${Math.round(currentNavBearing)}deg)`;
    }

    // Show HUDs
    if (elNavHudTop) elNavHudTop.style.display = 'flex';
    if (elNavHudBottom) elNavHudBottom.style.display = 'flex';
    if (elNavBtnModeGps) elNavBtnModeGps.classList.remove('active');
    if (elNavBtnRecenter) elNavBtnRecenter.classList.remove('active');
    if (elNavIconPause) elNavIconPause.style.display = 'block';
    if (elNavIconPlay) elNavIconPlay.style.display = 'none';

    document.querySelectorAll('.nav-speed-pill').forEach((pill) => {
      pill.classList.toggle('active', pill.getAttribute('data-speed') === '1');
    });

    // 3D Perspective Google Maps follow
    map.easeTo({
      center: navCoords[0],
      bearing: currentNavBearing,
      pitch: 55,
      zoom: 18.2,
      duration: 800
    });

    // Hide inactive alt routes for clarity during navigation
    if (map.getLayer('alt-routes-casing')) map.setLayoutProperty('alt-routes-casing', 'visibility', 'none');
    if (map.getLayer('alt-routes-core')) map.setLayoutProperty('alt-routes-core', 'visibility', 'none');
    if (map.getLayer('alt-routes-walk')) map.setLayoutProperty('alt-routes-walk', 'visibility', 'none');

    // Initial state update
    updateNavStateAtDistance(0);

    // Start simulation loop
    navLastTimestamp = performance.now();
    navAnimFrameId = requestAnimationFrame(navSimulationLoop);

    showToast('Navigation started');
  }

  function navSimulationLoop(timestamp) {
    if (!isNavActive || isNavGpsMode) return;

    if (!isNavPaused) {
      const dt = Math.min(100, Math.max(0, timestamp - navLastTimestamp));
      navLastTimestamp = timestamp;

      // Base speed: 12.5 m/s (~45 km/h) * multiplier
      const speedMps = 12.5 * navSpeedMultiplier;
      navCurrentDist += speedMps * (dt / 1000);

      if (navCurrentDist >= navTotalDist) {
        navCurrentDist = navTotalDist;
        updateNavStateAtDistance(navCurrentDist);
        showToast('You have arrived at your destination!');
        setTimeout(() => {
          if (isNavActive) stopNavigation();
        }, 2500);
        return;
      }

      updateNavStateAtDistance(navCurrentDist);
    } else {
      navLastTimestamp = timestamp;
    }

    navAnimFrameId = requestAnimationFrame(navSimulationLoop);
  }

  function updateNavStateAtDistance(dist) {
    if (!navCoords || navCoords.length < 2) return;

    let segIdx = 0;
    while (segIdx < navCumulDists.length - 2 && navCumulDists[segIdx + 1] <= dist) {
      segIdx++;
    }

    const segStartDist = navCumulDists[segIdx];
    const segEndDist = navCumulDists[segIdx + 1] || (segStartDist + 0.001);
    const segLen = Math.max(0.001, segEndDist - segStartDist);
    const t = Math.max(0, Math.min(1, (dist - segStartDist) / segLen));

    const p0 = navCoords[segIdx];
    const p1 = navCoords[segIdx + 1];

    const curLng = p0[0] + t * (p1[0] - p0[0]);
    const curLat = p0[1] + t * (p1[1] - p0[1]);
    const curCoord = [curLng, curLat];

    currentNavBearing = calculateBearing(p0, p1);

    if (navPuckMarker) {
      navPuckMarker.setLngLat(curCoord);
    }
    if (navPuckBodyEl) {
      navPuckBodyEl.style.transform = `rotate(${Math.round(currentNavBearing)}deg)`;
    }

    if (isCameraLocked && map) {
      map.easeTo({
        center: curCoord,
        bearing: currentNavBearing,
        pitch: 55,
        zoom: 18.2,
        duration: 100
      });
    }

    // Traveled line behind vehicle (gray)
    const traveledCoords = [...navCoords.slice(0, segIdx + 1), curCoord];
    if (map && map.getSource('route-traveled-source')) {
      map.getSource('route-traveled-source').setData({
        type: 'FeatureCollection',
        features: [{
          type: 'Feature',
          geometry: { type: 'LineString', coordinates: traveledCoords },
          properties: {}
        }]
      });
    }

    // Remaining line ahead of vehicle (vibrant blue & dotted walking)
    const remainingCoords = [curCoord, ...navCoords.slice(segIdx + 1)];
    if (map && map.getSource('route-line-source')) {
      const activeRoute = calculatedRoutes[selectedRouteIdx] || {};
      const navWalkOpts = {
        has_start_walk: segIdx === 0 && Boolean(activeRoute.has_start_walk),
        has_end_walk: typeof activeRoute.has_end_walk === 'boolean' ? activeRoute.has_end_walk : undefined
      };
      const remainingFeatures = buildRouteFeatures(remainingCoords, true, selectedRouteIdx, '', navWalkOpts);
      map.getSource('route-line-source').setData({
        type: 'FeatureCollection',
        features: remainingFeatures
      });
    }

    updateStepGuidance(dist);
    updateNavMetrics(dist);
  }

  function updateStepGuidance(dist) {
    if (!navSteps || navSteps.length === 0) return;

    let stepIdx = 0;
    while (stepIdx < navSteps.length - 1 && dist >= navSteps[stepIdx].targetDist) {
      stepIdx++;
    }

    const currentStep = navSteps[stepIdx];
    const distToManeuver = Math.max(0, currentStep.targetDist - dist);

    if (elNavInstructionDist) {
      const distStr = distToManeuver > 1000
        ? `${(distToManeuver / 1000).toFixed(1)} km`
        : `${Math.round(distToManeuver)} m`;
      elNavInstructionDist.textContent = distToManeuver <= 5 ? 'Now' : `In ${distStr}`;
    }

    if (elNavInstructionText) {
      elNavInstructionText.textContent = currentStep.instruction;
    }

    if (elNavManeuverIcon) {
      elNavManeuverIcon.innerHTML = getManeuverIconSvg(
        currentStep.maneuver.modifier,
        currentStep.maneuver.type
      );
    }

    if (stepIdx !== navActiveStepIdx) {
      navActiveStepIdx = stepIdx;
      const stepItems = elStepsContainer.querySelectorAll('.step-item');
      stepItems.forEach((el, idx) => {
        if (idx === stepIdx) {
          el.classList.add('step-active');
          el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        } else {
          el.classList.remove('step-active');
        }
      });
    }
  }

  function updateNavMetrics(dist) {
    const remainingMeters = Math.max(0, navTotalDist - dist);
    const speedMps = isNavGpsMode ? 12.5 : (12.5 * navSpeedMultiplier);
    const remainingSeconds = Math.round(remainingMeters / speedMps);

    if (elNavMetricTime) {
      elNavMetricTime.textContent = remainingSeconds <= 0 ? '< 1 min' : formatDurationText(remainingSeconds);
    }

    if (elNavMetricDist) {
      const distStr = remainingMeters > 1000
        ? `${(remainingMeters / 1000).toFixed(1)} km`
        : `${Math.round(remainingMeters)} m`;
      elNavMetricDist.textContent = distStr;
    }

    if (elNavMetricEta) {
      const etaDate = new Date(Date.now() + remainingSeconds * 1000);
      const hours = etaDate.getHours();
      const minutes = etaDate.getMinutes();
      const ampm = hours >= 12 ? 'PM' : 'AM';
      const formattedHours = hours % 12 === 0 ? 12 : hours % 12;
      const formattedMinutes = minutes < 10 ? `0${minutes}` : minutes;
      elNavMetricEta.textContent = `ETA ${formattedHours}:${formattedMinutes} ${ampm}`;
    }

    if (elNavMetricSpeed) {
      const speedKmh = Math.round(speedMps * 3.6);
      elNavMetricSpeed.textContent = `${speedKmh} km/h`;
    }
  }

  function snapGpsToRoute(lng, lat) {
    if (!navCoords || navCoords.length < 2) return;

    let bestDist = Infinity;
    let bestSegIdx = 0;
    let bestT = 0;

    for (let i = 0; i < navCoords.length - 1; i++) {
      const p1 = navCoords[i];
      const p2 = navCoords[i + 1];

      const dx = p2[0] - p1[0];
      const dy = p2[1] - p1[1];
      const segLenSq = dx * dx + dy * dy;

      let t = 0;
      if (segLenSq > 1e-12) {
        t = ((lng - p1[0]) * dx + (lat - p1[1]) * dy) / segLenSq;
        t = Math.max(0, Math.min(1, t));
      }

      const projLng = p1[0] + t * dx;
      const projLat = p1[1] + t * dy;
      const distToSeg = coordDistMeters([lng, lat], [projLng, projLat]);

      if (distToSeg < bestDist) {
        bestDist = distToSeg;
        bestSegIdx = i;
        bestT = t;
      }
    }

    const segStartDist = navCumulDists[bestSegIdx];
    const segEndDist = navCumulDists[bestSegIdx + 1] || segStartDist;
    const snappedRouteDist = segStartDist + bestT * (segEndDist - segStartDist);

    navCurrentDist = snappedRouteDist;
    updateNavStateAtDistance(navCurrentDist);
  }

  function toggleNavPlayPause() {
    if (!isNavActive) return;
    isNavPaused = !isNavPaused;

    if (elNavIconPause) elNavIconPause.style.display = isNavPaused ? 'none' : 'block';
    if (elNavIconPlay) elNavIconPlay.style.display = isNavPaused ? 'block' : 'none';

    if (!isNavPaused) {
      navLastTimestamp = performance.now();
      showToast('Resumed');
    } else {
      showToast('Paused');
    }
  }

  function setNavSpeedMultiplier(mult) {
    navSpeedMultiplier = mult;
    document.querySelectorAll('.nav-speed-pill').forEach((pill) => {
      pill.classList.toggle('active', Number(pill.getAttribute('data-speed')) === mult);
    });
    updateNavMetrics(navCurrentDist);
    showToast(`Simulation speed: ${mult}x`);
  }

  function toggleNavGpsMode() {
    if (!isNavActive) return;

    isNavGpsMode = !isNavGpsMode;
    if (elNavBtnModeGps) elNavBtnModeGps.classList.toggle('active', isNavGpsMode);

    if (isNavGpsMode) {
      if (navAnimFrameId) {
        cancelAnimationFrame(navAnimFrameId);
        navAnimFrameId = null;
      }
      if ('geolocation' in navigator) {
        navWatchId = navigator.geolocation.watchPosition(
          (pos) => {
            snapGpsToRoute(pos.coords.longitude, pos.coords.latitude);
          },
          (err) => {
            console.warn('GPS watch error:', err);
            showToast('GPS unavailable, using route simulation', true);
            toggleNavGpsMode();
          },
          { enableHighAccuracy: true, maximumAge: 1000 }
        );
        showToast('Live GPS Tracking Enabled');
      } else {
        showToast('Geolocation not supported in browser', true);
        isNavGpsMode = false;
        if (elNavBtnModeGps) elNavBtnModeGps.classList.remove('active');
      }
    } else {
      if (navWatchId !== null) {
        navigator.geolocation.clearWatch(navWatchId);
        navWatchId = null;
      }
      navLastTimestamp = performance.now();
      navAnimFrameId = requestAnimationFrame(navSimulationLoop);
      showToast('Switched to Route Simulation');
    }
  }

  function recenterNavCamera() {
    isCameraLocked = true;
    if (elNavBtnRecenter) elNavBtnRecenter.classList.remove('active');
    if (navPuckMarker) {
      map.easeTo({
        center: navPuckMarker.getLngLat(),
        bearing: currentNavBearing,
        pitch: 55,
        zoom: 18.2,
        duration: 500
      });
      showToast('Camera re-centered on vehicle');
    }
  }

  function stopNavigation() {
    if (!isNavActive) return;
    isNavActive = false;
    isNavPaused = false;
    isNavGpsMode = false;

    if (navAnimFrameId) {
      cancelAnimationFrame(navAnimFrameId);
      navAnimFrameId = null;
    }

    if (navWatchId !== null) {
      navigator.geolocation.clearWatch(navWatchId);
      navWatchId = null;
    }

    if (navPuckMarker) {
      navPuckMarker.remove();
      navPuckMarker = null;
      navPuckBodyEl = null;
    }

    if (elNavHudTop) elNavHudTop.style.display = 'none';
    if (elNavHudBottom) elNavHudBottom.style.display = 'none';

    if (map && map.getSource('route-traveled-source')) {
      map.getSource('route-traveled-source').setData({
        type: 'FeatureCollection',
        features: []
      });
    }

    if (currentRouteGeoJson && map && map.getSource('route-line-source')) {
      map.getSource('route-line-source').setData({
        type: 'FeatureCollection',
        features: buildRouteFeatures(currentRouteGeoJson.coordinates || [], true, selectedRouteIdx, '')
      });
    }

    if (map && map.getLayer('alt-routes-casing')) map.setLayoutProperty('alt-routes-casing', 'visibility', 'visible');
    if (map && map.getLayer('alt-routes-core')) map.setLayoutProperty('alt-routes-core', 'visibility', 'visible');
    if (map && map.getLayer('alt-routes-walk')) map.setLayoutProperty('alt-routes-walk', 'visibility', 'visible');

    if (elStepsContainer) {
      elStepsContainer.querySelectorAll('.step-item').forEach(el => el.classList.remove('step-active'));
    }

    if (map) {
      map.easeTo({
        pitch: 0,
        bearing: 0,
        duration: 600
      });
    }
    showToast('Navigation exited');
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
              features: buildRouteFeatures(currentRouteGeoJson.coordinates || [], true, selectedRouteIdx)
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
      'layer-roads': ['road', 'highway', 'transportation', 'railway'],
      'layer-buildings': ['building'],
      'layer-water': ['water', 'waterway'],
      'layer-landuse': ['landuse', 'landcover', 'park', 'lulc'],
      'layer-labels': ['label', 'place', 'poi']
    };

    Object.entries(layerMapping).forEach(([elemId, patterns]) => {
      const toggle = document.getElementById(elemId);
      if (!toggle) return;
      toggle.addEventListener('change', (e) => {
        if (!map) return;
        const visible = e.target.checked;
        const visibility = visible ? 'visible' : 'none';
        const layers = map.getStyle().layers || [];
        layers.forEach((ly) => {
          const match = patterns.some((p) => ly.id.toLowerCase().includes(p));
          if (match) {
            map.setLayoutProperty(ly.id, 'visibility', visibility);
          }
        });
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
    if (elBtnSwapWaypoints) {
      elBtnSwapWaypoints.addEventListener('click', swapWaypoints);
    }

    // Profile buttons
    document.querySelectorAll('.profile-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.profile-btn').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        selectedProfile = btn.getAttribute('data-profile');
        if (originCoord && destCoord) {
          calculateRoute();
        }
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

    // Google Maps Style Live Navigation Listeners
    if (elBtnStartNav) {
      elBtnStartNav.addEventListener('click', startNavigation);
    }
    if (elNavBtnCloseHud) {
      elNavBtnCloseHud.addEventListener('click', stopNavigation);
    }
    if (elNavBtnExit) {
      elNavBtnExit.addEventListener('click', stopNavigation);
    }
    if (elNavBtnPlayPause) {
      elNavBtnPlayPause.addEventListener('click', toggleNavPlayPause);
    }
    document.querySelectorAll('.nav-speed-pill').forEach((pill) => {
      pill.addEventListener('click', () => {
        const mult = Number(pill.getAttribute('data-speed')) || 1;
        setNavSpeedMultiplier(mult);
      });
    });
    if (elNavBtnModeGps) {
      elNavBtnModeGps.addEventListener('click', toggleNavGpsMode);
    }
    if (elNavBtnRecenter) {
      elNavBtnRecenter.addEventListener('click', recenterNavCamera);
    }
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
