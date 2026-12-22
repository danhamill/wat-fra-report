# HEC-WAT terminology used in these reports

This guide follows the [HEC-WAT User Manual glossary](https://www.hec.usace.army.mil/confluence/watdocs/watug/important-terminology-glossary). It focuses on distinctions that matter when selecting a simulation or interpreting a report.

## Study and simulation setup

| Term | Meaning in these docs |
| --- | --- |
| **Study** | The HEC-WAT project directory containing configuration, models, and results. The package treats it as read-only. |
| **Study alternative** (WAT alternative) | A watershed condition or set of measures, such as existing conditions or a proposed project. Use this term when discussing the watershed as a whole. |
| **Model alternative** | A configuration of one component program for particular inputs and parameters. The **Hydrologic Sampler model alternative** is the specific sampler configuration linked by the simulation, not the study alternative. |
| **Analysis period** | The configured time span paired with a study alternative to define a simulation. In an FRA compute, its length sets the lifecycle length. It is not a sampled event's hydrograph window. |
| **Simulation** | A study alternative paired with an analysis period, using selected model alternatives and their linkages. In CLI examples, `--simulation` selects the corresponding `.simulation` file, not a study or model alternative by itself. |
| **Program order** / **model linking** | Program order specifies the sequence of plugins. Model linking specifies which model output supplies a downstream model input. |
| **Common computation point (CCP)** / **data location** | A CCP is a named point in the study schematic used to coordinate data exchange. A data location is an input or output endpoint exposed by a model alternative. A sampler location name or DSS label alone does not establish that it is a CCP. |

## FRA sampling and report scope

| Term | Meaning in these docs |
| --- | --- |
| **Flood Risk Analysis (FRA)** | The HEC-WAT compute type that uses nested Monte Carlo sampling to distinguish knowledge uncertainty from natural variability. The package reports on existing outputs; it does not perform the compute. |
| **Realization** | One outer-loop draw for parameters assigned **knowledge uncertainty**. For the Hydrologic Sampler, a realization-specific frequency curve is an example. |
| **Lifecycle** | A group of events used to represent processes or metrics over a sequence of events or years. Multiple lifecycles within a realization do not imply multiple outer-loop draws. |
| **Event** | An inner-loop unit of the FRA compute representing a pass through the model sequence, such as a storm, flood, season, or water year. The sampler's event record describes the hydrologic input, not proof that every downstream model ran. **Natural variability** describes variation among events conditional on a realization. |
| **Time window** | The start and end of a compute interval, which can vary by model. In the Sampling Season Report, name the specific interval: the configured season, the HSX water-year sampling window, or the event hydrograph start and end. The sampled event date is a point in time, not a window. |

## Probabilities and output variables

- **Exceedance probability** is the chance of reaching or exceeding a specified magnitude. Use **annual exceedance probability (AEP)** when the basis is explicitly annual. For example, a 1% AEP corresponds to a 100-year return period; it does not mean the event occurs on a 100-year schedule. An unweighted fraction of sampled events in a probability bin is not an AEP estimate.
- An **output variable** is a model-declared scalar outcome for an event, such as peak reservoir elevation. `Output Variable` is also an exact HEC-DSS record label for event/lifecycle values. A frequency curve summarizes magnitude against probability; it is not itself a single event value. **Output Variable Report** is the package's report title, not a DSS record type.

For format and pathname details, see [HEC-WAT DSS paths and run folders](hec-wat-dss-paths.md). For the distinction between sampler and downstream results, see the [Hydrologic Sampler Statistics Report guide](reports/hydrologic-sampler-statistics.md).
