# ADR-0002: Deterministic Policy Engine

## Estado

Aceptado.

## Contexto

SOVIAK debe controlar acciones de agentes sin confiar en instrucciones de modelos ni en expresiones ejecutables. El MVP necesita decisiones explicables y reproducibles.

## Decisión

Usar un evaluador puro, independiente de FastAPI y proveedores. Las políticas son modelos Pydantic estrictos cargables desde JSON/YAML seguro. La precedencia es deny-by-default: validación, scope, vigencia, prohibiciones explícitas, allow-list, argumentos, límites económicos/frecuencia y aprobación humana.

`REROUTE` solo comunica alternativas explícitamente permitidas. `evaluate_alternative()` crea una nueva pasada sin alternativas, por lo que una alternativa prohibida no puede evadir la política.

## Consecuencias

### Positivas

- Decisiones críticas sin LLM y sin `eval`/`exec`.
- Explicaciones auditables con reason code y reglas evaluadas.
- JSON/YAML estricto y endpoints locales reutilizables por frontend futuro.
- Idempotencia proceso-local y contratos de reserva listos para un adaptador transaccional.

### Negativas

- La persistencia actual es memoria local; no ofrece consistencia entre réplicas.
- El costo declarado por agente no basta para una política presupuestada.
- La aprobación humana y la reserva distribuida quedan para una fase posterior.

## Alternativas consideradas

- **Motor de expresiones/eval**: rechazado; amplía superficie de ejecución y rompe determinismo seguro.
- **LLM como juez**: rechazado para decisiones críticas; no es reproducible ni fail-closed.
- **Microservicio separado**: rechazado para MVP; agrega coste operativo sin necesidad actual.

