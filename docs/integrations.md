# Integraciones de proveedores

SOVIAK usa los proveedores solo como fuentes de evidencia y comunicación. El gateway,
las políticas y las aprobaciones siguen siendo la autoridad. Contenido externo se trata
como no confiable y nunca puede autorizar una acción.

## Configuración

Copiar `.env.example` a `.env` y habilitar solo lo necesario:

| Proveedor | Variables requeridas | Uso permitido |
|---|---|---|
| Velum Labs | `SOVIAK_VELUM_ENABLED`, `SOVIAK_VELUM_API_KEY` | análisis y coordinación |
| Mistral AI | `SOVIAK_MISTRAL_ENABLED`, `SOVIAK_MISTRAL_API_KEY` | análisis y continuidad |
| Firecrawl | `SOVIAK_FIRECRAWL_ENABLED`, `SOVIAK_FIRECRAWL_API_KEY` | evidencia pública con allowlist |
| Firebase | `SOVIAK_FIREBASE_PROJECT_ID`, ADC | identidad, RBAC y revocación |
| ElevenLabs | `SOVIAK_ELEVENLABS_ENABLED`, `SOVIAK_ELEVENLABS_API_KEY`, `SOVIAK_ELEVENLABS_VOICE_ID` | alertas saneadas |
| Wispr Flow | OAuth del cliente MCP; no API key | contexto humano de reuniones y calendario |

`SOVIAK_PROVIDER_MODE=deterministic_only` es el valor seguro. Para nube usar
`cloud_allowed`; datos `confidential` o `restricted` solo pueden ir al proveedor local.
Las cuotas y tamaños se controlan con `SOVIAK_PROVIDER_MAX_REQUESTS`,
`SOVIAK_PROVIDER_MAX_INPUT_CHARS`, `SOVIAK_FIRECRAWL_MAX_CREDITS_PER_RUN` y
`SOVIAK_ELEVENLABS_MAX_CHARS`.

Firebase usa Application Default Credentials. Guardar el JSON de cuenta de servicio
fuera del repositorio y apuntar `GOOGLE_APPLICATION_CREDENTIALS` a esa ruta.

## Decisiones

- Croma: no se integra al runtime. Solo aportaría como fuente opcional de evidencia
  pública regulatoria; Firecrawl ya cubre ese caso con mejor control de fuentes.
- Wispr Flow: el canal oficial es MCP remoto con OAuth en
  `https://api.wisprflow.ai/connect/mcp`; no existe una API key ni un SDK propio para
  dictados. SOVIAK admite solo herramientas de lectura para reuniones, calendario y
  Scratchpad. Los dictados no son accesibles. La voz aporta contexto, nunca autoridad.
- ElevenLabs: opt-in. No recibe secretos, PII ni contenido restringido.

## Verificación

Las pruebas normales usan `httpx.MockTransport` y no consumen créditos. Una conexión real
solo debe probarse tras rotar claves, configurar `.env` local y habilitar explícitamente
el proveedor. Revisar estado sin mostrar secretos en `GET /v1/providers/{name}`.

Firecrawl acepta exclusivamente consultas clasificadas `public`, envía la allowlist en
`includeDomains`, activa búsqueda segura y protección de amenazas, conserva URL, fecha y
hash de evidencia, y marca cada resultado como `authorization=false`. Los propósitos
permitidos son documentación oficial, CVE, cambios de dependencias y riesgo operacional.
Su herramienta `external_risk_research` pasa por el mismo gateway y políticas que el resto.

La conexión Wispr se verificó mediante el plugin OAuth autorizado. Para otro despliegue,
un usuario debe autorizar el MCP en navegador; no hay secreto estático para `.env`.

Documentación oficial: [Mistral chat](https://docs.mistral.ai/api/endpoint/chat),
[Firecrawl search](https://docs.firecrawl.dev/api-reference/endpoint/search),
[ElevenLabs TTS](https://elevenlabs.io/docs/api-reference/text-to-speech/convert/),
[Firebase Admin](https://firebase.google.com/docs/auth/admin/verify-id-tokens) y
[Wispr MCP](https://docs.wisprflow.ai/articles/9551372685-connect-an-mcp-client-to-wispr-flow-remote-mcp-server).
