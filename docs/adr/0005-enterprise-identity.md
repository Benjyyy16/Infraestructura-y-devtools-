# ADR-0005: Google Identity Platform for human authentication

## Estado

Aceptado.

## Contexto

SOVIAK necesita autenticar personas y separar esa identidad de la identidad operacional de los agentes. Construir contraseñas, recuperación o biometría propia aumentaría superficie y responsabilidad.

## Decisión

El frontend usa Google Sign-In mediante Firebase/Identity Platform y envía un Firebase ID token por `Authorization: Bearer`. FastAPI verifica el token con Firebase Admin SDK. El backend exige proyecto, audiencia `PROJECT_ID`, emisor `https://securetoken.google.com/PROJECT_ID`, firma, expiración y, por configuración, revocación mediante `check_revoked=True`.

SOVIAK mantiene en PostgreSQL las entidades `User`, `Organization`, `OrganizationMembership`, `Invitation` y `VerifiedDomain`. La autorización es propia: membresía + RBAC + políticas. Un dominio corporativo nunca crea membresía por sí solo.

El MVP mantiene stores en memoria para pruebas locales y deja el adapter PostgreSQL detrás de la misma frontera. Las migraciones SQL ya definen el esquema.

## Alternativas rechazadas

- Contraseñas propias: fuera de alcance y mayor riesgo operativo.
- Verificar JWT manualmente: no se implementa criptografía propia; se usa SDK oficial.
- OAuth access token de Google en la API: no es el token de sesión de Identity Platform.
- Tenant por proyecto Identity Platform: queda como Enterprise futuro; el MVP aísla tenants por aplicación y base de datos.

## Consecuencias

- Sin proyecto/configuración ADC, endpoints protegidos fallan cerrado con `503`.
- Cerrar sesión local es responsabilidad del cliente; revocar refresh tokens es una operación remota explícita.
- El backend debe mantener auditoría de cambios de roles e invitaciones.
