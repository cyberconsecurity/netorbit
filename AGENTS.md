# CyberCon Network Atlas

## Mission
Extend NetOrbit into a live, evidence-based network
topology, monitoring and troubleshooting platform.
Preserve existing Home Assistant functionality,
visual appearance and backward compatibility.

## Agent Responsibilities
- ChatGPT: architecture, requirements and independent review.
- Codex: development architecture, implementation, testing, remediation and development commits.
- Project owner: scope and production deployment approval.

## Continuous Development
- [ATLAS_PLAN.md](ATLAS_PLAN.md) defines the approved scope through release candidate readiness. Resume from [ATLAS_STATUS.md](ATLAS_STATUS.md).
- Routine implementation, architectural decisions, isolated development dependencies, testing, remediation, commits and development-branch pushes are approved. Continue through milestones without routine phase stops.
- Execute milestones sequentially. After each meaningful milestone, run targeted tests, address defects, update status, commit and push. Run full regression at major integration boundaries and release validation.
- Use synthetic fixtures when authorized live access is unavailable. Record unsupported capabilities and required live acceptance checks.
- Stop only for a genuine blocker, authorization outside scope, usage or context limits, or release candidate readiness. Before a limit, checkpoint and push coherent validated work. Preserve uncommitted work and execution safeguards.

## Git and Deployment
- Work exclusively on feature/network-atlas.
- Verify the active branch before modifying files.
- Never modify, merge into or push to main.
- Never deploy to production without explicit approval.
- Preserve existing functionality and user configuration.
- Commit and push validated changes to the development branch.

## Workspace and Release Retention

- Use `~/Projects/CyberCon-Network-Atlas/netorbit` as the single permanent development checkout. Keep `feature/network-atlas` tracking `origin/feature/network-atlas` and verify that the Git metadata is writable. Reserve temporary worktrees and directories for isolated development or validation.
- Store verified release packages, checksums, installation and rollback instructions, and sanitized validation evidence under `~/Projects/CyberCon-Network-Atlas/local/releases/<version>/`. Record the source and published commits in ATLAS_STATUS.md. Verify archive members against the source tree and verify checksums at the permanent location before declaring the handoff complete.
- Store unpublished work and its recovery instructions under `~/Projects/CyberCon-Network-Atlas/local/recovery/` with owner-only access. Retain recovery data until the work is published or the project owner approves disposal. Retain release artifacts, rollback material and protected backups until the project owner approves pruning.
- After every release candidate handoff, compare temporary checkout state with the fetched development branch and preserve unique work and required evidence. Check branches, reflogs, stashes, tracked and untracked files, linked worktrees, alternate object stores, active processes and mounts before retiring any checkout. Move a dirty checkout to owner-only recovery when its exact state still needs to be retained. Remove obsolete directories only after verifying that their work and validation evidence are recoverable. Keep reusable dependency caches, browser binaries and Python runtimes. Record any cleanup exceptions and their paths in the handoff.

## Architecture
- Extend existing NetOrbit architecture before adding components.
- Prefer deterministic discovery and correlation over AI inference.
- Keep physical, logical, virtual, wireless and monitoring
  relationships distinguishable.
- Maintain backward compatibility with existing consumers.
- Preserve existing dashboard layouts and interactions.
- Avoid new dependencies unless technically justified.

## Topology Evidence
- Classify relationships as confirmed, inferred,
  conflicting or unknown.
- Distinguish confirmed protocol adjacency from
  manually verified physical cabling.
- Never treat FDB or ARP observations alone as
  proof of direct physical connectivity.
- Preserve source, timestamp and interface identifiers.
- Preserve conflicting observations rather than
  silently overwriting them.
- Distinguish stale evidence from current observations.
- Never invent missing interfaces or connections.
- Keep monitor and TAP paths separate from forwarding paths.

## Security
- Infrastructure integrations must be read-only by default.
- Apply least privilege and strict SSH host-key validation.
- Never expose credentials, tokens or private topology data.
- Use synthetic data in tests and repository fixtures.
- Store private infrastructure data outside the repository
  under ../local/ when explicitly authorized.
- Never transmit private infrastructure data externally
  without explicit approval.
- Do not modify live infrastructure during development.
- Do not access live infrastructure without authorization, perform destructive operations, or place private infrastructure data in GitHub.
- Release candidate preparation is approved. Production release publication and deployment require separate authorization.

## Execution Efficiency
- Reuse established findings and existing code.
- Inspect only files relevant to the current task.
- Combine investigation and implementation when safe.
- Avoid redundant audits, documentation and agent delegation.
- Do not expand scope without approval.
- Prefer small, independently testable changes.
- Run targeted tests and relevant regression tests.

## Completion Report
Report the release candidate commit and package location, implemented capabilities, test results, known limitations, security findings and outstanding live acceptance requirements. For a checkpoint, report the commit and push status, remaining work and any blocker.
