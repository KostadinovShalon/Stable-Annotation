# web/ — React + TypeScript + Vite frontend

Built in **Phase 4**. Placeholder so the repo layout matches the Architecture
section of `PLAN.md`.

The frontend talks to the local FastAPI server (`stable serve`) over HTTP and a
WebSocket for job progress. Frames arrive as JPEG proxies over HTTP and are
drawn to a canvas overlay — no WebRTC.

The project picker defaults to the original list layout. Use **Card view** /
**List view** to switch both standalone and multi-video projects. Cards preview
the earliest annotated frame (including tracked positions), or frame 0 when no
annotations exist. A multi-video project's cover uses its first video; **Show
videos** expands compact per-video previews. Project editing and video uploads
remain available under **Manage project** in card view.

Each video lists its unique track classes as a second row of chips in both
layouts, including **uncategorized** for tracks without a class. Videos without
tracks have no class row.
