# Guía del repositorio

## Diseño

SOVIAK es un monolito modular FastAPI. Separa la propuesta del modelo de la
autorización y ejecución real. Una respuesta del LLM nunca concede permisos.

```text
Cliente -> FastAPI -> Execution Gateway -> Policy Engine
                              |                 |
                              |                 +-> ALLOW / REVIEW / DENY
                              +-> Tool Executor -> Sandbox o proveedor permitido
                              +-> Audit + Metrics
```

`REVIEW` crea una espera de aprobación. `DENY` no ejecuta. Una aprobación vuelve
a evaluar la acción antes de enviarla al executor.

## Arquitectura visual

```mermaid
flowchart TB
    UI[Cliente / Skill Studio] --> API[FastAPI]
    API --> GW[Execution Gateway]
    GW --> PE{Policy Engine}
    PE -->|ALLOW| EX[Controlled Tool Executor]
    PE -->|REVIEW| AP[Aprobación humana]
    PE -->|DENY| BL[Bloqueo seguro]
    AP -->|Aprobada| GW
    EX --> SB[Sandbox o proveedor permitido]
    GW --> AU[Auditoría]
    EX --> MT[Métricas]
    AP --> AU
    BL --> AU
```

### Creación y publicación de skills

```mermaid
flowchart TD
    A[Texto o audio] --> B[Skill Studio]
    B --> C[Borrador estructurado]
    C --> D[Homologación y evaluación]
    D --> E{¿Cumple políticas?}
    E -->|No| F[Corrección]
    F --> C
    E -->|Sí| G[Aprobación]
    G --> H[Publicación versionada]
    H --> I[Ejecución gobernada]
```

## Mapa

| Ruta | Responsabilidad |
|---|---|
| `backend/soviak/app/api/` | Endpoints y contratos HTTP |
| `backend/soviak/app/application/` | Casos de uso, gateway, políticas y Skill Studio |
| `backend/soviak/app/domain/` | Entidades y contratos del dominio |
| `backend/soviak/app/infrastructure/` | Base de datos, auth y adaptadores externos |
| `backend/soviak/app/static/` | UI servida por FastAPI |
| `alembic/` | Migraciones PostgreSQL |
| `tests/unit/` | Reglas y componentes aislados |
| `tests/integration/` | Contratos entre API y servicios |
| `examples/` | Flujos reproducibles |
| `benchmarks/` | Medición del Policy Engine |

## Flujo principal

1. El cliente crea o carga una política.
2. El gateway recibe una acción con identidad, organización y `request_id`.
3. El Policy Engine valida alcance, herramienta, argumentos, riesgo y presupuesto.
4. `ALLOW` ejecuta; `REVIEW` espera aprobación; `DENY` termina bloqueado.
5. El workflow conserva decisión, costo, latencia y traza de auditoría.

## Seguridad

- Deny-by-default y validación Pydantic con campos extra prohibidos.
- Secrets solo por variables de entorno; `.env` no se versiona.
- Firebase verifica ID tokens cuando el proveedor de auth está activo.
- Contenido de proveedores externos se considera no confiable.
- Idempotencia evita repetir side effects con el mismo `request_id`.
- Los endpoints administrativos heredados se restringen al entorno local.

## Persistencia y límites

PostgreSQL almacena el esquema empresarial y Alembic controla migraciones. Parte
del runtime todavía usa stores en memoria: reiniciar el proceso pierde ese estado.
El sandbox actual usa herramientas mock; no ejecuta código arbitrario ni representa
aislamiento de procesos. El Deployment Gate simula la publicación.

La especificación HTTP canónica se genera desde FastAPI en `/openapi.json` y se
consulta de forma interactiva en `/docs`.
