## What changes for the reader?

Describe the concrete problem, the resulting guide or behavior, and the scope.

- Reader and real task:
- Working end state / acceptance transaction:
- Existing coverage and overlapping PRs:
- Why this is a separate tutorial rather than a subsection or update:
- Relevant infrastructure topic and portfolio variety:

Prefer native capabilities and real applications. Put long fixtures and test
harnesses in complete companion files. During the queue reset, identify the
canonical tutorial in `docs/tutorial-rewrite-status.md` and update its branch.

## Validation evidence

List commands or checks that actually ran and their results. Distinguish build,
syntax/configuration validation, and runtime or hardware tests. Link the CI run
or preview when available.

## Remaining limits

State unverified behavior and relevant version/hardware assumptions. If all
applicable checks are complete, say which evidence supports that conclusion.

## Publication and editorial review

- [ ] Publication-ready articles use `draft: false` / `draft = false`; unfinished work stays in a draft PR.
- [ ] Procedural guides explain prerequisites, verification and recovery as applicable.
- [ ] The central workflow is complete and its configuration choices are explained.
- [ ] No unsupported runtime-success claim; essential untested integration remains a draft PR.
- [ ] Companion files are present and their meaningful local tests ran where applicable.
- [ ] Topic relevance and overlap were reviewed against the current editorial plan.
- [ ] Verification notes distinguish observations from proposed examples.
- [ ] Visuals have meaningful alt text; generated illustrations are identified.
- [ ] Related-guide links and any language pairing are correct.
- [ ] Consolidated or moved articles preserve old URLs where applicable.
- [ ] CI and available desktop/mobile previews have been reviewed, or gaps are stated above.

Mark only items actually checked. Explain non-applicable items rather than
claiming they were tested. Merging is the owner's publication decision.
