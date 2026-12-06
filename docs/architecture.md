# SOVIAK — Modular engineering architecture

## Scope

SOVIAK es un monolito modular API-first. El ciclo operativo es: conectar señales y agentes, observar, investigar, validar cambios, resolver mediante una propuesta revisable y ejecutar solo dentro del Runtime.

## Boundaries

```text
Connect/Monitor -> Incident -> Investigate -> Validate -> Resolve(PR/review)
                                                        |
Agent client -> ActionInterceptor -> ExecutionGateway -> PolicyService -> PolicyEngine
                                      |                    |             |
                                      |                    v             v
                                      |             WorkflowStore   DecisionExplanation
                                      v
                              ControlledToolExecutor -> sandbox/mock provider
                                      |
                                      v
                              AuditRepository + Metrics
```

El modelo no autoriza acciones. El Policy Engine es determinista y separado de proveedores/modelos. `REVIEW` y `REROUTE` nunca ejecutan.

## Flujo vertical de procurement

```text
CREATED -> RUNNING -> DENY/BLOCKED -> REROUTING -> RUNNING
                                      |
                                      v
                         alternative policy evaluation
                                      |
                         WAITING_APPROVAL -> RUNNING -> COMPLETED
```

Cada `WorkflowRecord` conserva objetivo, agente, organización, acciones, parent action, decisiones, riesgo, costo, latencia y `audit_trace`.

## Decisiones

- Modular monolith: mínimo coste operativo para una hackathon; límites internos permiten extraer servicios después.
- API-first: OpenAPI nace de FastAPI y contratos tipados.
- PostgreSQL + SQLAlchemy/Alembic: persistencia ACID y migraciones versionadas.
- Deny-by-default/fail-closed: la Fase 01 no ejecuta acciones reales ni registra secretos.
- Provider-agnostic: solo `Provider` y `MockProvider`; no se inventan endpoints de sponsors.
- Ed25519 queda reservado para la siguiente fase; el contrato ya incluye el campo de firma.
- Policy-as-code: Pydantic `extra=forbid`, JSON/YAML seguro, claves YAML duplicadas rechazadas y sin `eval`/`exec`.
- Precedencia: validación, scope, vigencia, prohibiciones, allow-list, argumentos, presupuesto/frecuencia y aprobación.
- Idempotencia: store proceso-local por `request_id`; reutilización con payload diferente devuelve DENY.
- Presupuesto: `BudgetLedger` define reserva idempotente; implementación actual solo garantiza atomicidad dentro del proceso.
- Runtime: `ActionInterceptor`, `ExecutionGateway`, `ExecutionContext`, `ControlledToolExecutor` y máquina de estados viven en módulos separados.
- Continuidad: solo se recuperan alternativas registradas en la herramienta, autorizadas por política y con el mismo `objective_tag`.
- Human-in-the-loop: `REVIEW` crea una aprobación pendiente; `/approve` reevalúa con autorización explícita antes de ejecutar.
- Human identity: Firebase Admin SDK verifica ID tokens de Identity Platform; `IdentityService` aplica membresía, RBAC e aislamiento por organización.
- Enterprise auth: Bearer ID tokens y ADC; no se aceptan access tokens OAuth de Google como sesión de SOVIAK.
- Lifecycle: `AgentVersion` es inmutable y su `configuration_hash` vincula suites, reportes y gate.
- Sandbox: mocks, datos sintéticos, límites y fallos reproducibles; no ejecuta código arbitrario del usuario.
- Evaluation: los evaluadores deterministas producen evidencia local; un LLM, si se integra después, solo propone contexto.
- Deployment Gate: requiere cinco categorías, reporte `PASSED`, hash exacto y aprobación humana; producción actual es simulada.
- PostHog como referencia: señales agrupadas en reportes, investigación con contexto, sandbox restringido y cambios por PR revisable. No se copia código ni interfaz.

## Limitaciones

- Readiness requiere PostgreSQL cuando `SOVIAK_READINESS_STRICT=true`.
- Auditoría persistente tiene solo el esquema inicial; no hay todavía caso de uso de escritura.
- No hay autenticación criptográfica empresarial ni control de despliegues externos.
- La investigación y resolución completa aún son contratos base, no automatizaciones autónomas.
- La persistencia de políticas, decisiones, rate limits y reservas todavía no está conectada a PostgreSQL.
- El costo confiable debe venir de un proveedor de medición; el estimado del agente solo no autoriza acciones presupuestadas.
- Las métricas son proceso-local y reflejan solo ejecuciones realizadas en el proceso actual.
- El sandbox mock no es aislamiento de procesos: no ofrece una frontera contra código arbitrario porque ese código no se ejecuta.
- Auth local: sin `SOVIAK_FIREBASE_PROJECT_ID`, endpoints protegidos responden `503`; los endpoints administrativos heredados siguen restringidos a `environment=local`.

