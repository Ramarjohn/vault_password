# Password Vault Service (DRF + MySQL)

This is a standalone Django + DRF service for a secure password vault with JWT auth, RBAC, encrypted secrets, access-approval workflow, and audit logging.

## Quick Start (Local)

```bash
cd vault_backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Generate encryption key
python - <<'PY'
from cryptography.fernet import Fernet
print(Fernet.generate_key().decode())
PY

export VAULT_ENCRYPTION_KEY=your_generated_key
export AUDIT_LOG_SECRET=your_audit_secret

python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

API base: `http://localhost:8000/api/v1/`

## Docker

```bash
docker compose -f ../docker-compose.vault.yml up --build
```

## Key Endpoints

- `POST /api/v1/auth/signup` create org + admin
- `POST /api/v1/auth/token` JWT login
- `POST /api/v1/auth/token/refresh` refresh
- `POST /api/v1/auth/logout` blacklist refresh token
- `GET /api/v1/auth/me`
- `GET /api/v1/passwords`
- `POST /api/v1/passwords`
- `POST /api/v1/passwords/{id}/reveal`
- `GET /api/v1/access-requests`
- `POST /api/v1/access-requests`
- `POST /api/v1/access-requests/{id}/approve`
- `GET /api/v1/audit-logs`

Docs:
- `GET /api/v1/schema`
- `GET /api/v1/docs`
- `GET /api/v1/redoc`

## Environment Variables

- `DJANGO_SECRET_KEY`
- `DJANGO_DEBUG`
- `DJANGO_ALLOWED_HOSTS`
- `DB_ENGINE` (`django.db.backends.mysql` for MySQL)
- `DB_NAME`
- `DB_USER`
- `DB_PASSWORD`
- `DB_HOST`
- `DB_PORT`
- `VAULT_ENCRYPTION_KEY` (Fernet key)
- `AUDIT_LOG_SECRET` (HMAC secret for audit log hash chain)
- `ACCESS_REQUEST_DEFAULT_EXPIRY_HOURS`

## Notes

- Passwords are encrypted at rest using Fernet and only decrypted in `reveal`.
- Audit logs are append-only with hash chaining to detect tampering.
- Users are scoped to a single organization; superusers can act across orgs with `org_id`.
