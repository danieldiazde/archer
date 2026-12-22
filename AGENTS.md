# Working on Archer

## Start with context

1. Check `git status -sb` and the relevant code, recent changes and tests. Preserve unrelated work.
2. Read [current state and handoff](docs/roadmap.md), [vision](docs/vision.md) and the relevant [decision records](docs/decisions/README.md). For research, read the [evidence protocol](docs/research-principles.md) and inspect available prior attempts.
3. Identify the decision being changed and how to verify it. Check what already exists before adding a framework, dependency or parallel implementation. Distinguish a proposal from a committed capability.

## Work with the owner

The owner delegates implementation and wants to learn engineering judgment. Explain consequential trade-offs, alternatives, assumptions and failure modes in plain language. Invite a decision before locking in a material change of direction. Implement routine details, verify them and explain the results. When asked for discussion only, leave the repository unchanged.

## Preserve the boundaries

- Paper only. No brokerage orders, new paid services, production deployment or recurring spend under routine development authority. Avoid exposing credentials, holdings, employer material, licensed feeds or private run state.
- Use the shared typed policy and settlement paths. Keep raw proposals, hard constraints and observed outcomes distinguishable. Never treat future information, an invalid variance floor or missing input as a valid signal.
- Keep frozen studies reproducible. Register new experiments before scoring. Preserve failed attempts. Never rewrite a prior receipt or fill a missed prospective decision retrospectively.
- Keep changes focused. Remove obsolete paths introduced or replaced by the work. Avoid speculative abstractions. Add regression tests for the behavior that matters.

## Finish the handoff

Follow [contribution checks](CONTRIBUTING.md). Inspect the staged diff. Update the roadmap for changed capabilities or priorities, the vision for mandate changes, the change log for notable changes and decisions for lasting trade-offs. Record what was tested, what remains uncertain and the next concrete step. Verify remote checks before merging.

**No self-attribution.** Use neutral branch names. Never add an assistant or tool as an author, contributor, co-author, signer, reviewer or generator in commits, trailers, pull requests, code, documents or artifacts. Verify the configured identity and outgoing metadata. If an automatic signature or identity would violate this, use an authorized clean path or stop before publishing. Never impersonate anyone or remove legitimate human credit. Experimental model identifiers belong in research provenance when required.
