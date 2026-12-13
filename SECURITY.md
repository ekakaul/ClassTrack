# Security Policy

## Supported Versions

Only the latest release on the `main` branch receives security updates and patches.

## Security Architecture & Controls

ClassTrack implements the following baseline safeguards to protect student and faculty attendance records:

- **Credential Storage:** User passwords are hashed using `PBKDF2-HMAC-SHA256` with a 16-byte cryptographic random salt (`secrets.token_hex(16)`) and 100,000 iterations. Raw passwords are never stored or logged.
- **Role-Based Session Isolation:** Teacher (`/dashboard`, `/reports`) and Student (`/student`) portals use separate signed session keys (`teacher_id` vs. `student_id`) via Starlette `SessionMiddleware` (`SameSite=Lax`) and clear session state on login/logout.
- **API Key Protection:** Administrative REST endpoints (`/users/`, `/sessions/`) require a valid `X-API-Key` header verified with constant-time comparison (`secrets.compare_digest`).
- **Data Integrity & Auditability:** Attendance check-ins are constrained at the database level (`UniqueConstraint("user_id", "session_id")`) to prevent duplicate submissions and require explicit faculty verification (`verified = True`).
- **Secrets Management:** Sensitive environment variables (`SECRET_KEY`, `API_KEY`, `TEACHER_PASSWORD`) are loaded from `.env` and excluded from version control via `.gitignore`.

## Deployment Hardening Recommendations

Before deploying ClassTrack outside a local classroom demo environment:

1. Generate strong random values for `SECRET_KEY` and `API_KEY` (`python3 -c "import secrets; print(secrets.token_urlsafe(32))"`).
2. Enforce HTTPS (`https_only=True` on `SessionMiddleware`) so session cookies are encrypted in transit.
3. Replace default demo passwords (`teacher123`, `student123`) before provisioning real student or faculty accounts.

## Reporting a Vulnerability

If you discover a security vulnerability (such as authentication bypass, session fixation, SQL injection, or exposed credentials):

1. **Do not** open a public GitHub issue with exploit details.
2. Report the issue privately via GitHub's **Security → Advisories → Report a vulnerability** tab, or contact the repository maintainer directly.
3. Include steps to reproduce, the affected route or file, and potential impact. You will receive an acknowledgment within 48 hours.
   EOF
