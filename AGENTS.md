# GNTECH Blog authoring instructions

Read `docs/editorial-standard.md`, `docs/publishing-checks.md` and `docs/visual-publishing-standard.md` before authoring or revising articles.

- Teach a relevant infrastructure task with a clear reader outcome, architecture, reproducible setup, explanation, verification and troubleshooting.
- Inspect published articles and open PRs before selecting a topic. Prefer improving existing coverage over duplicating it.
- The editorial reset for PRs #73–#119 is documented in `docs/pr-quality-review-2026-12-03.md`. Prioritize its relevant rewrites; preserve useful source material.
- Do not continue the Alertmanager/API-timing or custom PostgreSQL/outbox micro-topic chains by default. Advanced material needs an explicit audience and a deliberate plan.
- A scheduled run does not require a new article. Improve an existing draft or skip a weak topic.
- The approved reset tutorials #74, #79, #83 and #93 are merged and published. Treat them as existing coverage. Do not reopen discarded heartbeat, exporter edge-case, toy readiness or custom queue proposals by default.
- Read `docs/tutorial-rewrite-status.md` as the completed reset record. Resume balanced practical authoring after checking current coverage and open PRs; do not wait on historical approval lists or edit merged PR branches.
- The main workflow must use a real application or native administrative task. Do not replace a deployment with a custom simulator or a large test harness.
- Keep required integration checks explicit. A rewritten article with unexecuted essential deployment steps remains a draft PR even when the Hugo build passes.
- Keep long regression harnesses and fixtures in companion files; keep essential commands and explanations in the article.
- Verify current technical claims using official sources. Distinguish static checks, executed labs and untested integration.
- Use `docker compose`, never `docker-compose`.
- Preserve published URLs. Do not close, delete, merge or enable auto-merge on PRs automatically.
