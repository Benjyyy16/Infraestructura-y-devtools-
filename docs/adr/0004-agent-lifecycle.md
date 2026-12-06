# ADR-0004: Agent lifecycle, evaluation and deployment gate

## Estado

Aceptado.

## Contexto

SOVIAK debe detectar defectos antes de producción y vincular toda aprobación a una configuración exacta. La continuidad operacional necesita el mismo control de políticas que la validación previa.

## Decisión

Implementar `AgentVersion` hash-addressed e inmutable, `EvaluationSuite` declarativa, `EvaluationEngine` determinista, `EvaluationReport` verificable y `DeploymentGate` local. El gate exige categorías funcional, prompt, operacional, seguridad y costo/performance; un fallo crítico bloquea `READY` y la aprobación humana no lo ignora.

El sandbox usa proveedores mock, datos sintéticos, timeout, presupuesto y fallos reproducibles. No ejecuta código arbitrario ni efectos externos.

## Consecuencias

- Una modificación relevante produce un hash distinto y requiere nueva evaluación.
- Los reportes no son evidencia de proveedores reales; indican `mock-local` o `synthetic`.
- El gate simula despliegue. No controla GitHub, Kubernetes ni servidores empresariales.
- Stores actuales son proceso-locales; migración SQL existe, pero el adapter persistente queda pendiente.
