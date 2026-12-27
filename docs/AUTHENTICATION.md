# LedgerLens Authentication Architecture (Clerk + FastAPI + PostgreSQL)

LedgerLens uses **Clerk** for user authentication (email/password and Google OAuth) and **FastAPI** JWT verification backed by a PostgreSQL `users` mapping table.

Multi-tenancy, organizations, and role-based access control (RBAC) are intentionally deferred to a subsequent phase.

---

## 1. Architecture Overview

### Frontend (Next.js 16 App Router)
1. `<ClerkProvider>` in `frontend/src/app/layout.tsx` initializes Clerk client state with configured sign-in, sign-up, and post-auth redirect URLs.
2. `frontend/src/proxy.ts` enforces server-side route protection via Clerk's `clerkMiddleware`:
   - Public routes: `/sign-in` (`frontend/src/app/sign-in/[[...sign-in]]/page.tsx`) and `/sign-up` (`frontend/src/app/sign-up/[[...sign-up]]/page.tsx`). Authenticated requests to exact `/sign-in` or `/sign-up` paths redirect to `/dashboard`.
   - Workspace routes (`/`, `/dashboard`, `/documents`, `/reconciliation`, `/anomalies`, `/investigations`, `/settings`) invoke `auth.protect()` and redirect unauthenticated users to `/sign-in`.
   - API proxy routes under `/backend/*` are forwarded to FastAPI (`frontend/next.config.ts`) so FastAPI directly enforces Bearer JWT authentication and returns HTTP `401`/`403` JSON responses.
3. `AuthApiBridge` (`frontend/src/components/auth/auth-api-bridge.tsx`) registers Clerk's `getToken()` with `frontend/src/lib/api-client.ts`, automatically attaching `Authorization: Bearer <token>` on API requests.
4. `DashboardShell` waits for Clerk session readiness before mounting protected workspace views, and `Header` displays the signed-in user's identity (`<UserButton />`, name, email) and an explicit Sign Out button.

### Backend (FastAPI + PyJWT + PostgreSQL)
1. Protected `/api/v1/*` routers require `Depends(get_current_user)` (`backend/app/auth/clerk.py`), while health probes (`/health`, `/health/db`, `/api/v1/health`, `/api/v1/health/db`) remain public.
2. `get_current_user` extracts the Bearer token and delegates verification to `verify_clerk_token`:
   - Fails closed (`HTTP 401`) when Clerk issuer/JWKS configuration is missing, JWKS retrieval fails, tokens are missing/malformed/expired, signatures fail verification, or `alg` is not `RS256`.
   - Fetches and caches Clerk's JWKS keys (`ClerkJWKSClient`) with rotation-aware refresh when an incoming `kid` is absent from cache.
   - Validates `exp`, `nbf`, `iss`, `sub`, and `azp` (against `CLERK_AUTHORIZED_PARTIES` when configured).
   - Validates a verified `email` claim (optionally falling back to the Clerk Backend API `GET /v1/users/{sub}` when `CLERK_SECRET_KEY` is configured server-side).
3. `sync_clerk_user` (`backend/app/services/users.py`) idempotently creates or updates the corresponding row in PostgreSQL `users` keyed by `clerk_user_id` without duplicates under concurrent requests.
4. Inactive users (`users.is_active == False`) are rejected with `HTTP 403`.
5. `GET /api/v1/auth/me` returns the synchronized PostgreSQL user record (`AuthenticatedUserRead`).

---

## 2. Clerk Dashboard Setup

1. Create a Clerk application in the Clerk Dashboard.
2. Under **User & Authentication -> Email, Phone, Username**:
   - Enable **Email address** and **Password** authentication.
   - Require email verification so verified email claims are present.
