# ADR-0006: Limit realized-parameter reporting to configured parameters

- Status: Accepted
- Date: 2026-12-10

## Context

An HSR file can contain realized distributions beyond the distributions that have populated parameters in the selected Hydrologic Sampling `.hs` configuration. For example, RainFRA HSR files contain a basin-average precipitation distribution even though its configured distribution parameters are missing. Including that distribution in realization parameter counts produced labels such as `Days7 (+1 more)` and detail rows with no MeanLog, StDvLog, or Skew values.

The complete HSR content remains useful for parsing, provenance, and future analyses, but a realized-parameter table implies that a configured parameter exists for comparison.

## Decision

Realized-parameter summaries, histograms, counts, and detail tables include an HSR distribution only when it matches a configured `.hs` location, distribution family, and duration with at least one populated distribution parameter.

Matching normalizes equivalent distribution-family spellings such as `LogPearsonTypeIII` and `LogPearson3`. Location matching permits an HSR qualifier prefix, such as `BASIN AVERAGE:`, while retaining the configured location identity.

Unconfigured HSR distributions remain in the normalized result inventory. They are excluded only from report tables whose purpose is configured-versus-realized parameter comparison.

## Consequences

- Realization summary counts and `+N more` labels describe only configured parameter distributions.
- Parameter histograms and realized-distribution details no longer show empty rows for unconfigured distributions.
- Inventory and parser diagnostics retain all HSR distributions, so no source data is discarded.
- A future report mode can expose all HSR distributions without changing parser behavior.

## Related reporting decision

The same reporting principle applies when a source contains entries that do not participate in the analysis: keep them in the source and parsed configuration, but omit them from a summary that implies participation. The [Sampling Season Report](0013-use-hsx-for-sampling-season-reporting.md) applies this principle to explicitly zero-probability seasons. This does not change HSR matching or extend the `realized_parameter_scope` setting to the Sampling Season Report.

## Configuration

The accepted default is recorded as:

```toml
[reporting]
realized_parameter_scope = "configured_parameters_only"
```

`all_hsr_distributions` is reserved as an explicit future reporting policy.
