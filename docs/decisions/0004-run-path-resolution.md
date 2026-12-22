# ADR-0004: Resolve run paths from metadata before convention

- Status: Accepted
- Date: 2026-12-10

## Context

Simulation names, F-parts, model-alternative names, and sanitized run-folder names
are related but not necessarily identical.

## Decision

Resolve run directories in this order:

1. Paths recorded by simulation metadata, including `SimulationEvent`, `pdcFileName`,
   and `SrcFile`.
2. Agreement among multiple metadata references.
3. The conventional `runs/<alternative>/<simulation>` structure as a fallback.

Name sanitization is never the first source. Inference and conflicting metadata create
validation findings and are included in report provenance.

## Consequences

Discovery follows the paths HEC-WAT recorded while retaining compatibility with
studies that lack complete metadata.

## Configuration

`discovery.run_path_source = "metadata_then_convention"`
