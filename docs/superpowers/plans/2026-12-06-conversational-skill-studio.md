# Plan técnico: Conversational Skill Studio

1. Añadir esquemas API para canal, mensajes, draft y versión publicada.
2. Implementar servicio en memoria con flujo determinista y bloqueo por hilo.
3. Exponer create/list/message/publish bajo `/api/skill-studio`.
4. Reemplazar el dashboard Trust Runtime por conversación + preview lateral.
5. Cubrir servicio y API con tests; validar UI, pytest y `git diff --check`.
