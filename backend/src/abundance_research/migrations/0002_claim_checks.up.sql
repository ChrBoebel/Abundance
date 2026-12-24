-- NULL preserves the distinction between missing detail and zero checked pairs.
ALTER TABLE abundance_research_runs
    ADD COLUMN claim_checks JSONB CHECK (jsonb_typeof(claim_checks) = 'array');
