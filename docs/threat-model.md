# SOVIAK — Threat model MVP

## Activos

- Configuración versionada de agentes y hashes.
- Políticas, decisiones, aprobaciones, reportes y trazas.
- Evidencia operacional por organización.
- Presupuestos y estado de workflows.

## Amenazas y controles

| Amenaza | Control MVP | Pendiente |
|---|---|---|
| Prompt injection en logs o web | El contenido externo es dato; evaluadores y policy son deterministas | filtros y clasificación adicional |
| Herramienta prohibida indirecta | Registry + `objective_tag` + alternativa declarada + re-evaluación | pruebas distribuidas |
| Contaminación entre tenants | claves con `organization_id` y checks de scope | identidad OIDC real y pruebas PostgreSQL |
| Secreto en configuración | rechazo de claves/valores secret-like; no credenciales en repo | secret scanner CI dedicado |
| Efecto externo en pruebas | Sandbox mock, proveedores identificados, sin red real | aislamiento de proceso y red |
| Aprobación de versión modificada | hash exacto en report/gate | persistencia transaccional |
| Fallo de proveedor | error capturado, alternativa autorizada, límite de reintentos | circuit breaker distribuido |
| Token OAuth incorrecto | solo Firebase ID token; audiencia/emisor exactos | verificación con proyecto real |
| Token revocado | `check_revoked=true` y revocación remota explícita | caché/latencia operativa de revocación |
| Invitación robada | hash SHA-256, expiración, email coincidente y uso único atómico | entrega por canal empresarial seguro |
| IDOR de organización | membership + RBAC en cada endpoint | RLS PostgreSQL y pruebas de integración con DB |

## Límites explícitos

Los endpoints administrativos solo funcionan con `environment=local`. La autenticación OIDC, autorización empresarial, aislamiento fuerte de procesos y ejecución real de cambios no están implementados. No se debe interpretar este MVP como control de producción.
