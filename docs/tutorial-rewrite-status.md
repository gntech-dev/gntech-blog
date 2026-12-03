# Practical tutorial rewrite status

Updated: December 3, 2026. Implements the editorial review of PRs #73–#119.

## Written rewrites

Ten complete written tutorials now replace the earlier narrow labs on their original PR branches. Existing article filenames and cover bytes are preserved. These are draft PRs pending operational acceptance, not published or runtime-certified deployments.

| PR | Practical tutorial | Current reviewed rewrite head | Integration acceptance still required |
|---|---|---|---|
| [#74](https://github.com/gntech-dev/gntech-blog/pull/74) | Deploy Prometheus Alerts That Reach Your Inbox | `19a64fe0a5222856cafa0e02b2a5f6c2ac33d302` | Selected images, SMTP delivery, real target failure/recovery and state preservation |
| [#75](https://github.com/gntech-dev/gntech-blog/pull/75) | Add Independent Outage Detection to Your Monitoring Server | `4ad4117b40d10f2970be90caf883c2976e6f67cf` | Two accepted outside check-ins, monitor interruption and independent warning/recovery |
| [#73](https://github.com/gntech-dev/gntech-blog/pull/73) | Monitor a Linux Log Pipeline with Alloy, Loki and a Persistent Heartbeat | `80a96284254f89168577ceb82342b49a9623cbc1` | Alloy → Loki → Grafana firing, no-data/error and recovery delivery; rotation |
| [#77](https://github.com/gntech-dev/gntech-blog/pull/77) | Recover Encrypted Proxmox Backups Without Your Primary SSO | `8ef24372d88f90c5bbf1ef03298bbc59f4667d77` | Independent PBS access, encrypted archive recovery and both key generations |
| [#79](https://github.com/gntech-dev/gntech-blog/pull/79) | Configure Off-Site Proxmox Backup Sync, Retention and Restore Verification | `a94af43057231a687d6ab5f224fd78952e5ff9c9` | Two-PBS pull, inventory/filter checks, retention preview and isolated restore |
| [#82](https://github.com/gntech-dev/gntech-blog/pull/82) | Restore a Proxmox Service and Measure When Users Can Use It | `b04130d9bf06f486b47a6a3988affb2e0c6eb387` | Isolated real guest restore, independent login and verified Gitea repository data/timing |
| [#83](https://github.com/gntech-dev/gntech-blog/pull/83) | Deploy a Private Gitea Service with PostgreSQL and Test Database Recovery | `540780e6099fe7b3be0f66382808e5f227b4ff97` | Selected Gitea/PostgreSQL images, install, real repository and database interruption/replacement |
| [#93](https://github.com/gntech-dev/gntech-blog/pull/93) | Find and Resolve PostgreSQL Lock Waits Without Restarting the Server | `7212935b827756936d5a6035a22034db5d8d393b` | Live read-only blocker observation and optional isolated reproduction |
| [#98](https://github.com/gntech-dev/gntech-blog/pull/98) | Alert When a Healthy Node Exporter Stops Publishing Required Metrics | `19d15c7a0c252a87dae1e545f61845a7f3e43e5f` | Actual exporter presence/drop/down/discovery tests and notification recovery |
| [#80](https://github.com/gntech-dev/gntech-blog/pull/80) | Monitor Off-Site PBS Freshness and the Last Verified Restore | `5c4e938f4966cc2e86c9a28feddee294202ce584` | Actual PBS ACL/TLS/query, systemd timer, exporter/rule delivery and canary restore |

## Queue disposition

All 46 unmerged article PRs from the audit are draft. The source of superseded proposals is preserved on its original branch and in history. Their concepts are incorporated where they support a practical workflow; the large historic harnesses are not copied wholesale into the core tutorials.

| Original PRs | Main tutorial destination | Status |
|---|---|---|
| #78 | #77 | Key-generation/recovery workflow incorporated; old proposal retained in draft |
| #81 | #80 | Restore evidence integrated with off-site freshness; companion hash verification supplied |
| #84 | #83 | Database container replacement and application reconnection incorporated |
| #99–#119 | #74 | Main-feed micro-topic sequence superseded by the complete alerting tutorial; optional deep timer/scheduling fixtures remain archived in draft proposals |
| #85–#92, #94–#97 | Advanced backlog | Deferred; do not continue this chain by default |
| #76 | Existing published URL | Preserved without change |

The original audit proposed separate advanced scheduling and Alertmanager-maintenance guides. The implementation keeps maintenance essentials in #74 and leaves deep scheduling research in the preserved drafts, reducing the immediate queue to ten practical tutorials. This is an intentional scope consolidation, not a claim that every old experiment was rewritten or reexecuted.

## Validation record

- Ten rewritten article sources: front matter, existing covers, Bash syntax, embedded YAML and diff whitespace checked locally.
- Nine existing publication-guard unit tests passed locally.
- Eight PBS companion tests passed locally: exact group selection, empty inventory, invalid/future timestamps, failed query replacing previous success, malformed inventory, matching restore evidence, mismatch preserving old evidence, unsafe/empty baselines rejected.
- Existing real cover files decoded and inspected together; no cover replacements or invented screenshots.
- Publishing CI and normal/draft Hugo rendered audits are checked on each exact rewrite head. Check each PR's current validation summary for run IDs and final status.
- Local Hugo and product runtimes are unavailable. No local Hugo build, Docker/Gitea/PostgreSQL deployment, PBS restore, SMTP delivery, external watchdog delivery or production operation is represented as executed.
- Original publication claims in earlier commits do not automatically apply to these rewritten workflows.

## Future authoring

Continue the ten canonical PR branches above. Improve the actual tutorial or run a meaningful available acceptance check; do not generate another feature-level sequel because a runtime dependency is unavailable. Read the editorial standard and current PR head before editing. Keep the required integration gap explicit and retain draft status until essential acceptance evidence is available.

A new commission must clear reader relevance, complete end state, overlap and portfolio-variety gates. Native features and real applications come first. Prefer a configuration explanation, a useful troubleshooting decision and a bounded verification step over hundreds of lines of custom test code.

No old PR was closed, deleted or merged in this reset. Publication remains the user's merge decision.
