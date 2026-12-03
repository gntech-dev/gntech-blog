# GNTECH Blog editorial standard

## Reader and purpose

GNTECH teaches technically capable homelab and small-infrastructure operators how to deploy, integrate, secure, troubleshoot and recover useful systems. Primary subjects include virtualization, networking, storage and backups, identity, containers, monitoring, security operations and local AI infrastructure. Application development can fit when a clear deployed use case supports the reader's work.

Choose a reader outcome before choosing a tool feature. A reader should finish with a working system, a diagnosed problem, a justified design decision or a tested recovery procedure. A new synthetic experiment is not automatically a new article.

## Commissioning gate

Before drafting, record these answers in the PR description:

1. Who is the reader and what concrete problem do they have?
2. What can they do after the tutorial that they could not do before?
3. How does this apply to the blog's infrastructure audience?
4. Which published articles and open PRs cover this outcome already?
5. Why is a separate article warranted rather than an update or a subsection?
6. What supported environment, versions and evidence will establish completion?

Reject weak or repetitive ideas before spending time on covers or lab scaffolding. Search the complete catalog and open PRs. Review the latest 12 proposed posts as a portfolio: do not commission a third article on the same narrow tool/problem within that group unless the user explicitly commissioned a bounded series. Improving existing material is allowed while correcting an imbalanced queue.

A scheduled run is an opportunity to improve the blog, not a quota requiring another new article. Continue an unfinished relevant tutorial, rewrite a useful existing draft, consolidate overlapping material on a review branch, or report that no suitable new topic cleared the gate. Do not silently close superseded PRs.

## Tutorial requirements

Adapt the structure to the problem; avoid identical boilerplate:

- State the problem, intended end state and practical value early.
- Explain the architecture or mechanism before the steps. Include an accurate topology or data-flow diagram when it helps.
- Name prerequisites, supported platforms, relevant versions, credentials/permissions, resource needs and assumptions. Link established installation guides where appropriate, but do not omit the central deployment the title promises.
- Prefer native product capabilities and supported integrations. Explain consequential configuration choices in plain language, including the tradeoffs.
- Provide reproducible steps that build the promised end state. A reader should not have to invent the essential deployment, rule provisioning, service persistence or integration.
- Verify the user-visible result. Distinguish a responding process from correct data, successful authentication from correct authorization, and a backup task from a usable recovery.
- Include likely symptoms, diagnostic commands, expected interpretation and appropriate fixes.
- Cover persistence, secrets, updates and backup/recovery where necessary for the system taught. For destructive or disruptive procedures, make scope and recovery explicit.
- Close with useful operational next steps. Choose a subsequent article from the editorial plan, not automatically from the next edge case exposed by this lab.

Existing posts about a tool are context, not proof that its current deployment behavior or version has been verified.

## Explanations and code

Keep essential commands and configuration in the article and explain what they do. A long code block is justified only when reading it teaches the promised task. Put large Python harnesses, repeated fixtures, unit suites and generated datasets in accompanying repository files with a clear invocation and expected result. Supply all companion files needed to reproduce the work.

Do not replace a normal deployment tutorial with pages of custom code that simulate one product behavior. A short failure drill can be an excellent verification step. A specialized research lab belongs in a deliberately selected advanced article and must justify its narrower audience.

Use English to match the established infrastructure series unless the user requests another language. Use natural prose and descriptive titles. Avoid filler, artificial word targets, repetitive verification disclaimers and keyword-driven variations of the same topic. Use `docker compose`, never `docker-compose`.

## Evidence and versions

Verify changing technical claims against official documentation for the selected versions. Choose a supported current release for a new operational tutorial where possible. An older baseline requires a real compatibility reason and a clear boundary; historical experiments must not dominate the general tutorial queue.

State exactly what was executed and what remains expected or untested. Static parsing, unit tests, local runtime drills, CI builds, actual integration and production observations are different evidence. Never invent screenshots, measurements, credentials or deployment outcomes.

Keep detailed test logs in the PR or companion evidence. In the article, give concise evidence and practical limits. If missing access prevents essential integration testing, retain a draft and state the blocker rather than claiming a complete working deployment.

## Visual and publishing requirements

Follow [publishing-checks.md](publishing-checks.md) and [visual-publishing-standard.md](visual-publishing-standard.md). Use a real PNG/WebP featured image consistent with the established MeshCentral article and a separate precise technical diagram where useful. Inspect the actual images and rendered pages. Conceptual art is not deployment evidence.

Keep existing published URLs. Run the required metadata, unit, normal/draft Hugo, link, asset and diff checks. Distinguish local checks from CI. Passing checks is necessary; it does not approve relevance, readability or tutorial completeness. Never merge or enable auto-merge.

## Queue reset

The implementation status and canonical practical tutorial PRs are tracked in
[tutorial-rewrite-status.md](tutorial-rewrite-status.md). Continue those branches;
do not reopen the retired micro-topic sequence or create duplicate replacement
articles while their core tutorial remains unfinished. A completed written
rewrite and a runtime-verified deployment are separate states.

The [December 3 review](pr-quality-review-2026-12-03.md) covers PRs #73–#119. Its dispositions are proposals for editorial work, not permission to close, delete or merge PRs automatically. Prioritize the relevant existing tutorial rewrites. Consolidation must preserve useful source/assets and explain which PRs it supersedes. Preserve the already-published #76 URL.

The replacement slate is a set of candidate commissions, not a requirement to duplicate existing coverage or endorse unverified current software versions. Recheck overlap and sources before drafting.

## Final editorial review

Before marking an article ready, confirm all of the following:

- The opening promise matches the completed tutorial.
- The topic solves a relevant reader problem and adds enough value to justify its scope.
- A reader can follow the central workflow without creating the missing system themselves.
- The explanation carries the tutorial; code and tests support it.
- Meaningful configuration choices and likely failure modes are explained.
- Claimed results match available evidence, with essential integration still pending kept in draft.
- The article's language, visuals, sources and publishing checks meet the established standards.

If a gate fails, revise or keep the article draft. Do not substitute a longer validation checklist for the missing reader value.
