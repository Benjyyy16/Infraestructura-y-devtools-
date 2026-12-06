# Configuración Google Cloud Identity Platform

## Flujo aceptado

```text
Google -> Identity Platform -> Firebase ID token -> HTTPS -> FastAPI/Firebase Admin SDK
                                                   -> uid estable -> User + Membership -> RBAC
```

Identity Platform emite la sesión de Firebase. SOVIAK no acepta un access token OAuth de Google como sustituto.

## Configuración

1. Crear o seleccionar un proyecto de Google Cloud/Firebase.
2. Activar Identity Platform y el proveedor Google.
3. Configurar consentimiento OAuth si Google Console lo solicita.
4. Añadir dominios autorizados de desarrollo y producción en Firebase Authentication.
5. Crear el cliente web en el proyecto. La configuración cliente puede vivir en variables públicas del frontend; no se copia al backend.
6. El frontend instala `firebase` dentro de su propio proyecto y usa `GoogleAuthProvider` + `signInWithPopup`.
7. El backend instala `firebase-admin` con `uv` y usa Application Default Credentials.
8. En Cloud Run/GCP, asignar una service account mínima. En local usar `gcloud auth application-default login` o `GOOGLE_APPLICATION_CREDENTIALS` apuntando a un archivo fuera del repositorio.
9. Configurar `.env` desde `.env.example`:

```dotenv
SOVIAK_AUTH_PROVIDER=firebase
SOVIAK_FIREBASE_PROJECT_ID=<PROJECT_ID>
SOVIAK_FIREBASE_CHECK_REVOKED=true
SOVIAK_CORS_ALLOWED_ORIGINS=http://localhost:3000
```

No guardar claves JSON, refresh tokens ni secretos en Git, Docker, logs o documentación.

## Sesiones y logout

El ID token dura poco y se envía por HTTPS en cada llamada. El frontend mantiene la sesión con el SDK Firebase; no debe copiar tokens de larga duración a `localStorage`. `POST /v1/auth/logout` cierra la sesión local del cliente. Solo `revoke_remote=true` solicita a Firebase revocar refresh tokens; los ID tokens existentes pueden permanecer válidos hasta su expiración natural.

Si el frontend usa cookies HttpOnly en lugar de Bearer, debe añadirse protección CSRF con token sincronizado/origen estricto. El MVP usa Bearer y `allow_credentials=false`.

## Google Workspace y dominios

`corporate_domain` es metadato de la organización. No concede acceso. La membresía requiere creación de la organización por el usuario o invitación válida con token de un solo uso y email coincidente. La verificación DNS/Workspace queda como P1.

## Validación real pendiente

Todavía no se afirma integración real: falta configurar el proyecto, proveedor Google, ADC/service account y ejecutar una prueba con un ID token real. Las pruebas del repositorio usan un verificador estático o mocks del SDK.
