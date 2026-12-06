# ADR-0003: Vertical runtime with controlled continuity

## Estado

Aceptado.

## Contexto

La propuesta de SOVIAK es mantener procesos empresariales operativos cuando una acción es prohibida, requiere aprobación o un proveedor falla. El MVP necesita demostrarlo sin integrar sponsors ni hacer transacciones reales.

## Decisión

Implementar un modular monolith vertical: `ActionInterceptor` -> `ExecutionGateway` -> `PolicyEngine` -> `ControlledToolExecutor`, con `WorkflowRecord`, `AuditRepository`, métricas y provider mock. Las alternativas solo se consideran si están declaradas en la política, registradas en la herramienta y comparten el mismo objetivo legítimo.

`REVIEW` bloquea la ejecución hasta una aprobación explícita. La aprobación genera una nueva acción hija y vuelve a evaluar la política. `DENY` nunca se convierte directamente en `ALLOW`.

## Consecuencias

### Positivas

- Demo end-to-end reproducible sin secretos ni endpoints inventados.
- Separación clara entre seguridad, continuidad y ejecución.
- Parent actions y audit trace permiten reconstruir la recuperación.

### Negativas

- Stores locales no soportan alta disponibilidad ni concurrencia entre procesos.
- El endpoint de aprobación no tiene autenticación real; está restringido a entorno local.
- No existe todavía un Adaptive Router basado en señales de proveedores.

