# ADR-0001: Explicit simulation selection

- Status: Accepted
- Date: 2026-12-10

## Context

A HEC-WAT study can contain multiple simulation files. Automatically choosing one
can silently mix alternatives, configured run dimensions, and result directories.

## Decision

Commands that operate on simulation results require an explicit simulation selection.
Study inventory commands may list all available simulations without selecting one.

## Consequences

- Reports are reproducible and identify their simulation source.
- The CLI must produce a useful list when selection is missing or ambiguous.
- A future batch command may intentionally iterate over all simulations.

## Configuration

`discovery.simulation_scope = "explicit"`
