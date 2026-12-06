<p align="center">
  <img src="docs/assets/soviak-logo.png" alt="SOVIAK" width="720">
</p>

# SOVIAK

Runtime de gobernanza para agentes de IA. El modelo propone; SOVIAK decide si una
acción se permite, requiere aprobación o se bloquea, y conserva su trazabilidad.

## Qué incluye

- Skill Studio para crear y publicar skills desde texto o audio.
- Policy Engine determinista y cerrado por defecto (`ALLOW`, `REVIEW`, `DENY`).
- Execution Gateway con idempotencia, presupuestos y rate limits.
- Workflows, aprobación humana, auditoría y métricas de runtime.
- Versionado y evaluación de agentes antes de un despliegue simulado.
- Identidad Firebase, organizaciones y RBAC cuando se configura.

La arquitectura y el mapa de módulos están en [docs/repository-guide.md](docs/repository-guide.md).

## Flujo de gobierno

```mermaid
flowchart LR
    A[Agente propone una acción] --> B[Execution Gateway]
    B --> C{Policy Engine}
    C -->|ALLOW| D[Executor controlado]
    C -->|REVIEW| E[Aprobación humana]
    C -->|DENY| F[Acción bloqueada]
    E -->|Aprobada| B
    D --> G[Auditoría y métricas]
    E --> G
    F --> G
```

El modelo propone; SOVIAK autoriza, controla y registra cada decisión.

## Producto

<p align="center">
  <img src="docs/assets/governance-dashboard.png" alt="Dashboard de gobierno y ejecución de SOVIAK" width="100%">
</p>

El dashboard reúne ejecuciones gobernadas, decisiones `ALLOW`/`REVIEW`/`DENY`,
aprobaciones pendientes, auditoría y sistemas conectados. Consulta el
[recorrido visual](docs/product-tour.md) para ver Skill Studio y homologación.

## Requisitos

- Python 3.12
- `uv`
- Docker Compose

## Inicio rápido

```bash
uv sync --extra dev
cp .env.example .env
docker compose up --build
```

Abrir:

- Aplicación: `http://localhost:8000`
- OpenAPI: `http://localhost:8000/docs`
- Health: `http://localhost:8000/health`
- Readiness: `http://localhost:8000/ready`

Para ejecutar sin Docker:

```bash
uv run uvicorn soviak.app.api.main:app --reload
```

## Ejemplo de política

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

## Calidad

```bash
uv run ruff check .
uv run pytest -q
```

CI ejecuta ambos comandos con Python 3.12. Más detalles en
[docs/development.md](docs/development.md).

## Agent lifecycle

La demo ejecuta dos versiones del agente de procurement: `v1` falla una evaluación crítica y queda `FAILED`; `v2` pasa las cinco categorías, obtiene aprobación humana y usa un despliegue simulado. Después, un proveedor primario falla dentro del runtime y la alternativa autorizada completa el workflow.

API local: `/v1/agents/versions`, `/v1/evaluations/suites`, `/v1/evaluations/run`, `/v1/deployments/validate`, `/v1/deployments/approve` y `/v1/deployments/simulate`.

## Autenticación empresarial

Configura `SOVIAK_AUTH_PROVIDER=firebase` y `SOVIAK_FIREBASE_PROJECT_ID` en `.env`. El backend verifica Firebase ID tokens con Firebase Admin SDK y aplica organizaciones/RBAC en `/v1/auth/*` y `/v1/organizations/*`. Guías: [Google Cloud Identity](docs/google-cloud-identity.md) y [contrato frontend](docs/frontend-auth-contract.md).

```bash
uv run alembic heads
uv run python examples/phase04_demo.py
```

## Documentación

- [Guía del repositorio](docs/repository-guide.md)
- [Recorrido visual del producto](docs/product-tour.md)
- [Desarrollo y pruebas](docs/development.md)
- [Arquitectura](docs/architecture.md)
- [Integraciones](docs/integrations.md)
- [Threat model](docs/threat-model.md)
- [Contrato de autenticación frontend](docs/frontend-auth-contract.md)
- [ADRs](docs/adr/)

## Estado y límites

Incluye contratos Pydantic, Policy Engine determinista, Agent Registry,
Evaluation Engine, sandbox mock, Deployment Gate simulado, RBAC y migraciones.
La persistencia del runtime sigue en memoria; el sandbox no aísla procesos y el
despliegue productivo no está implementado. Las integraciones externas son opt-in.
