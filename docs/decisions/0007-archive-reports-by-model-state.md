# ADR-0007: Archive reports by model-state fingerprint outside run directories

- Status: Superseded by ADR-0012
- Date: 2026-12-10

## Context

HEC-WAT commonly deletes and recreates a simulation's `runs` directory when the model is rerun. A report written beneath that directory is therefore disposable and can disappear with the results it describes. A generation timestamp does not identify the model state: repeated reporting of unchanged results should refer to the same state, while changed configuration or HSR content should create a distinct record.

## Decision

`wat-fra-report` must not write reports or report metadata beneath the resolved run directory. The default archive root is a sibling collection:

```text
<study-parent>/wat-fra-report/<study>/<simulation>/
```

For compatibility after the repository rename, an existing `wat-hydro-reports` sibling is used when the new collection does not exist. Previously archived bundles remain in place.

Each report bundle is identified by a deterministic SHA-256 fingerprint of the selected `.simulation` and `.hs` contents plus every discovered `.hsr` content and its logical realization/lifecycle identity. Absolute paths and file modification times are recorded as provenance but excluded from the fingerprint.

Bundles use this layout:

```text
run-<fingerprint>/
  report.html
  manifest.json
  sources/
    simulation/<selected .simulation>
    sampler/<selected .hs>
```

A completed bundle is immutable. If the same fingerprint is encountered again, the existing bundle is reused rather than rewritten. Explicit output roots that would place a bundle beneath the resolved run directory are rejected.

The manifest records the complete fingerprint, algorithm and scope, tool and schema versions, capture time, effective policy, original source paths, sizes and SHA-256 hashes, configured and present coverage, event count, and validation findings. Configuration sources are copied into the bundle; raw HSR files are not copied.

Each simulation archive maintains `catalog.html` for people and `catalog.json` for automation. These mutable indexes link to all immutable state bundles.

## Consequences

- Reports survive deletion or recreation of `runs`.
- Unchanged model and result content resolves to the same archive regardless of file timestamps or relocation.
- Changed configuration or any HSR content creates a new state bundle.
- Copied configuration and the report remain inspectable after the source run is deleted.
- The manifest proves which HSR contents were analyzed, but the raw HSR data cannot be reconstructed from hashes.
- The archive describes the hydrologic-sampling state consumed by `wat-fra-report`; it is not a snapshot of every input used by the complete HEC-WAT simulation.
- Presentation improvements do not rewrite an existing state bundle. Supporting multiple renderings of one state would require a later versioned-rendering decision.

## Configuration

The accepted defaults are recorded as:

```toml
[archive]
location = "sibling_reports"
identity = "configuration_and_results_sha256"
existing_state = "reuse"
copy_configuration_sources = true
maintain_catalog = true
runs_guard = "reject"
```
