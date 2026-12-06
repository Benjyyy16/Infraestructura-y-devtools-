"""Send a one-off WhatsApp test message via Twilio.

Usage:
    1. Fill .env with SOVIAK_TWILIO_ACCOUNT_SID, SOVIAK_TWILIO_AUTH_TOKEN,
       SOVIAK_TWILIO_WHATSAPP_FROM and set SOVIAK_WHATSAPP_ENABLED=true.
    2. The destination number must first join the Twilio sandbox
       (send "join <code>" to the sandbox number).
    3. Run:  uv run python scripts/send_test_whatsapp.py +56927684674
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from soviak.app.config import get_settings  # noqa: E402
from soviak.app.infrastructure.twilio_client import (  # noqa: E402
    TwilioError,
    TwilioWhatsApp,
)

DEFAULT_TO = "+56927684674"
MESSAGE = (
    "SOVIAK · prueba de conexión WhatsApp. "
    "Mándame un audio explicando un proceso y te devuelvo la skill."
)


def main() -> int:
    to_raw = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_TO
    to = to_raw if to_raw.startswith("whatsapp:") else f"whatsapp:{to_raw}"
    settings = get_settings()
    client = TwilioWhatsApp(
        account_sid=settings.twilio_account_sid,
        auth_token=(
            settings.twilio_auth_token.get_secret_value()
            if settings.twilio_auth_token
            else None
        ),
        whatsapp_from=settings.twilio_whatsapp_from,
        timeout_seconds=settings.provider_timeout_seconds,
    )
    if not client.configured:
        print("Twilio no configurado. Completa SID/token/from en .env.")
        return 2
    try:
        client.send_message(to=to, body=MESSAGE)
    except TwilioError as exc:
        print(f"Fallo el envio: {exc}")
        return 1
    print(f"Mensaje enviado a {to}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
