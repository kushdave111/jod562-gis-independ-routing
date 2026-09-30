# API Endpoint Design Conventions

- **API Versioning**: All public endpoints must reside strictly under the `/v1/` prefix (`settings.API_V1_PREFIX`). Do not introduce `/v4` or unversioned root paths.
- **REST URL Formatting**: Never use colon-based custom method actions (e.g., avoid `:optimizeTours`, `:computeRoutes`, `:search`). Always use clean, lowercase kebab-case REST subpaths (e.g., `/optimize`, `/search-text`, `/speed-limits`).
- **Fleet Engine Endpoints**: Fleet management and telemetry routes must be grouped under `/v1/fleet/...`. Do not create `/v1/providers/{provider}/...` route trees.
- **Backward Compatibility**: Preserve existing endpoints when adding new features or aliases.
