import json
import time

import jwt
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from jod562_gis_backend.core.config import settings


def generate_rsa_keypair() -> tuple[str, str]:
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
        backend=default_backend(),
    )
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")

    public_pem = (
        private_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )

    return private_pem, public_pem


def create_token(
    private_pem: str,
    token_type: str = "user",
    user_id: str = "usr_consumer_99",
    org_id: str | None = None,
    role: str | None = None,
    email: str = "user@example.com",
    kid: str | None = "jod-auth-v1",
    expires_in: int = 900,
) -> str:
    now = int(time.time())
    payload = {
        "token_type": token_type,
        "user_id": user_id,
        "sub": user_id,
        "email": email,
        "iat": now,
        "exp": now + expires_in,
        "iss": settings.JWT_ISSUER or "jod-app-backend",
        "aud": settings.JWT_AUDIENCE or "jod-gis-platform",
    }
    if org_id:
        payload["org_id"] = org_id
    if role:
        payload["role"] = role

    headers = {"alg": "RS256", "typ": "JWT"}
    if kid:
        headers["kid"] = kid

    return jwt.encode(payload, private_pem, algorithm="RS256", headers=headers)


if __name__ == "__main__":
    private_pem, public_pem = generate_rsa_keypair()

    kid = "jod-auth-v1"
    consumer_token = create_token(
        private_pem,
        token_type="user",
        user_id="usr_consumer_99",
        email="consumer@jod562.com",
        kid=kid,
    )
    driver_token = create_token(
        private_pem,
        token_type="org",
        user_id="usr_driver_42",
        org_id="org_demo",
        role="Driver",
        email="driver@easycater.co.in",
        kid=kid,
    )
    mismatched_token = create_token(
        private_pem,
        token_type="org",
        user_id="usr_attacker_88",
        org_id="org_different_tenant",
        role="Driver",
        kid=kid,
    )
    expired_token = create_token(
        private_pem,
        token_type="user",
        user_id="usr_expired_01",
        expires_in=-60,
        kid=kid,
    )

    print("=" * 70)
    print(" [KEYS] DUAL-TOKEN AUTHENTICATION TEST SUITE & TOKENS")
    print("=" * 70)
    print("\n[Step 0] Add this Public Key into your .env file:")
    print("-" * 50)
    print(f'AUTH_PUBLIC_KEY="{public_pem.replace(chr(10), "\\\\n")}"')
    print(f"AUTH_PUBLIC_KEYS='{json.dumps({kid: public_pem})}'")
    print("-" * 50)

    print("\n[Tokens Generated]")
    print(f"1. Consumer Token (User):  Bearer {consumer_token[:30]}...")
    print(f"2. Driver Token (Org):      Bearer {driver_token[:30]}...")
    print(f"3. Mismatched Org Token:    Bearer {mismatched_token[:30]}...")
    print(f"4. Expired Token:           Bearer {expired_token[:30]}...")

    print("\n" + "=" * 70)
    print(" [RUN] READY-TO-RUN TEST COMMANDS (POWERSHELL / CURL)")
    print("=" * 70)
    app_key = "jod_live_test_key_12345"

    print("\n--- TEST 1: Dual-Auth SUCCESS (User Token) ---")
    print(
        f'curl.exe -i -H "X-API-Key: {app_key}" -H "Authorization: Bearer {consumer_token}" http://localhost:8000/health/dual-auth'
    )

    print("\n--- TEST 2: Dual-Auth SUCCESS (Driver Org Token) ---")
    print(
        f'curl.exe -i -H "X-API-Key: {app_key}" -H "Authorization: Bearer {driver_token}" http://localhost:8000/health/dual-auth'
    )

    print("\n--- TEST 3: Missing API Key -> 401 Unauthorized ---")
    print(
        f'curl.exe -i -H "Authorization: Bearer {consumer_token}" http://localhost:8000/health/dual-auth'
    )

    print("\n--- TEST 4: Missing Bearer Token -> 401 Unauthorized ---")
    print(
        f'curl.exe -i -H "X-API-Key: {app_key}" http://localhost:8000/health/dual-auth'
    )

    print("\n--- TEST 5: Tenant Mismatch (Org mismatch) -> 403 Forbidden ---")
    print(
        f'curl.exe -i -H "X-API-Key: {app_key}" -H "Authorization: Bearer {mismatched_token}" http://localhost:8000/health/dual-auth'
    )

    print("\n--- TEST 6: Expired Token -> 401 Unauthorized ---")
    print(
        f'curl.exe -i -H "X-API-Key: {app_key}" -H "Authorization: Bearer {expired_token}" http://localhost:8000/health/dual-auth'
    )
    print("=" * 70 + "\n")
