import time
import uuid

import jwt
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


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
    user_id: str,
    role: str = "consumer",
    email: str = "user@example.com",
    org_id: str | None = None,
    tenant_id: str | None = None,
    expires_in: int = 3600,
) -> str:
    now = int(time.time())
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "org_id": org_id,
        "tenant_id": tenant_id,
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + expires_in,
    }
    return jwt.encode(payload, private_pem, algorithm="RS256")


if __name__ == "__main__":
    private_pem, public_pem = generate_rsa_keypair()
    consumer_token = create_token(
        private_pem,
        user_id="usr_consumer_99",
        role="consumer",
        email="consumer@jod562.com",
    )
    driver_token = create_token(
        private_pem,
        user_id="usr_driver_42",
        role="driver",
        email="driver@easycater.co.in",
        org_id="org_demo",
        tenant_id="tenant_demo",
    )

    print("=== RSA Public Key (Set in .env as AUTH_PUBLIC_KEY) ===")
    print(public_pem)
    print("=== Consumer JWT (Role: consumer) ===")
    print(consumer_token)
    print("\nHeader: Authorization: Bearer " + consumer_token)
    print("\n=== Driver JWT (Role: driver, Org: org_demo) ===")
    print(driver_token)
    print("\nHeader: Authorization: Bearer " + driver_token)
