## Summary
<!-- Describe what this PR changes and why -->

## Preview / Verification
- [ ] Tested locally (`npm run dev` or `docker compose up`)
- [ ] Checked Cloudflare Pages PR Preview URL (for `web/` changes)
- [ ] Ran backend `pytest` (for `backend/` changes)

## Safety & Isolation Checklist
- [ ] No hardcoded secrets, API keys, or personal `.env` values
- [ ] Any new backend DB tables/queries enforce strict `tenant_id` scoping (+ Alembic migration & PostgreSQL RLS if tenant-owned)
- [ ] No fake/mock fallbacks on real trading, risk, or LLM failure paths
