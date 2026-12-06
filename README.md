# SOVIAK

Fundación de un gateway de confianza para agentes autónomos.

## Requisitos

- Python 3.12
- `uv`
- Docker Compose

## Ejecución reproducible

```bash
uv sync --extra dev
cp .env.example .env
docker compose up --build
```

API: `http://localhost:8000/docs`. Health: `/health`. Readiness: `/ready`.

## Policy Engine — Fase 02

Validar una política JSON/YAML, crearla y evaluar acciones:

```bash
curl -s -X POST http://localhost:8000/v1/policies/validate \
  -H 'content-type: application/json' \
  -d '{"format":"yaml","content":"policy_id: policy-search-v1\nversion: 1\norganization_id: org-demo\nallowed_tools: [search]\nallowed_operations: [read]\n"}'
```

```bash
uv run python benchmarks/policy_engine.py --requests 10000 --output /tmp/soviak-benchmark.json
uv run python examples/policy_decisions.py
uv run python examples/procurement_vertical.py
uv run python examples/phase04_demo.py
```

## Desarrollo local

```bash
uv run ruff check .
uv run pytest -q
uv run uvicorn soviak.app.api.main:app --reload
```

## Fase 04 — Agent lifecycle

La demo ejecuta dos versiones del agente de procurement: `v1` falla una evaluación crítica y queda `FAILED`; `v2` pasa las cinco categorías, obtiene aprobación humana y usa un despliegue simulado. Después, un proveedor primario falla dentro del runtime y la alternativa autorizada completa el workflow.

API local: `/v1/agents/versions`, `/v1/evaluations/suites`, `/v1/evaluations/run`, `/v1/deployments/validate`, `/v1/deployments/approve` y `/v1/deployments/simulate`.

## Enterprise Authentication

Configura `SOVIAK_AUTH_PROVIDER=firebase` y `SOVIAK_FIREBASE_PROJECT_ID` en `.env`. El backend verifica Firebase ID tokens con Firebase Admin SDK y aplica organizaciones/RBAC en `/v1/auth/*` y `/v1/organizations/*`. Guías: [Google Cloud Identity](docs/google-cloud-identity.md) y [contrato frontend](docs/frontend-auth-contract.md).

```bash
uv run alembic heads
uv run python examples/phase04_demo.py
```

## Estado y limitaciones

Incluye contratos Pydantic, Policy Engine determinista, Agent Registry hash-addressed, Evaluation Engine, Sandbox mock, Deployment Gate simulado, Firebase Admin verifier preparado, RBAC local, organizaciones, invitaciones y migraciones de identidad. No incluye verificación Google real sin configuración, adapter persistente conectado, aislamiento de procesos, transacciones reales ni integraciones externas.
