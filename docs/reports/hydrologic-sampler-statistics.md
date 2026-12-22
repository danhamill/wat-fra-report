# Hydrologic Sampler Statistics Report

This report explains **how the Hydrologic Sampler represented and sampled hydrology for one selected HEC-WAT simulation**. This guide focuses on **Flow Sampling → Correlated Flow Frequency Curves**. The report describes the events supplied to the modeling workflow, not the resulting inundation, damages, or other downstream flood-risk outcomes.

## Where the Hydrologic Sampler fits

The [HEC-WAT Framework](https://www.hec.usace.army.mil/confluence/watdocs/watug/hec-wat-framework) runs a configured sequence of modeling programs and uses explicit links to pass one model's outputs to the next. In that [plugin architecture](https://www.hec.usace.army.mil/confluence/watdocs/watug/hec-wat-framework/plugin-architecture), the Hydrologic Sampler is a **Hydrologic Event Generator**. Depending on its configuration, it can generate flow hydrographs or rainfall hyetographs for a Flood Risk Analysis (FRA) compute.

The [watershed systems approach](https://www.hec.usace.army.mil/confluence/watdocs/watug/hec-wat-framework/watershed-systems-approach) connects those events to models that may represent runoff, reservoir operations, hydraulics, and consequences. An FRA compute need not include every stage; its outputs depend on which models are linked. Sampler results alone cannot explain downstream effects such as how an upstream levee breach changes downstream flows.

## How the sampling works

HEC-WAT's [Flood Risk Analysis](https://www.hec.usace.army.mil/confluence/watdocs/watug/hec-wat-framework/flood-risk-analysis) uses nested Monte Carlo sampling to separate **knowledge uncertainty** from **natural variability**. In [Correlated Flow Frequency Sampling](https://www.hec.usace.army.mil/confluence/watdocs/hsug/latest/correlated-flow-frequency-sampling), those loops have distinct roles:

1. **Across realizations (outer loop) — knowledge uncertainty:** The sampler uses a parametric bootstrap for each configured primary-location flow-frequency curve: it draws a sample using the specified equivalent record length and fits a new curve. All events in that realization use the refitted curves rather than drawing new curves for each event. Multiple lifecycles within a realization are not additional outer-loop draws.
2. **Within a realization (inner loop) — natural variability:** For each event, the sampler draws magnitudes from the realization-specific curves at primary locations. The configured spatial correlations make the relative magnitudes vary together without requiring identical exceedance probabilities at every location. A secondary location's target is a configured ratio of its linked primary location's flow, not a separate frequency-curve draw.

The sampler selects an eligible **shape set**: a group of hydrograph shapes for the same event across inflow locations. Exceedance-probability filters and weights can govern which sets are eligible and how likely they are to be selected. The sampler scales the shape at each location to the target for the specified duration. For example, a `Days7` target is a seven-day average flow, not an instantaneous peak. The sampler draws an event date from the configured flood-season distribution and uses the primary location with the smallest sampled exceedance probability to place the event in time. Other locations' peaks can occur at different times.

## What the report reads

The selected `.simulation` identifies the Hydrologic Sampler model alternative and run. Its linked `.hs` supplies the configured reference, and discovered `.hsr` files supply realization-specific parameters and event records. See [HEC-WAT terminology](../hec-wat-terminology.md) for the distinction between study alternatives, model alternatives, realizations, and lifecycles. The report displays those summaries and reconstructs analytical frequency curves from supported parameter sets. These are curves for individual locations and durations; they do not test whether the sampled events reproduce the configured cross-location correlation matrix. A reported shape-set name identifies the selected templates, not the scaled time series. The report does not rerun the sampler, read hydrograph or hyetograph time series, or evaluate downstream model outputs. Use the [Sampling Season Report](../user-guide.md#5-generate-the-sampling-season-report) for HSX-based timing details. See the [generation instructions](../user-guide.md#3-generate-the-hydrologic-sampler-statistics-report) for the command and archive layout.

## How to read the report

| Question | Where to look | How to interpret it |
| --- | --- | --- |
| Which part of the configured run is represented? | **Run quality** and **Lifecycle summary** | Check for missing or incomplete results before interpreting pooled summaries. Run quality groups findings by severity and code; expand **Finding details** to filter individual records. The pooled row describes parsed events, not events from missing files. |
| How much do the outer-loop draws vary? | **Realization results** and **Analytical frequency curves** | Compare sampled parameters and curves with the configured reference. Curves are reconstructed from complete Log-Pearson III parameter sets; their spread is not a confidence band for downstream flood risk. |
| Do sampled parameters stabilize as more realizations are included? | **Realization parameter convergence** | The running mean follows realization-ID order. Repeated values across lifecycles count once per realization. This is a descriptive check, not a pass/fail test of Monte Carlo convergence. |
| Which events populated the inner loop? | **Lifecycle summary**, **Pooled probability distribution**, and **Event-level data** | Use realization and lifecycle filters for detail. The pooled bins count events by their reported exceedance probability; their fractions are unweighted, not estimates of how often those bins occur in nature. |
| Did a generated event achieve its target magnitude? | **Run quality** and **Event-level data** | A starred HSR row explicitly flags failed scaling. The report warns without blocking generation and shows the attempted target separately from the trailing actual magnitude. An unstarred row does not, by itself, verify that the generated hydrograph achieved the printed magnitude. |

In the convergence and event tables, shared context such as location, distribution, duration, or event type appears above the table instead of in every row. In filterable tables, the context updates with the matching rows; columns return when their values vary again. The event and parameter searches still match values shown as shared context. See [ADR-0017](../decisions/0017-keep-report-tables-concise.md).

## Further reading

Loucks and van Beek, [*Water Resources Systems Planning and Management*](https://unesdoc.unesco.org/ark:/48223/pf0000143430.lo) (UNESCO, 2005), Chapter 9, provides background on Monte Carlo sampling and communicating model uncertainty. It is a general reference, not a specification for HEC-WAT or its file formats.
