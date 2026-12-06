# Recorrido visual del producto

## Gobierno y ejecución

El resumen operativo muestra el volumen gobernado, las decisiones del Policy
Engine, las aprobaciones pendientes y la evidencia de auditoría.

![Dashboard de gobierno y ejecución](assets/governance-dashboard.png)

## Skill Studio

El estudio convierte una intención de negocio en un contrato revisable. Antes
de publicar, permite completar políticas, validar el contrato y probarlo en el
sandbox.

![Creación de una skill en Skill Studio](assets/skill-studio.png)

## Homologación

La comparación enfrenta una propuesta con la skill canónica. SOVIAK conserva
las restricciones de seguridad, destaca diferencias y exige revisión humana
cuando existe un conflicto.

![Comparación para homologar una skill](assets/skill-homologation.png)

## Flujo completo

```mermaid
flowchart LR
    A[Intención de negocio] --> B[Skill Studio]
    B --> C[Contrato ejecutable]
    C --> D[Validación en sandbox]
    D --> E{Homologación}
    E -->|Aprobada| F[Publicación versionada]
    E -->|Conflicto| G[Revisión humana]
    G --> C
    F --> H[Ejecución gobernada]
    H --> I[Auditoría y métricas]
```
