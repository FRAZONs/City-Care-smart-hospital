import os


def env(key: str, default=None):
    return os.environ.get(key, default)


def jwt_secret() -> str:
    return env("JWT_SECRET", "dev-only-secret-change-me")  # Azure: Key Vault reference


def hmac_key() -> bytes:
    return env("PATIENT_REF_HMAC_KEY", "dev-hmac-key").encode()
