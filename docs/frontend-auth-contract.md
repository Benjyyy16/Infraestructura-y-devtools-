# Contrato para frontend — Auth y onboarding

## Cliente Firebase

En el proyecto frontend:

```bash
npm install firebase
```

Ejemplo mínimo, con configuración inyectada por variables públicas del frontend:

```ts
import { getAuth, GoogleAuthProvider, signInWithPopup } from "firebase/auth";

const auth = getAuth(firebaseApp);
const provider = new GoogleAuthProvider();
const result = await signInWithPopup(auth, provider);
const idToken = await result.user.getIdToken();

await fetch(`${API_URL}/v1/auth/me`, {
  headers: { Authorization: `Bearer ${idToken}` },
});
```

No enviar `organization_id` para establecer identidad. El backend obtiene el usuario desde el token y valida cada membresía.

## Estados

- `401`: token ausente, inválido, expirado o revocado.
- `403`: usuario autenticado sin membresía o permiso.
- `409`: organización, membresía o invitación en conflicto.
- `503`: proveedor Firebase no configurado o no disponible.

## Onboarding

1. `GET /v1/auth/me`.
2. `GET /v1/organizations`.
3. Si la lista está vacía, mostrar crear organización o aceptar invitación.
4. `POST /v1/organizations` crea la organización y asigna `OWNER` al usuario autenticado.
5. Para invitaciones, enviar el `invite_token` recibido una sola vez a `POST /v1/invitations/accept`.

La autorización de Connect, Monitor, Investigate, Sandbox, Deploy y Runtime debe permanecer en backend; Google Sign-In no concede permisos de infraestructura.

En el MVP, `member_id` en PATCH/DELETE corresponde al `user_id` estable del miembro. No usar `organization_id` enviado por el cliente para decidir el tenant activo sin repetir la comprobación de membresía.
