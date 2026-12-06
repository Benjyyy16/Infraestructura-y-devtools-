# SOVIAK — Engineering infrastructure roadmap

Tagline: **Ship with AI. Without breaking production.**

La referencia externa estudiada es el ciclo de PostHog Self-driving: señales -> investigación -> reporte -> cambio revisable -> medición. SOVIAK lo implementa con contratos propios, controles fail-closed y ejecución local mock.

## Arquitectura objetivo

| Módulo | MVP actual | Siguiente límite |
|---|---|---|
| Soviak Connect | Contratos provider-agnostic y mocks | GitHub, Docker, MCP y SSH controlado |
| Soviak Monitor | Eventos normalizados e incidentes locales | ingestión de logs, health checks y deduplicación distribuida |
| Soviak Investigate | Reporte determinista preparado | conectores autorizados y evidencia de repositorios |
| Soviak Validate | Evaluation Engine + reports | suites persistentes y evaluadores adicionales |
| Soviak Resolve | Deployment Gate simulado | cambios vía PR y aprobación externa |
| Soviak Runtime | Gateway, Policy Engine y continuidad | stores transaccionales y proveedores reales |

## Estado del MVP vertical

| Componente | Estado | Alcance actual |
|---|---|---|
| Action Interceptor | Implementado | Valida identidad del contexto antes de policy/executor. |
| Execution Gateway | Implementado | Orquesta decisión, reroute, aprobación, ejecución y estados. |
| Deterministic Policy Engine | Implementado | ALLOW, DENY, REVIEW, REROUTE; sin LLM. |
| Execution Context | Implementado | Workflow, agente, organización, objetivo, parent action y riesgo. |
| Adaptive Router | Parcial | Selector determinista de alternativas; sin propuesta LLM. |
| Workflow Continuity Engine | Implementado local | Máquina de estados y recuperación proceso-local. |
| Controlled Tool Execution | Implementado mock | Registry + schemas + provider mock; sin sponsors. |
| Audit & Observability | Implementado local | Audit trace y métricas reales en memoria. |
| Agent Identity | Parcial | Contratos existentes; autenticación completa queda pendiente. |
| Human-in-the-loop Approval | Implementado local | Endpoint explícito de aprobación y re-evaluación. |
| Agent Registry | Implementado local | Versiones hash-addressed; store PostgreSQL aún no conectado. |
| Sandbox | Implementado mock | Sin aislamiento de proceso real ni red externa. |
| Evaluation Engine | Implementado local | Evaluadores deterministas: policy, prompt fixture y sandbox. |
| Evaluation Reports | Implementado local | Reporte exacto por versión, suite, evidencia y costo. |
| Deployment Gate | Implementado simulado | Rechaza críticos; despliegue externo no controlado. |
| Enterprise Authentication | P0 parcial | Firebase Admin verifier, RBAC, organizaciones e invitaciones locales; adapter PostgreSQL/Google real pendiente. |

## Próximos incrementos seguros

1. Persistir workflows, decisiones, herramientas, aprobaciones y auditoría en PostgreSQL.
2. Sustituir stores proceso-locales por interfaces transaccionales con idempotency keys.
3. Añadir identidad Ed25519/WebAuthn sin usar voz como autenticación.
4. Añadir propuestas de alternativas no confiables como datos; siempre revalidarlas con el engine.
5. Añadir rate limiting distribuido y medición de costo confiable.
6. Añadir Connect/Monitor/Investigate/Resolve sobre contratos seguros y cambios vía PR.
7. Conectar identity repository a PostgreSQL y verificar con proyecto Identity Platform real.

