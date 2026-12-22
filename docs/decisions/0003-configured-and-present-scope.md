# ADR-0003: Report configured and present run scope

- Status: Accepted
- Date: 2026-12-10

## Context

Simulation attributes such as `NumRealizations` and `NumLifeCycles` describe the
configured run. A study may retain only a completed subset of its run folders, or a
run may be partial.

## Decision

Inventory reports both configured totals and discovered results. Result state is
tracked progressively as folder present, HSR present, HSR parseable, events present,
and complete. The initial minimum completion rule is a parseable HSR containing at
least one valid event.

Lifecycle numbering is discovered from metadata and folders. The parser does not
assume globally sequential numbering or a fixed count per realization.

## Consequences

Missing results remain visible without preventing useful analysis of completed data.
Stronger completion rules can later supersede the initial rule.

## Configuration

- `inventory.run_scope = "configured_and_present"`
- `inventory.completion_rule = "parseable_hsr_with_events"`
