# ADR-0008: Treat HEC-WAT studies as read-only

- Status: Accepted
- Date: 2026-12-10

## Context

HEC-WAT study directories contain authoritative model configuration, linked model data, and disposable computed results. Editing any file within a study can change model behavior, invalidate provenance, interfere with HEC-WAT, or cause user data loss. Reporting and inspection do not require mutating those sources.

ADR-0007 prevents reports from being written beneath a resolved run directory, but it does not establish a study-wide read-only boundary.

## Decision

`wat-fra-report` treats the selected HEC-WAT study directory and every descendant as read-only.

Supported commands must never create, edit, replace, move, rename, or delete files or directories within the selected study. This includes, but is not limited to:

- `.simulation`, `.hs`, and `.hsr` files
- `wat`, `hs`, `runs`, and linked model directories located within the study
- per-study configuration and metadata
- computed result files

Inventory and validation output may be written to standard output. Persistent reports, manifests, catalogs, copied configuration evidence, caches, and any future generated artifacts must be written outside the study directory.

The default report archive remains the sibling collection established by ADR-0007:

```text
<study-parent>/wat-fra-report/<study>/
```

An explicit output or archive root that resolves to the study directory or any descendant must be rejected before writing. Resolving symlinks and relative path components is required when enforcing this boundary.

This decision governs `wat-fra-report` behavior. It does not prevent HEC-WAT itself or a user from changing the study.

## Consequences

- Running `wat-fra-report` cannot modify the model it is inspecting.
- Generated artifacts remain separate from authoritative model files and disposable results.
- A user cannot opt into writing a report beneath the study, even outside `runs`.
- Workflows must choose a sibling or otherwise external archive root.
- Features that would intentionally repair, migrate, or rewrite a HEC-WAT study require a separate tool and a superseding architecture decision; they must not be added silently to `wat-fra-report`.

## Configuration

The invariant is recorded as:

```toml
[archive]
study_guard = "reject"
```

A study-level override cannot weaken this invariant.
