-- Restrict public ledger access to non-sensitive prediction fields.
--
-- Existing projects previously exposed full predictions and settlements
-- through anon SELECT policies. The public app now reads only this view;
-- admin/server code uses the service-role/secret key for base-table reads.

DROP POLICY IF EXISTS "Allow anon select" ON predictions;
DROP POLICY IF EXISTS "Allow anon select" ON settlements;
REVOKE ALL ON TABLE predictions FROM anon, authenticated;
REVOKE ALL ON TABLE settlements FROM anon, authenticated;

CREATE OR REPLACE VIEW public_predictions AS
SELECT
    fixture_id, run_id, match_date, league, home_id, away_id,
    p_home, p_draw, p_away, market_p_draw,
    lambda_val, mu_val, rho_val, entry_source, created_at, window_days
FROM predictions;

GRANT SELECT ON public_predictions TO anon;
