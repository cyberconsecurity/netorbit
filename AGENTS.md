# CyberCon Network Atlas

## Mission
Extend NetOrbit into a live, evidence-based network
topology, monitoring and troubleshooting platform.
Preserve existing Home Assistant functionality,
visual appearance and backward compatibility.

## Agent Responsibilities
- ChatGPT: architecture, requirements and independent review.
- Codex: implementation, testing and development commits.
- Project owner: scope and production deployment approval.

## Git and Deployment
- Work exclusively on feature/network-atlas.
- Verify the active branch before modifying files.
- Never modify, merge into or push to main.
- Never deploy to production without explicit approval.
- Preserve existing functionality and user configuration.
- Commit and push validated changes to the development branch.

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

## Execution Efficiency
- Reuse established findings and existing code.
- Inspect only files relevant to the current task.
- Combine investigation and implementation when safe.
- Avoid redundant audits, documentation and agent delegation.
- Do not expand scope without approval.
- Prefer small, independently testable changes.
- Run targeted tests and relevant regression tests.

## Completion Report
Report only:
- Changes implemented.
- Files modified.
- Tests executed and results.
- Remaining risks, blockers or limitations.
- Commit SHA and push status.

Stop after completing the assigned task.
