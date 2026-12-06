# SOVIAK Conversational Skill Studio

## Problema

Las empresas conocen sus procesos, pero no siempre tienen ingenieros ni saben escribir prompts. Hoy convertir ese conocimiento en automatización exige consultoría, integraciones y builders complejos.

## Propuesta

SOVIAK permite enseñar una función por conversación. La persona describe cómo trabaja; SOVIAK pregunta por sistemas, límites y aprobación humana; luego genera una skill revisable, probada y versionada.

## Flujo MVP

1. Elegir canal: web, WhatsApp o voz.
2. Explicar la tarea en lenguaje natural.
3. Responder preguntas sobre herramientas y límites.
4. Revisar el contrato generado.
5. Publicar una versión explícitamente.

## Interfaz

Dashboard interno oscuro, limpio y amplio. Conversación al centro, preview vivo de la skill a la derecha y navegación simple a la izquierda. Sin workflow builder visual.

## Reglas

- Una skill no se publica hasta estar lista.
- Publicar crea una versión inmutable.
- WhatsApp y voz aparecen como canales preparados, sin integración real en este MVP.
- El sistema nunca ejecuta acciones externas durante la enseñanza.

## Aceptación

- Crear y listar sesiones.
- Conversar hasta generar una skill lista.
- Rechazar mensajes vacíos y sesiones inexistentes.
- Rechazar publicación prematura.
- Publicar una versión estable sin mutar versiones anteriores.
