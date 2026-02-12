# Vision

## Goal

Build a practical "autonomous software fabric" where a non-programmer can describe a software outcome in chat and the system can:
- Clarify missing requirements.
- Plan implementation steps.
- Execute safe steps automatically.
- Request human approval for risky steps.
- Produce runnable artifacts and test output.

## Product Direction

The platform should support a wide range of requests, from simple apps to large multi-module systems, while remaining:
- explainable,
- policy-controlled,
- locally operable,
- and incrementally extensible.

## User Experience Target

A user should be able to say:
- "Build a calculator"
- "Create a web app for XYZ"
- "Prototype a strategy game clone"

and receive either:
- completed artifacts, or
- clear clarification questions and approval requests.

## Constraints

- Local-first operation is a hard requirement.
- Human-in-the-loop remains available at every high-risk boundary.
- Environment must run on Podman or Docker.
- Runtime access (localhost vs LAN) must be configurable via `BIND_IP`.

## From Vision to Implementation

See:
- [Architecture](02-architecture.md)
- [Components and Rationale](03-components.md)
- [Operations Runbook](07-operations.md)
