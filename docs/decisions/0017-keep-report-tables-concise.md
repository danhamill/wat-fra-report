# ADR-0017: Keep report tables concise

- Status: Accepted
- Date: 2026-12-21

## Context

Repeating the same information on every row makes a report table wider without helping readers compare rows. In the Sampling Season Report, sampling-window bounds recur across events, and the selected hydrograph timing filter already tells readers why each event is listed.

## Decision

Use table columns for information that identifies a row, supports comparison, or is needed to interpret that row. If a value applies to the whole table, or to all rows in the current filter selection, convey it once above the table in explanatory text, a summary, a labeled filter, or a graphic. When the selection changes, any selection-dependent context must update with it.

Keep row-specific values when they vary and omitting them would obscure a meaningful difference. Do not replace a group summary with values taken from an arbitrary individual event.

## Consequences

- In the Sampling Season Report, the sampling-window summary shows the distinct bounds above the filtered event table. The timing selector states the condition, so the table need not repeat it on each row.
- This is a presentation rule. It does not remove data from the inputs, parsed results, or calculations. It complements [ADR-0006](0006-limit-realized-parameter-reporting.md), which determines what belongs in a particular summary rather than where to display it.
