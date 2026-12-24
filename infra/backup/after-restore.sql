-- Run by restore.sh on the restored database, never on the live one.
-- A copy is older than the live database. Without this, a session that was ended since then, or a
-- code that was used, would work again. Everybody signs in once more.
-- Passwords, suspensions and API keys changed since the copy have to be changed again by hand:
-- docs/runbooks/backups.md.
BEGIN;
UPDATE users SET token_version = token_version + 1;
UPDATE auth_sessions SET revoked_at = now() WHERE revoked_at IS NULL;
UPDATE refresh_tokens SET revoked_at = now() WHERE revoked_at IS NULL;
UPDATE password_reset_tokens SET used_at = now() WHERE used_at IS NULL;
-- The raw events are not in the copy, so the totals of the last days can't be computed again.
UPDATE analytics_days SET closed_at = now() WHERE closed_at IS NULL;
COMMIT;
