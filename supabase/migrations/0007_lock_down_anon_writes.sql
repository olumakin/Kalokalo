-- Lock down ledger writes for existing Supabase projects.
--
-- Public pages use the anon/publishable key for SELECT only. The app's
-- server-side write path uses SUPABASE_SERVICE_ROLE_KEY or
-- SUPABASE_SECRET_KEY, which bypasses RLS. Remove every historical anon
-- INSERT policy, including the temporary shared-secret policy names.

ALTER TABLE predictions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "Allow anon insert" ON predictions;
DROP POLICY IF EXISTS "Allow anon insert with secret" ON predictions;

ALTER TABLE settlements ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "Allow anon insert" ON settlements;
DROP POLICY IF EXISTS "Allow anon insert with secret" ON settlements;
