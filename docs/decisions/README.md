# Architecture decision records

These records document parser, discovery, and reporting choices that affect what reports show and how they present it.
They are intentionally versioned so later evidence can supersede a decision without
removing its history.

## Status values

- **Proposed**: under consideration
- **Accepted**: current behavior
- **Superseded**: replaced by a later ADR
- **Deprecated**: retained for compatibility but no longer recommended

## Index

- [ADR-0001: Explicit simulation selection](0001-explicit-simulation-selection.md)
- [ADR-0002: Separate configuration and realized-result authorities](0002-source-authority.md)
- [ADR-0003: Report configured and present run scope](0003-configured-and-present-scope.md)
- [ADR-0004: Resolve run paths from metadata before convention](0004-run-path-resolution.md)
- [ADR-0005: Preserve complete hydrologic sampling structure](0005-preserve-sampling-structure.md)
- [ADR-0006: Limit realized-parameter reporting to configured parameters](0006-limit-realized-parameter-reporting.md)
- [ADR-0007: Archive reports by model-state fingerprint outside run directories](0007-archive-reports-by-model-state.md)
- [ADR-0008: Treat HEC-WAT studies as read-only](0008-treat-hec-wat-studies-as-read-only.md)
- [ADR-0009: Validate report inputs before generation](0009-preflight-report-inputs.md)
- [ADR-0010: Preserve source bytes for round-trip verification](0010-preserve-source-bytes-for-round-trip-verification.md)
- [ADR-0011: Use HSR for current Monte Carlo reporting](0011-use-hsr-for-current-monte-carlo-reporting.md)
- [ADR-0012: Version and isolate report types](0012-version-and-isolate-report-types.md)
- [ADR-0013: Use HSX for sampling-season reporting](0013-use-hsx-for-sampling-season-reporting.md)
- [ADR-0014: Read aggregate DSS paired data through a narrow read-only adapter](0014-read-aggregate-dss-paired-data.md)
- [ADR-0015: Name report entrypoints after report products](0015-name-report-entrypoints-after-report-products.md)
- [ADR-0016: Isolate native DSS access with disposable copies](0016-isolate-native-dss-access-with-disposable-copies.md) (Proposed)
- [ADR-0017: Keep report tables concise](0017-keep-report-tables-concise.md)

When changing behavior, add a new ADR and mark the old record as superseded instead
of rewriting the original rationale.
