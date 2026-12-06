# Desarrollo

## Preparación

Requiere Python 3.12, `uv` y Docker Compose.

```bash
uv sync --extra dev
cp .env.example .env
```

El `.env` local puede usar los defaults seguros. Habilita proveedores externos de
forma explícita y nunca guardes claves en Git.

## Ejecutar

Backend y PostgreSQL:

```bash
docker compose up --build
```

Backend directo, útil durante cambios rápidos:

```bash
uv run uvicorn soviak.app.api.main:app --reload
```

Con `SOVIAK_READINESS_STRICT=true`, `/ready` exige conexión a PostgreSQL.

## Verificar

```bash
uv run ruff check .
uv run pytest -q
```

Ejecutar una prueba específica:

```bash
uv run pytest -q tests/unit/test_policy_engine.py
```

Validar migraciones y demo:

```bash
uv run alembic heads
uv run python examples/phase04_demo.py
```

## Convenciones

- Mantener API, aplicación, dominio e infraestructura separados.
- Agregar una migración para cada cambio persistente de esquema.
- Probar decisiones `ALLOW`, `REVIEW` y `DENY` en cambios de políticas.
- Mockear proveedores en tests normales; las pruebas live consumen créditos.
- No registrar tokens, credenciales, payloads sensibles ni respuestas completas.

## Diagnóstico mínimo

| Síntoma | Revisar |
|---|---|
| `/ready` devuelve `503` | PostgreSQL y `SOVIAK_DATABASE_URL` |
| Auth devuelve `503` | `SOVIAK_FIREBASE_PROJECT_ID` y ADC |
| Proveedor no aparece | Su flag `*_ENABLED` y variables requeridas |
| Acción queda en `REVIEW` | Workflow pendiente y endpoint de aprobación |
| Acción devuelve `DENY` | Política, scope, argumentos y presupuesto |
