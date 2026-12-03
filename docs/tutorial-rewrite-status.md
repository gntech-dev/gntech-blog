# GNTECH publication approval shortlist

Updated December 3, 2026 following the user's request to consolidate valuable material and discard the rest.

## Approved and published tutorials

| PR | Reader outcome | Consolidation |
|---|---|---|
| [#74](https://github.com/gntech-dev/gntech-blog/pull/74) | Deploy email alert delivery and detect failure of the monitoring system independently | Incorporates the useful external-watchdog workflow from #75; replaces the Alertmanager micro-topic sequence |
| [#79](https://github.com/gntech-dev/gntech-blog/pull/79) | Configure off-site PBS sync, independent key access, retention and a real application recovery check | Combines the valuable portions of #77 and #82; retains native operational checks instead of the custom exporter from #80 |
| [#83](https://github.com/gntech-dev/gntech-blog/pull/83) | Deploy a private Gitea/PostgreSQL service and verify recovery after database interruption | Replaces the existing May 18 Gitea article at its published URL; does not add a duplicate deployment article |
| [#93](https://github.com/gntech-dev/gntech-blog/pull/93) | Identify PostgreSQL blockers with native diagnostics and choose a controlled intervention | Keeps the useful operational troubleshooting task; excludes the custom queue/retry series |

The user reviewed and approved all four tutorials, and PRs #74, #79, #83 and #93 are merged. Production master `af4907eb664117a068a06492478191a54822d05d` passed publishing CI and Cloudflare Pages deployment. All four public article URLs were directly checked and returned HTTP 200 with their revised titles. This verifies publication, not the infrastructure procedures themselves.

The prior pending-approval shortlist is complete. Each merged PR retains its exact head, validation record and stated runtime limits.

## Discarded from the publishing queue

Discarded proposals: #73, #75, #77, #80, #82 and #98 after consolidation of the useful sections above. The older #67 toy HTTP readiness lab is also excluded: application-level readiness is covered in the real Gitea/recovery workflows. Their source/history is preserved for reference; do not reopen or recommission them by default.

The 36 previously superseded/deferred PRs remain closed. The published #76 URL remains intact. The old ten-item draft list and audit recommendations are historical plans, superseded by this four-item shortlist.

## Why these four

The shortlisted guides deliver distinct operator outcomes: alert delivery, backup recovery, service deployment and database diagnosis. The discarded proposals either fragment the same workflow, depend on invented fixtures, add a narrow exporter edge case, or repeat existing coverage. A subsection has to earn its place by helping the central task; preserving every old experiment is not an editorial objective.

## Validation limits after publication

- Source completeness, configuration explanations, Bash/YAML syntax, metadata, cover assets and normal/draft rendered audits are checked on the exact proposed commits.
- Earlier experimental runtime results do not apply automatically to these combined guides.
- SMTP/provider delivery, two-server PBS recovery, Gitea/database behavior and live PostgreSQL diagnosis remain environment-dependent acceptance checks unless actual evidence is attached.
- The owner approved these documentation-based tutorials with their runtime limits stated. Do not invent execution evidence or relabel their procedures as runtime verified.
- The approved PRs were merged by the owner; this publication check did not perform another merge. Existing published URLs are preserved.

## Future authoring

The reset is complete. Resume balanced practical authoring across relevant infrastructure subjects. Treat these four tutorials as published coverage; do not edit their old merged PR branches or wait on the historical shortlist. A genuine improvement to a published guide belongs in a new focused PR. Inspect existing coverage before proposing another tool introduction. Do not reopen discarded proposals or duplicate a published tool introduction. A new topic requires a concrete infrastructure reader problem, a complete native workflow, enough distinct value to justify an article, official sources and an honest validation record. Scheduled runs may skip weak topics.
