# ADR-0002: Separate configuration and realized-result authorities

- Status: Accepted
- Date: 2026-12-10

## Context

The simulation links to a Hydrologic Sampling model alternative. Its `.hs` file
contains configured hydrologic inputs. Each run-specific `.hsr` file records sampled
parameters and generated events for one realization and lifecycle result.

## Decision

- `.simulation` is authoritative for simulation metadata and model-alternative linkage.
- `HydrologicEventAlt/ModelAlternative` identifies the controlling sampler.
- `.hs` is authoritative for configured seasons, locations, durations, distributions,
  particular probabilities, uncertainty settings, and shape sets.
- `.hsr` is authoritative for realized distribution parameters and generated events.
- The filesystem is authoritative for which result artifacts are presently available.

Configured and realized values remain separate in the normalized model. They may be
compared, but one does not overwrite the other.

## Consequences

Reports can explain both the intended hydrology and what was sampled. Missing or
inconsistent sources become validation findings rather than implicit defaults.
