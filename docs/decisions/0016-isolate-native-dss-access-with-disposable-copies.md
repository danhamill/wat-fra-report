# ADR-0016: Isolate native DSS access with disposable copies

- Status: Proposed
- Date: 2026-12-17

## Context

[ADR-0008](./0008-treat-hec-wat-studies-as-read-only.md) requires that the HEC-WAT model directory and its contents remain unchanged. The package may write report artifacts and temporary files outside the model directory. [ADR-0014](./0014-read-aggregate-dss-paired-data.md) checks whether the original DSS changed after native access, but that check cannot prevent a write. The installed `hecdss` API exposes no supported read-only open mode.

## Proposal

- Copy the selected DSS to a unique temporary directory whose resolved path is outside the HEC-WAT model. Pass only the disposable copy to `hecdss`.
- Verify that the copy matches the original and that the original remained stable while the copy was made. If either check fails, or the copy cannot be created outside the model, stop with a diagnostic. Never fall back to opening the original with `hecdss`.
- Use the original path and the verified snapshot hash for report provenance. Close the native handle before removing the temporary directory. Do not retain the DSS copy in the report archive.

## Trade-offs

This isolates native writes from the original but adds a full-file copy, temporary disk usage, and cleanup. It does not coordinate with HEC-WAT writers or guarantee a consistent snapshot of a file being actively changed. Benchmark representative DSS sizes before accepting the proposal.

This proposal does not change current behavior or supersede an accepted ADR.