3. Under **User & Authentication -> Social Connections**:
   - Enable **Google** OAuth and configure your Google OAuth Client ID/Secret (or Clerk's shared dev credentials for local testing).
4. Under **Configure -> Sessions -> Customize session token** (recommended):
   Add email and profile claims so backend requests avoid extra Backend API lookups:
   ```json
   {
     "email": "{{user.primary_email_address}}",
     "email_verified": "{{user.email_verified}}",
     "first_name": "{{user.first_name}}",
     "last_name": "{{user.last_name}}",
     "image_url": "{{user.image_url}}"
   }
   ```
5. Under **Paths / Redirects**:
   - Set Sign-in URL to `/sign-in`
   - Set Sign-up URL to `/sign-up`
   - Set fallback redirect after sign-in/sign-up to `/dashboard`
6. Copy your **Publishable Key**, **Secret Key**, **Issuer URL** (Frontend API URL, e.g. `https://<instance>.clerk.accounts.dev`), and **JWKS URL** (`https://<instance>.clerk.accounts.dev/.well-known/jwks.json`).

---

## 3. Environment Variables

Never commit `.env` or `frontend/.env.local`. Configure values using `.env.example` and `frontend/.env.example`.

### Backend (`.env`)
| Variable | Description |
|---|---|
| `FRONTEND_URL` | Frontend origin used as default CORS origin (e.g. `http://localhost:3000`). |
| `CLERK_ISSUER` | Expected JWT `iss` claim from Clerk (e.g. `https://<your-app>.clerk.accounts.dev`). |
| `CLERK_JWKS_URL` | Clerk JWKS endpoint URL (`https://<your-app>.clerk.accounts.dev/.well-known/jwks.json`). |
| `CLERK_AUTHORIZED_PARTIES` | Comma-separated allowed `azp` origins (e.g. `http://localhost:3000`). |
| `CLERK_SECRET_KEY` | Optional server-side Clerk secret key used only if email claim lookup is needed. Never expose to frontend. |
| `CLERK_JWKS_CACHE_TTL_SECONDS` | JWKS cache lifetime in seconds (default `300`). |
| `CLERK_JWKS_TIMEOUT_SECONDS` | HTTP timeout in seconds for JWKS / Clerk API fetches (default `5.0`). |
| `CORS_ALLOWED_ORIGINS` | Comma-separated allowed CORS origins (defaults to `FRONTEND_URL`). |

> When `APP_ENV=production`, backend startup raises an error if `CLERK_ISSUER`, `CLERK_JWKS_URL`, or `CLERK_AUTHORIZED_PARTIES` are omitted. In development, missing Clerk configuration logs a startup warning and still fails closed (`401`) for protected API calls.

### Frontend (`frontend/.env.local`)
| Variable | Description |
|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | Backend FastAPI base URL (e.g. `http://localhost:8000`). |
| `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` | Clerk publishable key (`pk_test_...` / `pk_live_...`). |
| `CLERK_SECRET_KEY` | Clerk server secret key (`sk_test_...` / `sk_live_...`) used by `src/proxy.ts`. Never prefixed with `NEXT_PUBLIC_`. |
| `NEXT_PUBLIC_CLERK_SIGN_IN_URL` | `/sign-in` |
| `NEXT_PUBLIC_CLERK_SIGN_UP_URL` | `/sign-up` |
| `NEXT_PUBLIC_CLERK_AFTER_SIGN_IN_URL` | `/dashboard` |
| `NEXT_PUBLIC_CLERK_AFTER_SIGN_UP_URL` | `/dashboard` |

---

## 4. Database Migrations & Running Locally

Apply migrations to PostgreSQL:
```bash
cd backend
alembic upgrade head
```

Start backend and frontend:
```bash
# Terminal 1 (backend)
cd backend
uvicorn app.main:app --reload

# Terminal 2 (frontend)
cd frontend
npm run dev
```

---

## 5. Testing Authentication

Automated tests mock RSA JWKS keys and Clerk UI hooks so they never require live Clerk credentials in CI:

```bash
# Backend authentication and migration tests
cd backend
pytest tests/test_auth.py tests/test_migrations.py

# Frontend authentication, TypeScript, lint, and build checks
cd frontend
npx tsc --noEmit
npm test
npm run lint
npm run build
```
