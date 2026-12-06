# Trust Runtime Front Implementation Plan

> **For agentic workers:** implement natively, preserving current demos and API contracts.

**Goal:** Reposicionar el front de SOVIAK como Trust Runtime.

**Architecture:** Mantener el HTML/CSS/JS estático servido por FastAPI. Cambiar narrativa y composición visual sin tocar endpoints ni lógica backend.

**Tech Stack:** HTML, CSS, JavaScript, FastAPI StaticFiles.

**Spec:** `docs/design/trust-runtime.md`

## Plan

- [ ] Reescribir hero y navegación con la nueva categoría.
- [ ] Añadir un Authority Graph visual y estados de confianza.
- [ ] Replantear secciones alrededor de autoridad, memoria e identidad.
- [ ] Mantener interacciones de integraciones, chat y command palette.
- [ ] Verificar responsive, accesibilidad básica y carga desde FastAPI.
