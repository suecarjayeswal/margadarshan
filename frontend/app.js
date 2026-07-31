/**
 * MARGADARSHAN — MVP Operational Console Logic
 * Handles Map rendering, Event Details, Route Query, Route-Scoped Timeline, SMS Ingestion & API Wiring
 */

(function () {
  'use strict';

  // Application State
  let eventsData = [];          // full flat list (all segment entries) — used for route impact
  let canonicalEventsData = []; // deduplicated by source_hash — used for map/list/timeline display
  let eventsStats = { unique_count: 0, total_12h: 0, all_count: 0 };
  let routeData = null;
  let metricsData = {};
  let selectedEventId = null;
  let map = null;
  let mapEventLayers = [];
  let routeLayerGroup = null;
  let isBackendLive = false;
  let timelineScopeMode = 'all'; // 'all' or 'route'
  let routeImpactedSegmentIds = new Set();

  // Color mapping by event type
  const EVENT_COLORS = {
    LANDSLIDE: '#ef4444',
    FLOOD: '#06b6d4',
    HEAVY_RAIN: '#8b5cf6',
    ACCIDENT: '#f97316',
    CURFEW: '#eab308'
  };

  // ── Google Maps encoded polyline decoder ────────────────────────────────────
  function decodeGooglePolyline(encoded) {
    const coords = [];
    let index = 0, lat = 0, lng = 0;
    while (index < encoded.length) {
      let b, shift = 0, result = 0;
      do { b = encoded.charCodeAt(index++) - 63; result |= (b & 0x1F) << shift; shift += 5; } while (b >= 0x20);
      lat += (result & 1) ? ~(result >> 1) : (result >> 1);
      shift = 0; result = 0;
      do { b = encoded.charCodeAt(index++) - 63; result |= (b & 0x1F) << shift; shift += 5; } while (b >= 0x20);
      lng += (result & 1) ? ~(result >> 1) : (result >> 1);
      coords.push([lat / 1e5, lng / 1e5]);
    }
    return coords;
  }

  // Handles both Google Maps encoded polylines AND the mock "lat,lon;lat,lon" format
  function parseRoutePolyline(polylineStr) {
    if (!polylineStr) return [];
    if (/^[\d.\-;, ]+$/.test(polylineStr)) {
      // Mock format: "lat,lon;lat,lon;..."
      return polylineStr.split(';').map(p => {
        const parts = p.trim().split(',');
        return [parseFloat(parts[0]), parseFloat(parts[1])];
      }).filter(p => !isNaN(p[0]) && !isNaN(p[1]));
    }
    return decodeGooglePolyline(polylineStr);
  }

  // ── Pipeline progress controller ────────────────────────────────────────────
  const PIPELINE_STAGES = [
    { id: 'pl-ingest',   ms: 250  },
    { id: 'pl-extract',  ms: 1800 },
    { id: 'pl-geotag',   ms: 900  },
    { id: 'pl-temporal', ms: 500  },
    { id: 'pl-store',    ms: 200  },
  ];

  function startPipelineProgress() {
    const progressEl = document.getElementById('pipeline-progress');
    const cardEl = document.getElementById('sim-output-card');
    if (progressEl) progressEl.style.display = 'flex';
    if (cardEl) cardEl.style.display = 'none';

    // Reset all to queued
    PIPELINE_STAGES.forEach(s => _setStage(s.id, 'queued', 'QUEUED'));

    const timeouts = [];
    let elapsed = 0;
    PIPELINE_STAGES.forEach((stage, i) => {
      const isLast = i === PIPELINE_STAGES.length - 1;
      const t1 = setTimeout(() => _setStage(stage.id, 'running', 'RUNNING'), elapsed);
      elapsed += stage.ms;
      // All stages except the last get a "done" timer.
      // The last stage stays RUNNING until complete() is actually called —
      // this prevents the UI from showing all-DONE while Gemma is still responding.
      if (!isLast) {
        const t2 = setTimeout(() => _setStage(stage.id, 'done', 'DONE'), elapsed);
        timeouts.push(t1, t2);
      } else {
        timeouts.push(t1);
      }
    });

    return {
      complete(success = true) {
        timeouts.forEach(clearTimeout);
        const cls = success ? 'done' : 'error';
        const lbl = success ? 'DONE' : 'ERROR';
        PIPELINE_STAGES.forEach(s => _setStage(s.id, cls, lbl));
        if (cardEl) cardEl.style.display = 'flex';
      }
    };
  }

  function _setStage(id, state, label) {
    const el = document.getElementById(id);
    if (!el) return;
    el.querySelector('.pl-dot').className = `pl-dot pl-${state}`;
    const st = el.querySelector('.pl-status');
    st.textContent = label;
    st.className = `pl-status mono ${state === 'queued' ? '' : state}`;
  }

  // ── DOM Elements ─────────────────────────────────────────────────────────────
  const liveClockEl = document.getElementById('live-clock');
  const apiLiveBtn = document.getElementById('api-live-btn');
  const debugModal = document.getElementById('debug-modal');
  const modalCloseBtn = document.getElementById('modal-close');
  const debugJsonCode = document.getElementById('debug-json-code');

  const statFbEl = document.getElementById('stat-fb');
  const statIngestedEl = document.getElementById('stat-ingested');
  const statPositiveEl = document.getElementById('stat-positive');
  const sourceHealthStripEl = document.getElementById('source-health-strip');

  const btnSimulate = document.getElementById('btn-simulate');
  const btnSimulateBatch = document.getElementById('btn-simulate-batch');
  const simOutputContainer = document.getElementById('sim-output-container');
  const simSummaryTitleEl = document.getElementById('sim-summary-title');
  const simRawTextEl = document.getElementById('sim-raw-text');
  const simTypeBadgeEl = document.getElementById('sim-type-badge');
  const simConfEl = document.getElementById('sim-conf');

  const smsTextEl = document.getElementById('sms-text');
  const btnSmsSubmit = document.getElementById('btn-sms-submit');

  const eventsQuickListEl = document.getElementById('events-quick-list');

  const routeForm = document.getElementById('route-form');
  const routeSourceInput = document.getElementById('route-source');
  const routeDestInput = document.getElementById('route-dest');
  const routeBanner = document.getElementById('route-banner');
  const routeBannerTitle = document.getElementById('route-banner-title');
  const routeBannerStatus = document.getElementById('route-banner-status');
  const btnRoute = routeForm ? routeForm.querySelector('.btn-route') : null;
  const btnClearRoute = document.getElementById('btn-clear-route');

  const emptyStateEl = document.getElementById('empty-state');
  const eventCardDetailEl = document.getElementById('event-card-detail');
  const cardTypeTag = document.getElementById('card-type-tag');
  const cardId = document.getElementById('card-id');
  const cardTitle = document.getElementById('card-title');
  const cardLocation = document.getElementById('card-location');
  const cardSegment = document.getElementById('card-segment');
  const cardSince = document.getElementById('card-since');
  const cardExpires = document.getElementById('card-expires');
  const cardConfidence = document.getElementById('card-confidence');
  const cardSource = document.getElementById('card-source');
  const cardReverifyBox = document.getElementById('card-reverify-box');
  const revAction = document.getElementById('rev-action');
  const revTarget = document.getElementById('rev-target');
  const revReason = document.getElementById('rev-reason');

  const timelineHeaderTitle = document.getElementById('timeline-header-title');
  const btnScopeAll = document.getElementById('btn-scope-all');
  const btnScopeRoute = document.getElementById('btn-scope-route');
  const timelineBarsContainer = document.getElementById('timeline-bars-container');

  // ── Initialize Application ──────────────────────────────────────────────────
  async function initApp() {
    startClock();
    initMap();
    setupEventListeners();

    await checkBackendHealth();
    await loadMetrics();
    await loadEvents();

    if (canonicalEventsData.length > 0) {
      selectEvent(canonicalEventsData[0].id);
    }
  }

  // Format timestamp into Local Nepal Time (NPT, UTC+5:45)
  function formatNepaliTime(isoStr) {
    if (!isoStr || isoStr === '—') return '—';
    if (typeof isoStr !== 'string' && !(isoStr instanceof Date)) return isoStr;
    const str = String(isoStr);
    if (str.includes('Needs Recheck') || str.includes('UNKNOWN') || str.includes('In 2h')) return str;
    try {
      const d = (isoStr instanceof Date) ? isoStr : new Date(str);
      if (isNaN(d.getTime())) return str;
      const parts = new Intl.DateTimeFormat('en-GB', {
        timeZone: 'Asia/Kathmandu',
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hour12: true
      }).formatToParts(d);

      let month = '', day = '', year = '', hour = '', minute = '', second = '', dayPeriod = '';
      for (const p of parts) {
        if (p.type === 'month') month = p.value;
        if (p.type === 'day') day = p.value;
        if (p.type === 'year') year = p.value;
        if (p.type === 'hour') hour = p.value;
        if (p.type === 'minute') minute = p.value;
        if (p.type === 'second') second = p.value;
        if (p.type === 'dayPeriod') dayPeriod = p.value.toUpperCase();
      }
      return `${day} ${month} ${year}, ${hour}:${minute}:${second} ${dayPeriod} NPT`;
    } catch (e) {
      return str;
    }
  }

  // Live Clock (Local Nepal Time UTC+5:45)
  function startClock() {
    function updateClock() {
      const now = new Date();
      liveClockEl.textContent = formatNepaliTime(now);
    }
    updateClock();
    setInterval(updateClock, 1000);
  }

  // Initialize Leaflet Map
  function initMap() {
    map = L.map('map', {
      center: [27.7172, 85.3240],
      zoom: 8,
      zoomControl: true,
      renderer: L.svg()
    });

    // 1. Tactical Dark (CARTO Base + High-Contrast City & Highway Labels)
    const cartoBase = L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
      attribution: '&copy; OpenStreetMap &copy; CARTO',
      subdomains: 'abcd',
      maxZoom: 19
    });

    const cartoLabels = L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_only_labels/{z}/{x}/{y}{r}.png', {
      attribution: '&copy; OpenStreetMap &copy; CARTO',
      subdomains: 'abcd',
      maxZoom: 19,
      opacity: 0.95
    });

    const palantirGroup = L.layerGroup([cartoBase, cartoLabels]);

    // 2. OpenStreetMap Standard (Full Road Network & Topography)
    const osmStandard = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors',
      maxZoom: 19
    });

    // Default to Tactical Dark (Base + High-Contrast Labels)
    palantirGroup.addTo(map);

    // Layer Switcher Control
    const baseMaps = {
      "🛡️ Tactical Dark (Roads & Labels)": palantirGroup,
      "🌐 OSM Full Road Network": osmStandard
    };

    L.control.layers(baseMaps, null, { position: 'topright', collapsed: false }).addTo(map);

    routeLayerGroup = L.layerGroup().addTo(map);

    // Force Leaflet to recalculate size after layout settles
    setTimeout(() => { if (map) map.invalidateSize(); }, 300);
    window.addEventListener('resize', () => { if (map) map.invalidateSize(); });
  }

  // Unified Fetch helper with fallback to local mock JSON
  async function fetchApiOrMock(apiEndpoint, mockFile, options = {}) {
    try {
      const res = await fetch(apiEndpoint, options);
      if (res.ok) return await res.json();
      throw new Error(`API returned ${res.status}`);
    } catch (err) {
      console.warn(`[Fallback] ${apiEndpoint} → ${mockFile}:`, err.message);
      const mockRes = await fetch(mockFile);
      return await mockRes.json();
    }
  }

  // Check Health
  async function checkBackendHealth() {
    try {
      const res = await fetch('/health', { method: 'GET' });
      if (res.ok) {
        isBackendLive = true;
        apiLiveBtn.querySelector('span:last-child').textContent = 'API LIVE';
        apiLiveBtn.style.borderColor = 'var(--accent-green)';
        return;
      }
    } catch (e) { /* backend offline */ }
    isBackendLive = false;
    apiLiveBtn.querySelector('span:last-child').textContent = 'API MOCKED';
    apiLiveBtn.style.borderColor = 'var(--text-muted)';
  }

  // Load Metrics
  async function loadMetrics() {
    metricsData = await fetchApiOrMock('/api/metrics', 'data/mock_metrics.json');
    statFbEl.textContent = metricsData.N_fb || 28;
    statIngestedEl.textContent = (metricsData.N_gov || 10) + (metricsData.N_sms || 4);
    statPositiveEl.textContent = metricsData.N_positive || 9;
    renderSourceHealthStrip();
  }

  function renderSourceHealthStrip() {
    if (!sourceHealthStripEl) return;
    const sources = metricsData.sources_health || [
      { name: 'DoR / Police Notices', items_24h: metricsData.N_gov || 14, positive_24h: 10, fresh: true },
      { name: 'RONB & FB Feed',       items_24h: metricsData.N_fb  || 28, positive_24h: 18, fresh: true },
      { name: 'SMS Hotline Feed',     items_24h: metricsData.N_sms ||  4, positive_24h:  3, fresh: true }
    ];
    sourceHealthStripEl.innerHTML = '';
    sources.forEach(src => {
      const row = document.createElement('div');
      row.className = 'source-health-row';
      const fresh = src.fresh !== false;
      row.innerHTML = `
        <span><span class="source-health-indicator ${fresh ? '' : 'stale'}"></span>${src.name}</span>
        <span class="mono muted" style="font-size:10px;">${src.items_24h} fetched · ${src.positive_24h} pos</span>
      `;
      sourceHealthStripEl.appendChild(row);
    });
  }

  // Load Events — handles both new {events,unique_count,...} shape and plain array (mock)
  async function loadEvents() {
    const raw = await fetchApiOrMock('/api/events/active', 'data/mock_events.json');

    if (Array.isArray(raw)) {
      eventsData = raw;
      eventsStats = { unique_count: raw.length, total_12h: raw.length, all_count: raw.length };
    } else {
      eventsData = raw.events || [];
      eventsStats = {
        unique_count: raw.unique_count || eventsData.length,
        total_12h:    raw.total_12h    || eventsData.length,
        all_count:    raw.all_count    || eventsData.length,
      };
    }

    // Build canonical (deduplicated) list — one entry per unique disruption.
    // Uses source_hash if available (new mapper), otherwise falls back to
    // (event_type + location_raw) so legacy events deduplicate correctly.
    const seenKeys = new Map();
    eventsData.forEach(ev => {
      const h = ev.source_hash
        || `${(ev.type || ev.event_type || '')}::${(ev.location_raw || '').trim().toLowerCase()}`;
      if (!seenKeys.has(h) || (ev.confidence || 0) > (seenKeys.get(h).confidence || 0)) {
        seenKeys.set(h, ev);
      }
    });
    canonicalEventsData = Array.from(seenKeys.values());

    renderEventsOnMap();
    renderQuickEventsList();
    renderTimelineBars();
    _updateEventCounts();
  }

  function _updateEventCounts() {
    // Update "Active Events List" section header with accurate counts
    const headerEl = document.getElementById('active-events-header');
    if (headerEl) {
      const n = canonicalEventsData.length;
      const n12h = eventsStats.total_12h;
      headerEl.textContent = `Active Events (${n} unique · ${n12h} in 12h)`;
    }
    // Update the positive stat card
    if (statPositiveEl) statPositiveEl.textContent = canonicalEventsData.length;
  }

  // Compute marker opacity based on how far through its lifetime an event is
  function _eventOpacity(evt) {
    const endStr = evt.estimated_end || evt.expires_at;
    if (!endStr) return 0.9;
    const sinceMs = evt.since ? new Date(evt.since).getTime() : Date.now();
    const endMs = new Date(endStr).getTime();
    const nowMs = Date.now();
    if (nowMs >= endMs) return 0.35; // expired but still in store
    const totalMs = endMs - sinceMs;
    if (totalMs <= 0) return 0.9;
    const ratio = Math.max(0, Math.min(1, (nowMs - sinceMs) / totalMs));
    // Fresh event → 0.9, halfway → 0.65, nearly expired → 0.4
    return Math.round((0.9 - ratio * 0.5) * 100) / 100;
  }

  // ── Render events on map ─────────────────────────────────────────────────────
  // Uses canonicalEventsData (deduplicated) for markers — avoids 15 overlapping pins
  // for the same disruption. Opacity varies with how much of the event's lifetime
  // has elapsed (fresh = full, nearly expired = faded).
  const EVENT_ICONS = {
    LANDSLIDE: '⛰️',
    FLOOD: '🌊',
    HEAVY_RAIN: '🌧️',
    ACCIDENT: '🚗',
    CURFEW: '🚫',
    OTHER: '⚠️'
  };

  // ── Render events on map ─────────────────────────────────────────────────────
  // Draws thick labelled polylines with casing glow lines and custom icon badges.
  // Automatically fits map bounds to display all active disruption corridors.
  function renderEventsOnMap() {
    mapEventLayers.forEach(l => map.removeLayer(l));
    mapEventLayers = [];

    const polylineBoundsPoints = [];

    canonicalEventsData.forEach(evt => {
      const color = EVENT_COLORS[evt.type] || '#3b82f6';
      const opacity = _eventOpacity(evt);
      const icon = EVENT_ICONS[evt.type] || '⚠️';
      const futureTag = evt.is_future_warning ? ' ⚠️ WARNING' : '';
      const tooltip = `<div style="font-family:sans-serif; font-size:12px;"><b style="color:${color}">${icon} ${evt.title || evt.type}${futureTag}</b><br><span style="color:#cbd5e1;">${evt.location_raw || ''}</span><br><span class="mono" style="font-size:10px; color:#94a3b8;">SEGMENT: ${evt.segment_id || evt.id}</span></div>`;

      // 1. Draw thick road-segment polyline with glowing casing when geometry is available
      if (evt.geometry && evt.geometry.length >= 2) {
        evt.geometry.forEach(p => polylineBoundsPoints.push(p));

        // Outer glow casing line
        const casing = L.polyline(evt.geometry, {
          color: color,
          weight: 16,
          opacity: opacity * 0.45,
          className: 'active-closure-casing'
        });
        casing.addTo(map);
        mapEventLayers.push(casing);

        // Core thick polyline with dash pattern for impacted state
        const line = L.polyline(evt.geometry, {
          color: color,
          weight: 7,
          opacity: Math.max(0.85, opacity),
          dashArray: '10, 6',
          className: 'active-closure-line'
        });
        line.bindTooltip(tooltip, { direction: 'top', className: 'custom-leaflet-tooltip' });
        line.on('click', () => selectEvent(evt.id));
        line.addTo(map);
        mapEventLayers.push(line);
      }

      // 2. Derive point location for marker & custom label box
      const lat = (evt.lat_override != null) ? evt.lat_override : ((evt.lat != null) ? evt.lat : 27.72);
      const lon = (evt.lon_override != null) ? evt.lon_override : ((evt.lon != null) ? evt.lon : 85.32);
      polylineBoundsPoints.push([lat, lon]);

      // Circle marker with pulsing ring glow
      const marker = L.circleMarker([lat, lon], {
        radius: 10,
        fillColor: color,
        color: '#ffffff',
        weight: 2.5,
        opacity: 1,
        fillOpacity: Math.max(0.75, opacity)
      });
      marker.bindTooltip(tooltip, { direction: 'top', className: 'custom-leaflet-tooltip' });
      marker.on('click', () => selectEvent(evt.id));
      marker.addTo(map);
      mapEventLayers.push(marker);

      // 3. Custom labelled badge box on map
      const labelHtml = `
        <div class="map-label-badge ${(evt.type || 'other').toLowerCase()}" style="opacity:${Math.max(0.8, opacity)}; border-color:${color};">
          <span class="label-icon">${icon}</span>
          <span class="label-title">${evt.type}</span>
        </div>
      `;
      const labelIcon = L.divIcon({
        html: labelHtml,
        className: 'map-label-wrapper',
        iconSize: [120, 26],
        iconAnchor: [60, -10]
      });
      const labelMarker = L.marker([lat, lon], { icon: labelIcon, interactive: true });
      labelMarker.on('click', () => selectEvent(evt.id));
      labelMarker.addTo(map);
      mapEventLayers.push(labelMarker);
    });

    // Auto-fit map viewport to active disruption bounds if points exist
    if (map && polylineBoundsPoints.length > 0) {
      try {
        const bounds = L.latLngBounds(polylineBoundsPoints);
        if (bounds.isValid()) {
          map.fitBounds(bounds, { padding: [50, 50], maxZoom: 10, animate: true });
        }
      } catch (err) {
        console.warn('fitBounds error:', err);
      }
    }
  }

  // Render Events List in Left Pane — shows canonical (unique) events only
  function renderQuickEventsList() {
    eventsQuickListEl.innerHTML = '';
    canonicalEventsData.forEach(evt => {
      const item = document.createElement('div');
      item.className = `quick-event-item ${evt.id === selectedEventId ? 'selected' : ''}`;
      const typeColor = EVENT_COLORS[evt.type] || '#3b82f6';
      const warningBadge = evt.is_future_warning ? '<span style="color:#f59e0b;font-size:9px;"> ⚠ FUTURE</span>' : '';
      item.innerHTML = `
        <div style="display:flex; flex-direction:column; gap:2px; overflow:hidden;">
          <div style="font-weight:600; font-size:12px; color:var(--text-main); text-overflow:ellipsis; overflow:hidden; white-space:nowrap;">${evt.title || evt.id}${warningBadge}</div>
          <div style="font-size:10px; color:var(--text-muted); text-overflow:ellipsis; overflow:hidden; white-space:nowrap;">${evt.location_raw || ''}</div>
        </div>
        <span class="type-tag" style="background:${typeColor}; font-size:9px; padding:2px 5px; flex-shrink:0;">${evt.type}</span>
      `;
      item.addEventListener('click', () => selectEvent(evt.id));
      eventsQuickListEl.appendChild(item);
    });
  }

  // Render Timeline Bars — uses canonical events for display; shows per-segment events
  // when route-scoped (one bar per impacted segment for granular view).
  function renderTimelineBars() {
    timelineBarsContainer.innerHTML = '';
    const nowMs = Date.now();
    const totalDurationMs = 48 * 60 * 60 * 1000;
    const windowStartMs = nowMs - 24 * 60 * 60 * 1000;

    let displayEvents;
    if (timelineScopeMode === 'route' && routeImpactedSegmentIds.size > 0) {
      // Route-scoped: show each impacted segment as its own bar
      displayEvents = eventsData.filter(e =>
        routeImpactedSegmentIds.has(e.segment_id) || routeImpactedSegmentIds.has(e.id)
      );
    } else {
      // All mode: use deduplicated canonical events
      displayEvents = canonicalEventsData;
    }

    displayEvents.forEach((evt, index) => {
      const bar = document.createElement('div');
      const typeKey = (evt.type || '').toLowerCase();
      const color = EVENT_COLORS[evt.type] || '#3b82f6';
      bar.className = `timeline-bar ${typeKey}`;
      // Explicit border color for differentiability between adjacent same-type bars
      bar.style.boxShadow = `0 0 0 1.5px ${color}`;

      const sinceMs = evt.since ? new Date(evt.since).getTime() : nowMs - 3600000;
      const expiresMs = evt.estimated_end
        ? new Date(evt.estimated_end).getTime()
        : (nowMs + 8 * 60 * 60 * 1000);

      const leftPct  = Math.max(0, Math.min(100, ((sinceMs - windowStartMs) / totalDurationMs) * 100));
      const widthPct = Math.max(2, Math.min(100 - leftPct, ((expiresMs - sinceMs) / totalDurationMs) * 100));
      const topPx    = 8 + (index * 12) % 40;
      const barOpacity = _eventOpacity(evt);

      bar.style.left    = `${leftPct}%`;
      bar.style.width   = `${widthPct}%`;
      bar.style.top     = `${topPx}px`;
      bar.style.opacity = barOpacity;
      bar.title = `${evt.title || evt.id} (${evt.type})\nSince: ${evt.since || '?'}`;
      if (evt.is_future_warning) {
        bar.style.borderTop = '2px solid #f59e0b';
      }

      bar.addEventListener('click', () => selectEvent(evt.id));
      timelineBarsContainer.appendChild(bar);
    });
  }

  // Select Event → Right Pane Inspector
  function selectEvent(eventId) {
    selectedEventId = eventId;
    const evt = canonicalEventsData.find(e => e.id === eventId)
             || eventsData.find(e => e.id === eventId)
             || canonicalEventsData[0];
    if (!evt) return;

    renderQuickEventsList();

    emptyStateEl.style.display = 'none';
    eventCardDetailEl.style.display = 'flex';

    const typeColor = EVENT_COLORS[evt.type] || '#3b82f6';
    cardTypeTag.style.backgroundColor = typeColor;
    cardTypeTag.textContent = evt.type;
    cardId.textContent = evt.id;
    cardTitle.textContent = evt.title || `${evt.type} Event`;
    cardLocation.textContent = evt.location_raw || '—';
    cardSegment.textContent = evt.segment_id || evt.id;
    cardSince.textContent = formatNepaliTime(evt.since) || '—';
    cardExpires.textContent = formatNepaliTime(evt.expires_in || evt.estimated_end) || 'UNKNOWN (Needs Recheck)';
    const cardNextTrigger = document.getElementById('card-next-trigger');
    if (cardNextTrigger) {
      cardNextTrigger.textContent = formatNepaliTime(evt.next_update_trigger) || 'In 2h 00m (Gemma Audit)';
    }
    cardConfidence.textContent = (evt.confidence != null ? evt.confidence : 0.85).toFixed(2);
    cardSource.textContent = evt.source || evt.source_type || 'Scraped Feed';

    if (evt.reverify) {
      cardReverifyBox.style.display = 'flex';
      revAction.textContent = evt.reverify.action || 'CONTACT';
      revTarget.textContent = evt.reverify.target || 'Local Authorities';
      revReason.textContent = evt.reverify.reason || 'No update received in past 8h';
    } else {
      cardReverifyBox.style.display = 'none';
    }

    if (map) {
      const relatedEvents = canonicalEventsData.filter(e =>
        e.source_hash === evt.source_hash ||
        e.location_raw === evt.location_raw ||
        e.id === evt.id
      );

      const boundsPoints = [];
      relatedEvents.forEach(e => {
        if (e.geometry && e.geometry.length >= 2) {
          e.geometry.forEach(pt => boundsPoints.push(pt));
        } else {
          const lat = (e.lat_override != null) ? e.lat_override : e.lat;
          const lon = (e.lon_override != null) ? e.lon_override : e.lon;
          if (lat != null && lon != null) boundsPoints.push([lat, lon]);
        }
      });

      if (boundsPoints.length >= 2) {
        try {
          const b = L.latLngBounds(boundsPoints);
          if (b.isValid()) {
            map.fitBounds(b, { padding: [80, 80], maxZoom: 13, animate: true });
          }
        } catch (err) {
          console.warn('selectEvent fitBounds error:', err);
        }
      } else {
        const lat = (evt.lat_override != null) ? evt.lat_override : ((evt.lat != null) ? evt.lat : 27.72);
        const lon = (evt.lon_override != null) ? evt.lon_override : ((evt.lon != null) ? evt.lon : 85.32);
        map.setView([lat, lon], 13, { animate: true });
      }
    }
  }

  // ── Clear Route — resets map to public events view ───────────────────────────
  function clearRoute() {
    routeData = null;
    routeLayerGroup.clearLayers();
    routeImpactedSegmentIds.clear();
    routeBanner.style.display = 'none';
    setTimelineScope('all');
    renderEventsOnMap();
    if (btnClearRoute) btnClearRoute.style.display = 'none';
    if (btnRoute) btnRoute.textContent = 'FIND FEASIBLE ROUTE';
  }

  // ── Route Form Submit ─────────────────────────────────────────────────────────
  // Uses Google Maps Directions API (via backend) to get the route.
  // Decodes the returned encoded polyline and draws the full route path on the map.
  async function handleRouteSubmit(e) {
    if (e) e.preventDefault();
    const source = routeSourceInput.value.trim();
    const dest   = routeDestInput.value.trim();
    if (!source || !dest) return;

    if (btnRoute) { btnRoute.disabled = true; btnRoute.textContent = '⏳ ROUTING...'; }

    try {
      routeData = await fetchApiOrMock(
        `/api/route?source=${encodeURIComponent(source)}&destination=${encodeURIComponent(dest)}`,
        'data/mock_route.json'
      );

      routeImpactedSegmentIds.clear();
      if (routeData && routeData.segments) {
        routeData.segments.forEach(seg => {
          if (seg.status === 'IMPACTED') {
            routeImpactedSegmentIds.add(seg.segment_id);
            if (seg.event && seg.event.id) routeImpactedSegmentIds.add(seg.event.id);
          }
        });
      }

      renderRouteOnMap();

      if (routeImpactedSegmentIds.size > 0) {
        setTimelineScope('route');
      } else {
        setTimelineScope('all');
      }

      // Show clear route button
      if (btnClearRoute) btnClearRoute.style.display = 'inline-flex';
    } finally {
      if (btnRoute) { btnRoute.disabled = false; btnRoute.textContent = 'FIND FEASIBLE ROUTE'; }
    }
  }

  // ── Render route on map ───────────────────────────────────────────────────────
  // 1. Draws the smooth, continuous Google Maps driving polyline as the main route line.
  // 2. Uses vibrant glowing #ef4444 (red) for impacted routes, #10b981 (green) for clear.
  // 3. Fits map viewport to exact driving route bounds.
  function renderRouteOnMap() {
    if (!routeData) return;

    routeLayerGroup.clearLayers();

    let impactedCount = 0;
    const impactedDetails = [];
    let fullPath = [];

    // Count impacted segments
    if (routeData.segments) {
      routeData.segments.forEach(seg => {
        if (seg.status === 'IMPACTED') {
          impactedCount++;
          impactedDetails.push(`${seg.segment_id}${seg.event ? ` (${seg.event.type})` : ''}`);
        }
      });
    }

    // Render continuous, smooth driving polyline following actual highway curves
    if (routeData.polyline) {
      fullPath = parseRoutePolyline(routeData.polyline);
      if (fullPath.length > 1) {
        const isImpacted = impactedCount > 0;

        // Dark casing line
        const casing = L.polyline(fullPath, {
          color: '#000000',
          weight: 14,
          opacity: 0.8,
          interactive: false
        });
        routeLayerGroup.addLayer(casing);

        // Vibrant main driving route line
        const mainLine = L.polyline(fullPath, {
          color:     isImpacted ? '#ef4444' : '#10b981',
          weight:    8,
          opacity:   0.95,
          dashArray: isImpacted ? '12, 6' : null,
          interactive: true
        });
        mainLine.bindTooltip(
          `<b>${routeData.source || 'Source'} → ${routeData.destination || 'Destination'}</b><br>Status: <b>${isImpacted ? impactedCount + ' Impacted Segment(s)' : 'CLEAR'}</b>`,
          { direction: 'top' }
        );
        routeLayerGroup.addLayer(mainLine);
      }
    }

    // Fit map to route bounds with comfortable 60px padding
    if (fullPath.length > 1) {
      map.fitBounds(L.latLngBounds(fullPath), { padding: [60, 60], maxZoom: 12 });
    }

    // Update banner
    routeBanner.style.display = 'flex';
    routeBannerTitle.textContent = `${routeData.source || 'Source'} → ${routeData.destination || 'Destination'}`;
    if (impactedCount > 0) {
      routeBannerStatus.style.color = '#ef4444';
      routeBannerStatus.textContent = `${impactedCount} Segment(s) Impacted [${impactedDetails.join(', ')}]`;
    } else {
      routeBannerStatus.style.color = '#10b981';
      routeBannerStatus.textContent = 'CLEAR — No Active Closure Constraints';
    }
  }

  // Timeline Scope
  function setTimelineScope(mode) {
    timelineScopeMode = mode;
    btnScopeAll.classList.toggle('active', mode === 'all');
    btnScopeRoute.classList.toggle('active', mode === 'route');
    timelineHeaderTitle.textContent = (mode === 'route' && routeData)
      ? `TIMELINE SCRUBBER — ROUTE SCOPED (${routeData.source} → ${routeData.destination})`
      : 'TIMELINE SCRUBBER (Past 24h → Next 24h)';
    renderTimelineBars();
  }

  // ── Single Simulation ─────────────────────────────────────────────────────────
  async function handleSimulate() {
    btnSimulate.disabled = true;
    btnSimulate.textContent = '⏳ RUNNING...';
    simOutputContainer.style.display = 'block';

    const progress = startPipelineProgress();

    const testPayload = {
      text: 'मuglin–Narayanghat road section near 15 Kilo blocked by heavy landslide since 5:00 AM, DoR clearing operations underway.'
    };

    try {
      let simResult;
      if (isBackendLive) {
        const res = await fetch('/api/simulate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(testPayload)
        });
        simResult = await res.json();
      } else {
        // Fake delay matching stage timings so progress looks real
        await new Promise(r => setTimeout(r, 3800));
        simResult = {
          raw_text: testPayload.text,
          event: { type: 'LANDSLIDE', location_raw: 'Muglin-Narayanghat road near 15 Kilo', confidence: 0.81, is_negation: false }
        };
      }

      progress.complete(true);
      simSummaryTitleEl.textContent = 'Single Text Extraction Result:';
      simRawTextEl.textContent = simResult.raw_text || testPayload.text;

      const bannerEl = document.getElementById('safeguard-alert-banner');
      const catTagEl = document.getElementById('safeguard-cat-tag');
      const bodyEl   = document.getElementById('safeguard-alert-body');

      if (simResult.filtered || simResult.verdict === 'REJECT') {
        if (bannerEl) bannerEl.style.display = 'block';
        if (catTagEl) catTagEl.textContent = simResult.category || 'MISLEADING_SPAM';
        if (bodyEl)   bodyEl.textContent = simResult.note || simResult.filter_reason || 'Intercepted misleading or invalid input before Gemma extraction.';
        simTypeBadgeEl.textContent = 'INTERCEPTED';
        simTypeBadgeEl.className = 'sim-result-badge type-tag';
        simTypeBadgeEl.style.backgroundColor = '#ef4444';
        simConfEl.textContent = 'Conf: 0.00';
      } else {
        if (bannerEl) bannerEl.style.display = 'none';
        const evt = simResult.event || {};
        simTypeBadgeEl.textContent = evt.type || 'LANDSLIDE';
        simTypeBadgeEl.className = `sim-result-badge type-tag ${(evt.type || 'landslide').toLowerCase()}`;
        simConfEl.textContent = `Conf: ${(evt.confidence || 0.81).toFixed(2)}`;
      }

      // Refresh events so map / timeline / right pane reflect the new event
      await loadEvents();
      if (eventsData.length > 0) selectEvent(eventsData[0].id);

    } catch (err) {
      progress.complete(false);
      simRawTextEl.textContent = `Error in pipeline simulation: ${err.message}`;
      const card = document.getElementById('sim-output-card');
      if (card) card.style.display = 'flex';
    } finally {
      btnSimulate.disabled = false;
      btnSimulate.textContent = '⚡ SINGLE';
    }
  }

  // ── Batch Simulation ──────────────────────────────────────────────────────────
  async function handleSimulateBatch() {
    btnSimulateBatch.disabled = true;
    btnSimulateBatch.textContent = '⏳ BATCH RUN...';
    simOutputContainer.style.display = 'block';

    const progress = startPipelineProgress();

    try {
      let batchRes;
      if (isBackendLive) {
        const res = await fetch('/api/simulate?mode=batch', { method: 'POST' });
        batchRes = await res.json();
      } else {
        await new Promise(r => setTimeout(r, 4500));
        batchRes = {
          samples_sent: 5,
          positive_events: 3,
          sample_positive_event: {
            raw_text: 'सावधान! नारायणगढ–बुटवल सडकखण्डको मर्स्याङ्दी नजिक ठूलो पहिरो गएको छ।',
            event: { type: 'LANDSLIDE', confidence: 0.95 }
          }
        };
      }

      progress.complete(true);

      const sent      = batchRes.samples_sent || 5;
      const pos       = batchRes.positive_events || 3;
      const sampleEvt = (batchRes.sample_positive_event || {}).event || { type: 'LANDSLIDE', confidence: 0.95 };
      const sampleTxt = (batchRes.sample_positive_event || {}).raw_text || '—';

      simSummaryTitleEl.textContent = `Batch Output: ${sent} samples · ${pos} positive`;
      simRawTextEl.textContent = `Sample: "${sampleTxt}"`;
      simTypeBadgeEl.textContent = sampleEvt.type || 'LANDSLIDE';
      simTypeBadgeEl.className = `sim-result-badge type-tag ${(sampleEvt.type || 'landslide').toLowerCase()}`;
      simConfEl.textContent = `Conf: ${(sampleEvt.confidence || 0.95).toFixed(2)}`;

      await loadEvents();
      if (eventsData.length > 0) selectEvent(eventsData[0].id);

    } catch (err) {
      progress.complete(false);
      simRawTextEl.textContent = `Batch simulation failed: ${err.message}`;
      const card = document.getElementById('sim-output-card');
      if (card) card.style.display = 'flex';
    } finally {
      btnSimulateBatch.disabled = false;
      btnSimulateBatch.textContent = '🚀 BATCH (5)';
    }
  }

  // ── SMS Free-Text Submit ──────────────────────────────────────────────────────
  async function handleSmsSubmit() {
    const text = smsTextEl.value.trim();
    if (!text) return;

    btnSmsSubmit.disabled = true;
    btnSmsSubmit.textContent = '⏳ EXTRACTING SMS...';
    simOutputContainer.style.display = 'block';

    const progress = startPipelineProgress();

    try {
      let simResult;
      if (isBackendLive) {
        const res = await fetch('/api/simulate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text, source_type: 'SMS' })
        });
        simResult = await res.json();
      } else {
        await new Promise(r => setTimeout(r, 3200));
        const lower = text.toLowerCase();
        let guessedType = 'LANDSLIDE';
        if (lower.includes('flood') || lower.includes('बाढी')) guessedType = 'FLOOD';
        else if (lower.includes('rain') || lower.includes('वर्षा')) guessedType = 'HEAVY_RAIN';
        else if (lower.includes('curfew') || lower.includes('कर्फ्यु')) guessedType = 'CURFEW';
        else if (lower.includes('accident') || lower.includes('दुर्घटना')) guessedType = 'ACCIDENT';
        simResult = { raw_text: text, event: { type: guessedType, location_raw: text, confidence: 0.88 } };
      }

      progress.complete(true);
      simRawTextEl.textContent = simResult.raw_text || text;

      const bannerEl = document.getElementById('safeguard-alert-banner');
      const catTagEl = document.getElementById('safeguard-cat-tag');
      const bodyEl   = document.getElementById('safeguard-alert-body');

      if (simResult.filtered || simResult.verdict === 'REJECT') {
        if (bannerEl) bannerEl.style.display = 'block';
        if (catTagEl) catTagEl.textContent = simResult.category || 'MISLEADING_SPAM';
        if (bodyEl)   bodyEl.textContent = simResult.note || simResult.filter_reason || 'Intercepted misleading or invalid SMS before extraction.';
        simTypeBadgeEl.textContent = 'BLOCKED SMS';
        simTypeBadgeEl.className = 'sim-result-badge type-tag';
        simTypeBadgeEl.style.backgroundColor = '#ef4444';
        simConfEl.textContent = 'Conf: 0.00';
      } else {
        if (bannerEl) bannerEl.style.display = 'none';
        const evt = simResult.event || {};
        if (evt.type) {
          simTypeBadgeEl.textContent = evt.type;
          simTypeBadgeEl.className = `sim-result-badge type-tag ${evt.type.toLowerCase()}`;
          simConfEl.textContent = `Conf: ${(evt.confidence || 0.88).toFixed(2)}`;
        } else {
          simTypeBadgeEl.textContent = 'NO EVENT';
          simTypeBadgeEl.className = 'sim-result-badge type-tag';
          simTypeBadgeEl.style.backgroundColor = 'var(--text-muted)';
          simConfEl.textContent = 'Conf: 0.00';
        }
      }
      simSummaryTitleEl.textContent = 'Live SMS Ingestion Output:';

      await loadEvents();
      if (eventsData.length > 0) selectEvent(eventsData[0].id);

    } catch (err) {
      progress.complete(false);
      simRawTextEl.textContent = `SMS extraction failed: ${err.message}`;
      const card = document.getElementById('sim-output-card');
      if (card) card.style.display = 'flex';
    } finally {
      btnSmsSubmit.disabled = false;
      btnSmsSubmit.textContent = '💬 TEST SMS TEXT LIVE';
    }
  }

  // ── API LIVE Badge — Debug Modal ──────────────────────────────────────────────
  async function handleApiLiveClick() {
    debugModal.classList.add('active');
    debugJsonCode.textContent = 'Pinging GET /api/route?source=Kathmandu&destination=Butwal...';
    try {
      const data = await fetchApiOrMock(
        '/api/route?source=Kathmandu&destination=Butwal',
        'data/mock_route.json'
      );
      debugJsonCode.textContent = JSON.stringify(data, null, 2);
    } catch (err) {
      debugJsonCode.textContent = JSON.stringify({ error: err.message }, null, 2);
    }
  }

  // Hard Reset Handler — Resets MVP data to baseline 3 events
  async function handleHardReset() {
    const btnHeader = document.getElementById('btn-hard-reset');
    const btnSmall  = document.getElementById('btn-reset-small');
    if (btnHeader) { btnHeader.disabled = true; btnHeader.textContent = '⏳ RESETTING...'; }
    if (btnSmall)  { btnSmall.disabled  = true; btnSmall.textContent  = '⏳...'; }

    try {
      if (isBackendLive) {
        await fetch('/api/events/reset', { method: 'POST' });
      }
      clearRoute();
      selectedEventId = null;
      if (eventCardDetailEl) eventCardDetailEl.style.display = 'none';
      if (emptyStateEl) emptyStateEl.style.display = 'flex';
      setTimelineScope('all');
      await loadEvents();
      if (canonicalEventsData.length > 0) {
        selectEvent(canonicalEventsData[0].id);
      }
    } catch (err) {
      alert(`Hard reset failed: ${err.message}`);
    } finally {
      if (btnHeader) { btnHeader.disabled = false; btnHeader.textContent = '🔄 HARD RESET'; }
      if (btnSmall)  { btnSmall.disabled  = false; btnSmall.textContent  = '🔄 RESET'; }
    }
  }

  // ── Event Listeners ───────────────────────────────────────────────────────────
  function setupEventListeners() {
    routeForm.addEventListener('submit', handleRouteSubmit);
    if (btnClearRoute) btnClearRoute.addEventListener('click', clearRoute);
    btnSimulate.addEventListener('click', handleSimulate);
    btnSimulateBatch.addEventListener('click', handleSimulateBatch);
    btnSmsSubmit.addEventListener('click', handleSmsSubmit);
    apiLiveBtn.addEventListener('click', handleApiLiveClick);

    const btnHardReset = document.getElementById('btn-hard-reset');
    if (btnHardReset) btnHardReset.addEventListener('click', handleHardReset);
    const btnResetSmall = document.getElementById('btn-reset-small');
    if (btnResetSmall) btnResetSmall.addEventListener('click', handleHardReset);

    btnScopeAll.addEventListener('click', () => setTimelineScope('all'));
    btnScopeRoute.addEventListener('click', () => setTimelineScope('route'));

    modalCloseBtn.addEventListener('click', () => debugModal.classList.remove('active'));
    debugModal.addEventListener('click', e => {
      if (e.target === debugModal) debugModal.classList.remove('active');
    });

    // Delete Event Button Handler
    const btnDeleteEvent = document.getElementById('btn-delete-event');
    if (btnDeleteEvent) {
      btnDeleteEvent.addEventListener('click', async () => {
        const idToDelete = selectedEventId;
        if (!idToDelete) return;

        const targetEvt = canonicalEventsData.find(e => e.id === idToDelete || e.segment_id === idToDelete)
                       || eventsData.find(e => e.id === idToDelete || e.segment_id === idToDelete);

        btnDeleteEvent.disabled = true;
        btnDeleteEvent.textContent = '⏳ DELETING...';
        try {
          if (isBackendLive) {
            await fetch(`/api/events/${encodeURIComponent(idToDelete)}`, {
              method: 'DELETE'
            });
          }
          const hash = targetEvt ? targetEvt.source_hash : null;
          const loc  = targetEvt ? targetEvt.location_raw : null;

          eventsData = eventsData.filter(e => 
            e.id !== idToDelete && e.segment_id !== idToDelete && 
            (!hash || e.source_hash !== hash) && (!loc || e.location_raw !== loc)
          );
          canonicalEventsData = canonicalEventsData.filter(e => 
            e.id !== idToDelete && e.segment_id !== idToDelete && 
            (!hash || e.source_hash !== hash) && (!loc || e.location_raw !== loc)
          );

          if (eventCardDetailEl) eventCardDetailEl.style.display = 'none';
          if (emptyStateEl) emptyStateEl.style.display = 'flex';
          selectedEventId = null;
          await loadEvents();
        } catch (err) {
          alert(`Failed to delete event: ${err.message}`);
        } finally {
          if (btnDeleteEvent) {
            btnDeleteEvent.disabled = false;
            btnDeleteEvent.textContent = '🗑️ RESOLVE / DELETE THIS EVENT';
          }
        }
      });
    }
  }

  document.addEventListener('DOMContentLoaded', initApp);

})();
