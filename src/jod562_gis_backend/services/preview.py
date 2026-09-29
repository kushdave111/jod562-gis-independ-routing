def render_map_preview_html() -> str:
    """Generate a high-performance, enterprise-grade Map Studio Console UI."""
    return """<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>JOD562 GIS Platform | Map API Inspector</title>
  <meta name="description" content="Enterprise GIS Map Studio & API Console for high-performance vector tiles." />
  <link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🗺️</text></svg>" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet" />
  <link href="https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css" rel="stylesheet" />
  <style>
    :root {
      --bg-canvas: #090d16;
      --nav-bg: rgba(11, 15, 25, 0.92);
      --sidebar-bg: rgba(15, 23, 42, 0.94);
      --card-bg: rgba(30, 41, 59, 0.6);
      --card-hover: rgba(30, 41, 59, 0.85);
      --border: rgba(255, 255, 255, 0.08);
      --border-strong: rgba(255, 255, 255, 0.16);
      --border-focus: #38bdf8;
      --text-primary: #f8fafc;
      --text-secondary: #94a3b8;
      --text-muted: #64748b;
      --accent: #38bdf8;
      --accent-hover: #0284c7;
      --accent-bg: rgba(56, 189, 248, 0.12);
      --accent-border: rgba(56, 189, 248, 0.3);
      --success: #10b981;
      --success-bg: rgba(16, 185, 129, 0.15);
      --success-border: rgba(16, 185, 129, 0.3);
      --warn: #f59e0b;
      --warn-bg: rgba(245, 158, 11, 0.15);
      --warn-border: rgba(245, 158, 11, 0.3);
      --hud-bg: rgba(11, 15, 25, 0.85);
      --code-bg: #050811;
      --shadow: 0 20px 40px -15px rgba(0, 0, 0, 0.65);
    }

    [data-theme="light"] {
      --bg-canvas: #e2e8f0;
      --nav-bg: rgba(255, 255, 255, 0.95);
      --sidebar-bg: rgba(255, 255, 255, 0.97);
      --card-bg: rgba(241, 245, 249, 0.9);
      --card-hover: #ffffff;
      --border: rgba(15, 23, 42, 0.08);
      --border-strong: rgba(15, 23, 42, 0.18);
      --border-focus: #0284c7;
      --text-primary: #0f172a;
      --text-secondary: #475569;
      --text-muted: #94a3b8;
      --accent: #0284c7;
      --accent-hover: #0369a1;
      --accent-bg: rgba(2, 132, 199, 0.08);
      --accent-border: rgba(2, 132, 199, 0.3);
      --success: #059669;
      --success-bg: rgba(5, 150, 105, 0.12);
      --success-border: rgba(5, 150, 105, 0.25);
      --warn: #d97706;
      --warn-bg: rgba(217, 119, 6, 0.12);
      --warn-border: rgba(217, 119, 6, 0.25);
      --hud-bg: rgba(255, 255, 255, 0.9);
      --code-bg: #f8fafc;
      --shadow: 0 20px 40px -15px rgba(15, 23, 42, 0.15);
    }

    * {
      box-sizing: border-box;
      margin: 0;
      padding: 0;
    }

    body {
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
      background: var(--bg-canvas);
      color: var(--text-primary);
      overflow: hidden;
      height: 100vh;
      width: 100vw;
      display: flex;
      flex-direction: column;
    }

    /* Top App Navigation Bar */
    #top-nav {
      height: 52px;
      width: 100vw;
      background: var(--nav-bg);
      backdrop-filter: blur(14px);
      -webkit-backdrop-filter: blur(14px);
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 16px;
      z-index: 20;
      flex-shrink: 0;
    }

    .nav-left {
      display: flex;
      align-items: center;
      gap: 12px;
    }

    .brand-mark {
      display: flex;
      align-items: center;
      gap: 10px;
      cursor: pointer;
    }

    .logo-cube {
      width: 30px;
      height: 30px;
      border-radius: 7px;
      background: linear-gradient(135deg, #0284c7 0%, #4f46e5 100%);
      display: flex;
      align-items: center;
      justify-content: center;
      color: #ffffff;
      font-weight: 700;
      font-size: 13px;
      letter-spacing: -0.02em;
      box-shadow: 0 2px 8px rgba(2, 132, 199, 0.35);
    }

    .brand-title {
      font-size: 14px;
      font-weight: 700;
      letter-spacing: -0.02em;
      color: var(--text-primary);
      display: flex;
      align-items: center;
      gap: 8px;
    }

    .badge-env {
      font-size: 10px;
      font-weight: 600;
      text-transform: uppercase;
      padding: 2px 7px;
      border-radius: 12px;
      background: var(--accent-bg);
      color: var(--accent);
      border: 1px solid var(--accent-border);
      letter-spacing: 0.04em;
    }

    .nav-right {
      display: flex;
      align-items: center;
      gap: 10px;
    }

    .status-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border-radius: 20px;
      font-size: 11px;
      font-weight: 600;
      font-family: 'JetBrains Mono', monospace;
      letter-spacing: -0.01em;
      transition: all 0.2s ease;
    }

    .status-pill.clean {
      background: var(--success-bg);
      color: var(--success);
      border: 1px solid var(--success-border);
    }

    .status-pill.watermarked {
      background: var(--warn-bg);
      color: var(--warn);
      border: 1px solid var(--warn-border);
    }

    .status-pill.format-badge {
      background: var(--accent-bg);
      color: var(--accent);
      border: 1px solid var(--accent-border);
    }

    .status-dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: currentColor;
    }

    .status-dot.pulse {
      animation: pulse-animation 2s infinite ease-in-out;
    }

    @keyframes pulse-animation {
      0%, 100% { transform: scale(1); opacity: 1; }
      50% { transform: scale(1.4); opacity: 0.5; }
    }

    .icon-btn {
      width: 34px;
      height: 34px;
      border-radius: 8px;
      background: var(--card-bg);
      border: 1px solid var(--border);
      color: var(--text-primary);
      display: flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      font-size: 15px;
      transition: all 0.15s ease;
    }

    .icon-btn:hover {
      background: var(--card-hover);
      border-color: var(--border-strong);
      color: var(--accent);
      transform: translateY(-1px);
    }

    .action-btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 6px 12px;
      border-radius: 8px;
      font-size: 12px;
      font-weight: 600;
      background: var(--card-bg);
      border: 1px solid var(--border);
      color: var(--text-primary);
      cursor: pointer;
      transition: all 0.15s ease;
    }

    .action-btn:hover {
      background: var(--card-hover);
      border-color: var(--accent-border);
      color: var(--accent);
    }

    /* Main Workspace Layout */
    #workspace {
      position: relative;
      flex: 1;
      width: 100vw;
      overflow: hidden;
    }

    #map {
      width: 100%;
      height: 100%;
      position: absolute;
      top: 0;
      left: 0;
    }

    /* Studio Sidebar */
    #sidebar {
      position: absolute;
      top: 14px;
      left: 14px;
      bottom: 14px;
      width: 380px;
      max-width: calc(100vw - 28px);
      background: var(--sidebar-bg);
      backdrop-filter: blur(18px);
      -webkit-backdrop-filter: blur(18px);
      border: 1px solid var(--border);
      border-radius: 14px;
      box-shadow: var(--shadow);
      z-index: 10;
      display: flex;
      flex-direction: column;
      transition: transform 0.25s cubic-bezier(0.16, 1, 0.3, 1), opacity 0.25s ease;
      overflow: hidden;
    }

    #sidebar.collapsed {
      transform: translateX(-410px);
      opacity: 0;
      pointer-events: none;
    }

    /* Sidebar Floating Toggle (when collapsed) */
    #sidebar-fab {
      position: absolute;
      top: 18px;
      left: 18px;
      z-index: 15;
      padding: 8px 14px;
      border-radius: 24px;
      background: var(--sidebar-bg);
      backdrop-filter: blur(14px);
      -webkit-backdrop-filter: blur(14px);
      border: 1px solid var(--border);
      color: var(--text-primary);
      font-size: 12px;
      font-weight: 600;
      box-shadow: var(--shadow);
      display: none;
      align-items: center;
      gap: 6px;
      cursor: pointer;
      transition: all 0.15s ease;
    }

    #sidebar-fab:hover {
      border-color: var(--accent);
      color: var(--accent);
      transform: translateY(-1px);
    }

    /* Sidebar Header & Tab Bar */
    .sidebar-header {
      padding: 14px 16px 10px;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
    }

    .sidebar-title {
      font-size: 13px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--text-secondary);
    }

    .tabs-bar {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      background: rgba(0, 0, 0, 0.12);
      border-bottom: 1px solid var(--border);
      padding: 4px 8px;
      gap: 4px;
    }

    [data-theme="light"] .tabs-bar {
      background: rgba(0, 0, 0, 0.03);
    }

    .tab-btn {
      padding: 7px 4px;
      border: none;
      background: transparent;
      color: var(--text-secondary);
      font-size: 11px;
      font-weight: 600;
      border-radius: 6px;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 3px;
      transition: all 0.15s ease;
    }

    .tab-btn svg {
      width: 15px;
      height: 15px;
      opacity: 0.7;
    }

    .tab-btn:hover {
      color: var(--text-primary);
      background: var(--card-bg);
    }

    .tab-btn.active {
      background: var(--card-bg);
      color: var(--accent);
      box-shadow: 0 1px 3px rgba(0, 0, 0, 0.2);
    }

    .tab-btn.active svg {
      opacity: 1;
    }

    /* Tab Content Panes */
    .tab-content {
      flex: 1;
      overflow-y: auto;
      padding: 16px;
      display: none;
      flex-direction: column;
      gap: 16px;
    }

    .tab-content.active {
      display: flex;
    }

    /* Form & Control Elements */
    .section-title {
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--text-muted);
      margin-bottom: 4px;
    }

    .control-card {
      background: var(--card-bg);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px;
      display: flex;
      flex-direction: column;
      gap: 10px;
      transition: border-color 0.15s ease;
    }

    .control-card:hover {
      border-color: var(--border-strong);
    }

    .segmented-control {
      display: grid;
      grid-template-columns: 1fr 1fr;
      background: rgba(0, 0, 0, 0.2);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 3px;
      gap: 3px;
    }

    [data-theme="light"] .segmented-control {
      background: rgba(0, 0, 0, 0.05);
    }

    .segmented-control button {
      padding: 6px 10px;
      border: none;
      background: transparent;
      color: var(--text-secondary);
      font-size: 12px;
      font-weight: 600;
      border-radius: 6px;
      cursor: pointer;
      transition: all 0.15s ease;
    }

    .segmented-control button.active {
      background: var(--accent);
      color: #ffffff;
      box-shadow: 0 2px 6px rgba(2, 132, 199, 0.4);
    }

    .input-field, .select-field {
      width: 100%;
      background: rgba(0, 0, 0, 0.2);
      border: 1px solid var(--border);
      border-radius: 8px;
      color: var(--text-primary);
      font-family: inherit;
      font-size: 12px;
      padding: 8px 10px;
      outline: none;
      transition: border-color 0.15s ease, box-shadow 0.15s ease;
    }

    [data-theme="light"] .input-field,
    [data-theme="light"] .select-field {
      background: #ffffff;
    }

    .input-field:focus, .select-field:focus {
      border-color: var(--border-focus);
      box-shadow: 0 0 0 2px var(--accent-bg);
    }

    .toggle-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }

    .toggle-switch {
      position: relative;
      display: inline-block;
      width: 42px;
      height: 22px;
      flex-shrink: 0;
    }

    .toggle-switch input {
      opacity: 0;
      width: 0;
      height: 0;
    }

    .slider {
      position: absolute;
      cursor: pointer;
      top: 0; left: 0; right: 0; bottom: 0;
      background-color: var(--border-strong);
      transition: .2s;
      border-radius: 22px;
    }

    .slider:before {
      position: absolute;
      content: "";
      height: 16px;
      width: 16px;
      left: 3px;
      bottom: 3px;
      background-color: #ffffff;
      transition: .2s;
      border-radius: 50%;
      box-shadow: 0 1px 3px rgba(0, 0, 0, 0.4);
    }

    input:checked + .slider {
      background-color: var(--accent);
    }

    input:checked + .slider:before {
      transform: translateX(20px);
    }

    .chip-row {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }

    .chip-btn {
      background: var(--card-bg);
      border: 1px solid var(--border);
      color: var(--text-secondary);
      padding: 4px 9px;
      border-radius: 6px;
      font-size: 11px;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s ease;
    }

    .chip-btn:hover {
      border-color: var(--border-strong);
      color: var(--text-primary);
      background: var(--card-hover);
    }

    .chip-btn.active {
      background: var(--accent-bg);
      border-color: var(--accent);
      color: var(--accent);
      font-weight: 600;
    }

    /* Code Snippet Box */
    .code-container {
      background: var(--code-bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      overflow: hidden;
      font-family: 'JetBrains Mono', monospace;
      font-size: 11px;
    }

    .code-header {
      padding: 6px 10px;
      background: rgba(255, 255, 255, 0.03);
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      color: var(--text-muted);
      font-size: 10px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }

    .code-body {
      padding: 10px;
      overflow-x: auto;
      white-space: pre-wrap;
      word-break: break-all;
      color: var(--text-primary);
      max-height: 180px;
      line-height: 1.5;
    }

    .copy-btn {
      background: transparent;
      border: none;
      color: var(--text-secondary);
      cursor: pointer;
      display: flex;
      align-items: center;
      gap: 4px;
      font-size: 10px;
      padding: 2px 6px;
      border-radius: 4px;
      transition: all 0.15s;
    }

    .copy-btn:hover {
      color: var(--accent);
      background: var(--accent-bg);
    }

    /* Live HUD Panels */
    #hud-dock {
      position: absolute;
      bottom: 16px;
      right: 16px;
      display: flex;
      flex-direction: column;
      align-items: flex-end;
      gap: 8px;
      z-index: 10;
      pointer-events: none;
    }

    .hud-card {
      pointer-events: auto;
      background: var(--hud-bg);
      backdrop-filter: blur(14px);
      -webkit-backdrop-filter: blur(14px);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 8px 14px;
      display: flex;
      align-items: center;
      gap: 16px;
      font-family: 'JetBrains Mono', monospace;
      font-size: 11px;
      box-shadow: var(--shadow);
    }

    .hud-metric {
      display: flex;
      align-items: center;
      gap: 6px;
    }

    .hud-metric-label {
      color: var(--text-muted);
      font-size: 10px;
      text-transform: uppercase;
      font-family: 'Inter', sans-serif;
      font-weight: 600;
    }

    .hud-metric-val {
      color: var(--accent);
      font-weight: 600;
    }

    #endpoint-hud {
      pointer-events: auto;
      background: var(--hud-bg);
      backdrop-filter: blur(14px);
      -webkit-backdrop-filter: blur(14px);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 8px 12px;
      font-family: 'JetBrains Mono', monospace;
      font-size: 11px;
      color: var(--text-secondary);
      display: flex;
      align-items: center;
      gap: 8px;
      max-width: 600px;
      box-shadow: var(--shadow);
    }

    #endpoint-hud span {
      color: var(--accent);
      font-weight: 500;
      word-break: break-all;
    }

    /* Toast Notification */
    #toast {
      position: fixed;
      bottom: 24px;
      left: 50%;
      transform: translateX(-50%) translateY(100px);
      background: #0f172a;
      color: #ffffff;
      border: 1px solid var(--border-strong);
      padding: 8px 16px;
      border-radius: 20px;
      font-size: 12px;
      font-weight: 600;
      box-shadow: 0 10px 25px rgba(0, 0, 0, 0.4);
      z-index: 100;
      opacity: 0;
      transition: all 0.25s cubic-bezier(0.16, 1, 0.3, 1);
      display: flex;
      align-items: center;
      gap: 6px;
    }

    #toast.show {
      transform: translateX(-50%) translateY(0);
      opacity: 1;
    }
  </style>
</head>
<body>

  <!-- Top Navigation App Bar -->
  <header id="top-nav">
    <div class="nav-left">
      <div class="brand-mark" onclick="toggleSidebar()">
        <div class="logo-cube">GIS</div>
        <div class="brand-title">
          <span>JOD562 Platform</span>
          <span class="badge-env">LOCAL DEV</span>
        </div>
      </div>
    </div>

    <div class="nav-right">
      <div id="badge-mode" class="status-pill format-badge">
        <span class="status-dot"></span>
        <span id="badge-mode-text">VECTOR MVT</span>
      </div>

      <div id="badge-auth" class="status-pill clean">
        <span class="status-dot pulse"></span>
        <span id="badge-auth-text">CLEAN AUTH</span>
      </div>

      <button class="action-btn" onclick="bustCacheAndReload()" title="Force Cache Bust & Reload Tiles">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21.5 2v6h-6M21.34 15.57a10 10 0 1 1-.57-8.38l5.67-5.67"/></svg>
        <span>Reload</span>
      </button>

      <button class="icon-btn" onclick="toggleTheme()" title="Toggle Dark/Light Theme">
        <span id="theme-icon">☀️</span>
      </button>

      <button class="icon-btn" onclick="toggleSidebar()" title="Toggle Studio Sidebar">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
      </button>
    </div>
  </header>

  <!-- Workspace Map Viewport -->
  <main id="workspace">
    <div id="map"></div>

    <!-- Re-open Floating Action Button (shown when sidebar collapsed) -->
    <button id="sidebar-fab" onclick="toggleSidebar()">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="3 4 21 4 14 12 14 19 10 21 10 12 3 4"/></svg>
      <span>Open Console</span>
    </button>

    <!-- Studio Console Sidebar -->
    <aside id="sidebar">
      <div class="sidebar-header">
        <span class="sidebar-title">Tile Diagnostic Console</span>
        <button class="icon-btn" style="width:26px; height:26px;" onclick="toggleSidebar()" title="Collapse Panel">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
        </button>
      </div>

      <!-- Tab Bar -->
      <nav class="tabs-bar">
        <button class="tab-btn active" onclick="switchTab('tab-layers')">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>
          Layers
        </button>
        <button class="tab-btn" onclick="switchTab('tab-access')">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
          Access
        </button>
        <button class="tab-btn" onclick="switchTab('tab-snippets')">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>
          Code
        </button>
        <button class="tab-btn" onclick="switchTab('tab-telemetry')">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
          Telemetry
        </button>
      </nav>

      <!-- TAB 1: Layers & Styling -->
      <section id="tab-layers" class="tab-content active">
        <div class="control-card">
          <div class="section-title">Vector Basemap Engine</div>
          <div style="font-size: 11px; color: var(--text-secondary); line-height: 1.5;">
            Serving high-performance Mapbox Vector Tiles (MVT / Protobuf) rendered with MapLibre GL.
          </div>
        </div>

        <div class="control-card">
          <div class="section-title">Coordinate Bookmarks</div>
          <div class="chip-row">
            <button class="chip-btn" onclick="flyToCity(73.1812, 22.3072, 12)">Vadodara</button>
            <button class="chip-btn" onclick="flyToCity(72.5714, 23.0225, 11)">Ahmedabad</button>
            <button class="chip-btn" onclick="flyToCity(72.8777, 19.0760, 11)">Mumbai</button>
            <button class="chip-btn" onclick="flyToCity(77.2090, 28.6139, 10)">Delhi</button>
            <button class="chip-btn" onclick="flyToCity(77.5946, 12.9716, 11)">Bengaluru</button>
            <button class="chip-btn" onclick="flyToCity(78.9629, 20.5937, 4.5)">All India</button>
          </div>
        </div>
      </section>

      <!-- TAB 2: Access & Keys -->
      <section id="tab-access" class="tab-content">
        <div class="control-card">
          <div class="toggle-row">
            <div>
              <div style="font-size: 13px; font-weight: 600;">API Key Authentication</div>
              <div id="auth-sublabel" style="font-size: 11px; color: var(--text-muted);">Toggle clean vs watermarked tiles</div>
            </div>
            <label class="toggle-switch">
              <input type="checkbox" id="auth-toggle" checked onchange="toggleAuth(this.checked)" />
              <span class="slider"></span>
            </label>
          </div>
        </div>

        <div class="control-card" id="key-section">
          <div class="section-title">Active API Key</div>
          <input type="text" id="api-key-input" class="input-field" value="jod_test_key_1" oninput="updateApiKey(this.value)" placeholder="Enter API Key..." />

          <div style="margin-top: 4px;">
            <div class="section-title" style="font-size: 10px;">Quick Presets</div>
            <div class="chip-row" style="margin-top: 4px;">
              <button class="chip-btn active" onclick="setApiKeyPreset('jod_test_key_1')">jod_test_key_1</button>
              <button class="chip-btn" onclick="setApiKeyPreset('jod_live_test_key_12345')">jod_live_test_key_12345</button>
              <button class="chip-btn" onclick="setApiKeyPreset('invalid_key_xyz')">invalid_key (Test Watermark)</button>
            </div>
          </div>
        </div>

        <div class="control-card" style="background: rgba(56, 189, 248, 0.05); border-color: var(--accent-border);">
          <div style="font-size: 12px; font-weight: 600; color: var(--accent);">Enterprise Watermarking Policy</div>
          <div style="font-size: 11px; color: var(--text-secondary); line-height: 1.5;">
            Unauthenticated or invalid requests degrade gracefully into <strong>API KEY REQUIRED</strong> watermarked tiles. Clean tiles are served instantly upon valid key authentication.
          </div>
        </div>
      </section>

      <!-- TAB 3: Integration Code Snippets -->
      <section id="tab-snippets" class="tab-content">
        <div class="code-container">
          <div class="code-header">
            <span>MapLibre GL JS / Mapbox</span>
            <button class="copy-btn" onclick="copySnippet('snippet-maplibre')">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
              Copy
            </button>
          </div>
          <div class="code-body" id="snippet-maplibre"></div>
        </div>

        <div class="code-container">
          <div class="code-header">
            <span>QGIS Vector Tile Connection URL</span>
            <button class="copy-btn" onclick="copySnippet('snippet-qgis')">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
              Copy
            </button>
          </div>
          <div class="code-body" id="snippet-qgis"></div>
        </div>
      </section>

      <!-- TAB 4: Telemetry & Inspector -->
      <section id="tab-telemetry" class="tab-content">
        <div class="control-card">
          <div class="section-title">Live Response Telemetry</div>
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px; font-family: 'JetBrains Mono', monospace; font-size: 11px;">
            <div style="background: rgba(0,0,0,0.2); padding: 8px; border-radius: 6px;">
              <span style="color: var(--text-muted); font-size: 10px; display: block;">HTTP STATUS</span>
              <span style="color: var(--success); font-weight: 700;">200 OK</span>
            </div>
            <div style="background: rgba(0,0,0,0.2); padding: 8px; border-radius: 6px;">
              <span style="color: var(--text-muted); font-size: 10px; display: block;">CACHE-CONTROL</span>
              <span id="telemetry-cache" style="color: var(--accent); font-weight: 600;">public, max-age</span>
            </div>
            <div style="background: rgba(0,0,0,0.2); padding: 8px; border-radius: 6px;">
              <span style="color: var(--text-muted); font-size: 10px; display: block;">WATERMARKED</span>
              <span id="telemetry-wm" style="color: var(--text-primary); font-weight: 600;">false</span>
            </div>
            <div style="background: rgba(0,0,0,0.2); padding: 8px; border-radius: 6px;">
              <span style="color: var(--text-muted); font-size: 10px; display: block;">ENGINE RESOLVER</span>
              <span style="color: var(--accent); font-weight: 600;">PostGIS / Redis</span>
            </div>
          </div>
        </div>

        <div class="control-card">
          <div class="section-title">API Endpoint Specification</div>
          <div style="font-size: 11px; color: var(--text-secondary); line-height: 1.5;">
            • <strong>Vector (PBF)</strong>: <code>GET /v1/tiles/{z}/{x}/{y}.pbf</code><br/>
            • <strong>Vector (MVT)</strong>: <code>GET /v1/tiles/{z}/{x}/{y}.mvt</code><br/>
            • <strong>Style Spec</strong>: <code>GET /v1/tiles/style.json</code><br/>
            • <strong>TileJSON</strong>: <code>GET /v1/tiles/tilejson.json</code><br/>
            • <strong>Glyphs / Fonts</strong>: <code>GET /v1/tiles/fonts/{fontstack}/{range}.pbf</code>
          </div>
        </div>
      </section>
    </aside>

    <!-- Bottom HUD (Coordinates & Active Endpoint) -->
    <div id="hud-dock">
      <div id="endpoint-hud">
        <span style="color: var(--text-muted); font-size: 10px; text-transform: uppercase;">Endpoint:</span>
        <span id="active-url">/v1/tiles/style.json?api_key=jod_test_key_1</span>
        <button class="copy-btn" onclick="copyCurrentEndpoint()" title="Copy active URL" style="margin-left: auto;">
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
        </button>
      </div>

      <div class="hud-card">
        <div class="hud-metric">
          <span class="hud-metric-label">Zoom</span>
          <span id="hud-zoom" class="hud-metric-val">12.0</span>
        </div>
        <div class="hud-metric">
          <span class="hud-metric-label">Center</span>
          <span id="hud-coords" class="hud-metric-val">22.3072, 73.1812</span>
        </div>
        <div class="hud-metric">
          <span class="hud-metric-label">Tile [Z/X/Y]</span>
          <span id="hud-tile" class="hud-metric-val">12/2924/1721</span>
        </div>
      </div>
    </div>
  </main>

  <!-- Floating Toast Notification -->
  <div id="toast">
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#10b981" stroke-width="2"><polyline points="20 6 9 17 4 12"/></svg>
    <span id="toast-text">Copied to clipboard</span>
  </div>

  <script src="https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js"></script>
  <script>
    let isAuthenticated = true;
    let activeApiKey = 'jod_test_key_1';
    let sessionNonce = Date.now();
    let currentTheme = 'dark';

    const origin = window.location.origin;

    // Initialize MapLibre
    const map = new maplibregl.Map({
      container: 'map',
      center: [73.1812, 22.3072], // Vadodara
      zoom: 12,
      style: getVectorStyleUrl(),
      localIdeographFontFamily: false
    });

    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-right');
    map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-right');

    map.on('error', (e) => {
      console.warn('MapLibre error event:', e?.error?.message || e);
    });

    // Update Coordinates HUD on move
    map.on('move', updateHUD);
    map.on('zoom', updateHUD);

    function updateHUD() {
      const center = map.getCenter();
      const zoom = map.getZoom();
      document.getElementById('hud-zoom').textContent = zoom.toFixed(1);
      document.getElementById('hud-coords').textContent = `${center.lat.toFixed(4)}, ${center.lng.toFixed(4)}`;
      const z = Math.floor(zoom);
      const x = lon2tile(center.lng, z);
      const y = lat2tile(center.lat, z);
      document.getElementById('hud-tile').textContent = `${z}/${x}/${y}`;
    }

    function getVectorStyleUrl() {
      let queryParams = [];
      if (isAuthenticated && activeApiKey) {
        queryParams.push('api_key=' + encodeURIComponent(activeApiKey));
      }
      if (sessionNonce) {
        queryParams.push('_t=' + sessionNonce);
      }
      const qs = queryParams.length > 0 ? '?' + queryParams.join('&') : '';
      return `${origin}/v1/tiles/style.json${qs}`;
    }

    function refreshMapSource() {
      sessionNonce = Date.now();
      const activeUrlElem = document.getElementById('active-url');
      let displayParams = [];
      if (isAuthenticated && activeApiKey) {
        displayParams.push('api_key=' + encodeURIComponent(activeApiKey));
      }
      const displayQs = displayParams.length > 0 ? '?' + displayParams.join('&') : '';
      activeUrlElem.textContent = `/v1/tiles/style.json${displayQs}`;
      map.setStyle(getVectorStyleUrl());

      updateStatusBadges();
      updateSnippets();
    }

    function toggleAuth(checked) {
      isAuthenticated = checked;
      document.getElementById('auth-toggle').checked = checked;
      document.getElementById('key-section').style.display = checked ? 'flex' : 'none';
      document.getElementById('auth-sublabel').textContent = checked ? 'Authenticated (Clean Tiles)' : 'Unauthenticated (Watermarked)';
      refreshMapSource();
    }

    function setApiKeyPreset(key) {
      activeApiKey = key;
      document.getElementById('api-key-input').value = key;
      if (!isAuthenticated) {
        toggleAuth(true);
      } else {
        refreshMapSource();
      }
    }

    function updateApiKey(val) {
      activeApiKey = val.trim();
      if (isAuthenticated) {
        refreshMapSource();
      }
    }

    function bustCacheAndReload() {
      sessionNonce = Date.now();
      refreshMapSource();
      showToast('Cache busted & reloaded!');
    }

    function updateStatusBadges() {
      // Format pill
      const modeText = document.getElementById('badge-mode-text');
      if (modeText) {
        modeText.textContent = 'VECTOR MVT';
      }

      // Auth pill
      const authPill = document.getElementById('badge-auth');
      const authText = document.getElementById('badge-auth-text');
      const telemCache = document.getElementById('telemetry-cache');
      const telemWm = document.getElementById('telemetry-wm');

      if (isAuthenticated && activeApiKey && activeApiKey !== 'invalid_key_xyz') {
        if (authPill) authPill.className = 'status-pill clean';
        if (authText) authText.textContent = 'CLEAN AUTH';
        if (telemCache) telemCache.textContent = 'public, max-age=86400';
        if (telemWm) telemWm.textContent = 'false';
      } else {
        if (authPill) authPill.className = 'status-pill watermarked';
        if (authText) authText.textContent = 'WATERMARKED (NO KEY)';
        if (telemCache) telemCache.textContent = 'no-cache, revalidate';
        if (telemWm) telemWm.textContent = 'true';
      }
    }

    function switchTab(tabId) {
      document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.remove('active'));
      document.querySelectorAll('.tab-content').forEach(pane => pane.classList.remove('active'));

      event.currentTarget.classList.add('active');
      document.getElementById(tabId).classList.add('active');
    }

    function toggleSidebar() {
      const sb = document.getElementById('sidebar');
      const fab = document.getElementById('sidebar-fab');
      const isCollapsed = sb.classList.toggle('collapsed');
      fab.style.display = isCollapsed ? 'inline-flex' : 'none';
    }

    function toggleTheme() {
      currentTheme = currentTheme === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', currentTheme);
      document.getElementById('theme-icon').textContent = currentTheme === 'dark' ? '☀️' : '🌙';
    }

    function updateSnippets() {
      const keyParam = isAuthenticated && activeApiKey ? `?api_key=${activeApiKey}` : '';

      // MapLibre
      document.getElementById('snippet-maplibre').textContent =
`const map = new maplibregl.Map({
  container: 'map',
  style: '${origin}/v1/tiles/style.json${keyParam}',
  center: [73.1812, 22.3072],
  zoom: 12
});`;

      // QGIS
      document.getElementById('snippet-qgis').textContent =
`${origin}/v1/tiles/{z}/{x}/{y}.pbf${keyParam}`;
    }

    function copySnippet(id) {
      const text = document.getElementById(id).textContent;
      navigator.clipboard.writeText(text).then(() => showToast('Snippet copied!'));
    }

    function copyCurrentEndpoint() {
      const text = origin + document.getElementById('active-url').textContent;
      navigator.clipboard.writeText(text).then(() => showToast('Full URL copied!'));
    }

    function showToast(msg) {
      const toast = document.getElementById('toast');
      document.getElementById('toast-text').textContent = msg;
      toast.classList.add('show');
      setTimeout(() => toast.classList.remove('show'), 2200);
    }

    function flyToCity(lng, lat, zoom) {
      map.flyTo({ center: [lng, lat], zoom: zoom, essential: true });
    }

    function lon2tile(lon, zoom) {
      return Math.floor((lon + 180) / 360 * Math.pow(2, zoom));
    }

    function lat2tile(lat, zoom) {
      return Math.floor((1 - Math.log(Math.tan(lat * Math.PI / 180) + 1 / Math.cos(lat * Math.PI / 180)) / Math.PI) / 2 * Math.pow(2, zoom));
    }

    // Initial setup
    updateStatusBadges();
    updateSnippets();
    updateHUD();
  </script>
</body>
</html>
"""
