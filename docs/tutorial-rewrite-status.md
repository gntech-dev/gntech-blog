# GNTECH publication approval shortlist

Updated December 3, 2026 following the user's request to consolidate valuable material and discard the rest.

## Four candidates

| PR | Reader outcome | Consolidation |
|---|---|---|
| [#74](https://github.com/gntech-dev/gntech-blog/pull/74) | Deploy email alert delivery and detect failure of the monitoring system independently | Incorporates the useful external-watchdog workflow from #75; replaces the Alertmanager micro-topic sequence |
| [#79](https://github.com/gntech-dev/gntech-blog/pull/79) | Configure off-site PBS sync, independent key access, retention and a real application recovery check | Combines the valuable portions of #77 and #82; retains native operational checks instead of the custom exporter from #80 |
| [#83](https://github.com/gntech-dev/gntech-blog/pull/83) | Deploy a private Gitea/PostgreSQL service and verify recovery after database interruption | Replaces the existing May 18 Gitea article at its published URL; does not add a duplicate deployment article |
| [#93](https://github.com/gntech-dev/gntech-blog/pull/93) | Identify PostgreSQL blockers with native diagnostics and choose a controlled intervention | Keeps the useful operational troubleshooting task; excludes the custom queue/retry series |

This is the final editorial recommendation, not authorization to merge or a claim of live integration testing. Each PR's current body records its exact head, CI evidence and remaining acceptance work.

## Discarded from the publishing queue

Discarded proposals: #73, #75, #77, #80, #82 and #98 after consolidation of the useful sections above. The older #67 toy HTTP readiness lab is also excluded: application-level readiness is covered in the real Gitea/recovery workflows. Their source/history is preserved for reference; do not reopen or recommission them by default.

The 36 previously superseded/deferred PRs remain closed. The published #76 URL remains intact. The old ten-item draft list and audit recommendations are historical plans, superseded by this four-item shortlist.

## Why these four

The shortlisted guides deliver distinct operator outcomes: alert delivery, backup recovery, service deployment and database diagnosis. The discarded proposals either fragment the same workflow, depend on invented fixtures, add a narrow exporter edge case, or repeat existing coverage. A subsection has to earn its place by helping the central task; preserving every old experiment is not an editorial objective.

## Approval boundaries

- Source completeness, configuration explanations, Bash/YAML syntax, metadata, cover assets and normal/draft rendered audits are checked on the exact proposed commits.
- Earlier experimental runtime results do not apply automatically to these combined guides.
- SMTP/provider delivery, two-server PBS recovery, Gitea/database behavior and live PostgreSQL diagnosis remain environment-dependent acceptance checks unless actual evidence is attached.
- Keep the candidates draft while essential integration remains unexecuted. An editorial recommendation and a tested deployment are distinct.
- No PR is merged or auto-merged by this cleanup. Existing published URLs are preserved.

## Future authoring

Maintain this small approval queue. Improve a genuine gap in one of these four candidates rather than creating another daily micro-topic. Do not reopen discarded proposals or duplicate a published tool introduction. A new topic requires a concrete infrastructure reader problem, a complete native workflow, enough distinct value to justify an article, official sources and an honest validation record. Scheduled runs may skip weak topics.
