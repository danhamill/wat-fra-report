# ADR-0009: Validate report inputs before generation

- Status: Accepted
- Date: 2026-12-15

## Context

Reports interpret specific model configuration and result sources. A report cannot provide meaningful output when its required inputs are absent, malformed, incompatible, or outside the scope of the explicitly selected simulation.

Allowing generation to continue with unsuitable inputs can create an empty or misleading report, produce a large volume of secondary findings, fail late while archiving, or encourage substitution from another simulation. A model is an indivisible analysis scope; results from another simulation must never be used to complete it.

The Hydrologic Sampler Statistics Report requires `.hsr` realization results. A selected simulation may have a valid `.simulation` and `.hs` configuration and may contain realization or lifecycle directories while still having no `.hsr` files available beneath its metadata-derived run root.

## Decision

Every report type must define an explicit input contract. Before rendering, fingerprinting, archiving, or creating output directories, `wat-fra-report` must run a report-specific preflight check against the explicitly selected simulation and its resolved model scope.

A report input contract identifies:

- Required configuration sources
- Required result source types
- Minimum usable result content
- Compatibility or matching requirements
- Any conditions that prevent the report from being completed

If preflight fails, report generation must stop immediately. The command must:

- Return a nonzero exit code
- Emit a concise, structured diagnostic with a stable error code
- Identify the selected simulation and resolved input scope
- State which expected input or condition was not satisfied
- Record that no report was generated
- Create no report, manifest, catalog, archive bundle, or output directory

Preflight must not search another `.simulation`, run root, model alternative, or result collection for substitute inputs. Inventory and validation commands may still describe incomplete state; report generation has the stricter requirement that its own input contract be satisfied.

The Hydrologic Sampler Statistics Report initially requires at least one `.hsr` file beneath the run root resolved from the selected `.simulation`. When none are present, it returns the stable error code `no-hsr-results` before validation rendering or archive creation.

Future report types must add and test their own preflight contracts as part of their implementation. A generic successful model validation does not replace a report-specific input check.

## Consequences

- Missing report inputs surface before expensive processing or verbose secondary diagnostics.
- Empty or misleading reports are not archived.
- Failed attempts leave no partial report artifacts.
- Each report documents what evidence it requires.
- Reports remain strictly isolated to the explicitly selected simulation and model scope.
- Adding a report requires defining both its renderer and its preflight contract.
- Input requirements can evolve independently for different report types.

## Configuration

Report input contracts are invariants and cannot be weakened by a study-level override.

The current Hydrologic Sampling contract is equivalent to:

```toml
[reporting.preflight.hydrologic_sampler_statistics]
required_result = "hsr"
minimum_files = 1
failure = "reject"
cross_simulation_fallback = false
```
