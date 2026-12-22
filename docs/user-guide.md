# wat-fra-report user guide

`wat-fra-report` reads HEC-WAT studies and results without modifying them. It links one explicitly selected WAT simulation to the inputs required by a named report, validates those inputs, and writes a durable self-contained report archive outside the disposable `runs` directory. Reports independently consume Hydrologic Sampling HSR results, HSX event timing, or aggregate DSS paired data.

## What the tool reads

| Source | Purpose |
| --- | --- |
| `.simulation` | Simulation identity, configured realization/lifecycle counts, model-alternative linkage, compute state, and run-path metadata |
| `.hs` | Configured seasons, locations, distributions, durations, parameters, shape sets, and particular probabilities |
| `.hsr` | Realization-specific distributions, exceedance probabilities, and generated hydrologic events for one lifecycle |
| `.hsx` | Structured sampled event dates, sampling windows, hydrograph bounds, shape sets, and event provenance |
| Aggregate `.dss` | Declared `Frequency`, `Frequency Thin`, and `Output Variable` paired-data results |
| Filesystem | Realization and lifecycle results that are currently present |

The tool never treats missing result folders as completed work. Configured scope and present scope are reported separately.

The architectural rationale is recorded in [the decision log](./decisions/README.md).

## Requirements and installation

Requirements:

- Windows
- Python 3.11 or newer
- [`uv`](https://docs.astral.sh/uv/) for the recommended setup
- A HEC-WAT study with a `.simulation` file and Hydrologic Sampling inputs/results

From the repository root:

```powershell
uv sync
uv run wat-fra-report --help
```

`uv sync` creates or updates the local `.venv` and installs `wat-fra-report`. Commands in this guide use `uv run wat-fra-report`, which works without manually activating the environment. After activating `.venv`, the shorter `wat-fra-report` command is equivalent.

## Expected study layout

A typical study resembles:

```text
RainFRA\
|-- wat\
|   `-- sims\
|       `-- RainFRA.simulation
|-- hs\
|   `-- RainFRA.hs
`-- runs\
    `-- Existing_Conditions\
        `-- RainFRA\
            |-- realization 1\
            |   `-- lifecycle 1\
            |       `-- Hydrologic Sampling\
            |           `-- RainFRA.hsr
            `-- realization 2\
```

Run-root discovery uses paths recorded in the selected `.simulation`. Folder naming conventions are used for realization and lifecycle identity, not to choose a simulation automatically.

## Selecting a simulation

Run the examples from the repository root. This guide assumes the study folder is next to the repository; set `$Study` and `$Simulation` for your study.

```powershell
$Study = "..\RainFRA"
$Simulation = "RainFRA"
```

Every inventory, validation, and report command requires `--simulation`. It accepts three forms:

```powershell
# Name: resolves to <study>\wat\sims\RainFRA.simulation
--simulation RainFRA

# Path relative to the study
--simulation "wat\sims\RainFRA.simulation"

# Absolute path, resolved locally
--simulation (Resolve-Path -LiteralPath (Join-Path $Study 'wat\sims\RainFRA.simulation')).Path
```

A simulation pairs a study alternative (a watershed condition) with an analysis period. It selects the component model alternatives and how they are linked. Explicit selection prevents a report from using results for a different simulation, even if it shares the same study alternative. See [HEC-WAT terminology](hec-wat-terminology.md).

## Command workflow

The normal workflow is:

1. Inventory the selected simulation when diagnosing discovery or parsing.
2. Validate run quality.
3. Generate and open the HTML report.

### Optional: verify lossless parsing

```powershell
uv run wat-fra-report verify-roundtrip --study $Study --simulation $Simulation
```

This read-only check parses and serializes the explicitly selected `.simulation`, its referenced `.hs`, and every `.hsr` and `.hsx` file present beneath its metadata-derived run root. Success means the semantic parser completed and serialization returned the exact original bytes, including encoding, line endings, whitespace, and unknown content. It creates no files and never searches another simulation for inputs.

The default JSON output includes counts and failures only. Add `--verbose` to list every checked path, encoding, input and output SHA-256 hash, and byte-equality result. Serialization returns the retained source bytes; it does not rebuild the file from parsed values or verify that those values are correct.

### 1. Create an inventory

```powershell
uv run wat-fra-report inventory --study $Study --simulation $Simulation
```

Inventory output is JSON and can be large because it includes one summary entry for every lifecycle. Redirect it when it will be inspected by another tool:

```powershell
uv run wat-fra-report inventory --study $Study --simulation $Simulation |
    Set-Content -Encoding utf8 ".\RainFRA-inventory.json"
```

Useful top-level sections:

- `configured_realizations` and `configured_lifecycles`: values from `.simulation`
- `hydrologic_sampler_configuration`: normalized `.hs` configuration
- `present_results`: discovered lifecycle summaries
- `coverage`: configured, present, and complete counts

Individual event rows are intentionally omitted from inventory JSON. Event counts, distributions, completion state, findings, and source paths remain available.

### 2. Validate the run

```powershell
uv run wat-fra-report validate --study $Study --simulation $Simulation
```

Validation checks:

- Simulation compute-error and computed state
- Configured-versus-present realization and lifecycle coverage
- Missing, duplicate, malformed, or empty HSR results
- Declared versus parsed event counts
- Duplicate realization/lifecycle identities
- HSR sampler name versus the configured sampler alternative

Example result:

```json
{
  "coverage": {
    "configured_realizations": 333,
    "present_realizations": 20,
    "configured_lifecycles": 6660,
    "present_lifecycles": 400,
    "complete_lifecycles": 400
  },
  "quality": {
    "is_valid": true,
    "errors": 0,
    "warnings": 2,
    "information": 1
  }
}
```

Coverage differences are warnings because a user may intentionally retain or compute only part of a configured simulation. Parse failures, compute errors, conflicting identities, and sampler mismatches are errors.

The process exit code is `0` when no validation errors exist and `1` when errors exist. PowerShell automation can enforce this:

```powershell
uv run wat-fra-report validate --study $Study --simulation $Simulation
if ($LASTEXITCODE -ne 0) {
    throw "wat-fra-report validation failed"
}
```

### 3. Generate the Hydrologic Sampler Statistics Report

```powershell
uv run wat-fra-report report hydrologic-sampler-statistics --study $Study --simulation $Simulation
```

The report type is explicit because each report owns an independent input contract and renderer. Before creating an archive, `hydrologic-sampler-statistics` verifies that the metadata-derived run root for the selected simulation contains at least one `.hsr` file. If none are available, it exits with code `1`, emits the concise `no-hsr-results` error as JSON, and creates no report. It never searches another simulation for substitute results.

Generated files are never placed in the disposable `runs` directory. The default archive collection is a sibling of the study:

```text
<study-parent>\wat-fra-report\<study>\<simulation>\
|-- catalog.html
`-- hydrologic-sampler-statistics\
    |-- catalog.html
    |-- catalog.json
    `-- run-<bundle-fingerprint>\
        |-- report.html
        |-- manifest.json
        `-- sources\
            |-- simulation\<selected .simulation>
            `-- sampler\<selected .hs>
```

The simulation-level `catalog.html` groups archives by a model-state fingerprint derived from the selected `.simulation`. It links directly to the newest available report of every type for that model state and provides an expandable list of all archived versions. Each report-type catalog presents a readable version history and links back to the simulation catalog.

The report-specific SHA-256 state fingerprint includes every source consumed by that report—for example, the selected `.simulation` and `.hs` plus every discovered HSR and its realization/lifecycle identity. Modification times and absolute paths do not affect state identity. Source hashes describe the bytes used to prepare the report, not a later read of the study. If a configuration file copied into the bundle no longer matches the bytes used, the bundle is not published. A separate bundle fingerprint combines the report-specific state fingerprint with the report ID, report schema version, renderer revision, and archive bundle scope. Running the command again with unchanged state and report revision reuses the immutable bundle; changed source content or report rendering creates another bundle.

If the new default folder does not exist but the legacy sibling `wat-hydro-reports` is a directory, it remains the default. If both folders exist, the new folder takes precedence. Existing bundles are not moved or rewritten. An explicit `--output-root` overrides either default:

```powershell
uv run wat-fra-report report hydrologic-sampler-statistics `
    --study $Study `
    --simulation $Simulation `
    --output-root "..\Reports\wat-fra-report"
```

The archive root and derived output paths must resolve outside the selected HEC-WAT study and run directory. This includes bundle and catalog paths redirected by existing symlinks or Windows junctions. The study and all descendants are treated as read-only. The command's JSON response supplies the report type, report, manifest, report-type catalog, simulation catalog, model-state fingerprint, report-specific state fingerprint, bundle fingerprint, and whether an existing bundle was reused:

```powershell
$Archive = uv run wat-fra-report report hydrologic-sampler-statistics `
    --study $Study --simulation $Simulation | ConvertFrom-Json
Start-Process $Archive.report
```

The report HTML is self-contained. `manifest.json` records the report identity and revision, model-state, report-specific state, and bundle fingerprints, source hashes, paths, sizes, tool/schema versions, coverage, and validation findings. The selected `.simulation` and `.hs` files are copied into the bundle. Raw result files are hashed but not copied, so the archive documents the analyzed result state without preserving enough data to reconstruct those raw results.

### 4. Generate the Output Variable Report

```powershell
uv run wat-fra-report report output-variable-report --study $Study --simulation $Simulation
```

An output variable is a scalar result for one event, such as peak reservoir elevation. The report distinguishes event/lifecycle values in DSS `Output Variable` records from frequency curves that describe the result across probabilities. It displays each declared `Frequency Thin` record as the best estimate. Select an output variable, then show its confidence bounds (when both are available), all realization-specific `Frequency` curves, or one realization. The best estimate is drawn on top whenever available. The report opens with confidence bounds if present, otherwise with all available realizations. Curves retain their native probability grids and are not interpolated.

Frequency-curve Y axes prefer DSS units, then simulation-declared units. If neither supplies units, the report assumes US customary units for recognized parameters: flow in `cfs`, storage in `ac-ft`, and elevation in `ft`. Assumptions are labeled in the chart metadata and frequency inventory; values are not converted. For outflow outputs, the convergence section evaluates the 1/50-year, 1/100-year, and 1/200-year quantiles for every realization curve. It transforms native AEP ordinates and each target AEP to standard-normal z-space, linearly interpolates the result between the surrounding z ordinates, and displays realization values, their running mean, and the interpolated `Frequency Thin` best estimate. The plot selector can show all three quantiles or one return period at a time. Targets outside a realization's native AEP range are omitted rather than extrapolated.

Output Variable completeness appears at the top of the report with missing-cell, missing-record, incomplete-record, affected-realization, and affected-output counts. A filterable, paginated table below the chart lists missing event/lifecycle cells and absent realization records with DSS pathnames. Rerun guidance appears above the table, not on each row. The frequency inventory and quality tables show shared values above their rows; expand **DSS pathname** in a frequency finding to see its full source path. Selecting a specific output or realization moves that context to the dropdown above the table instead of repeating it on every row. The selected aggregate DSS is read without modification, fingerprinted before and after access, and included in archive state identity without being copied into the report bundle.

#### Interpret coverage and missing data

Frequency and Output Variable coverage are evaluated independently:

- **Complete Output Variable data** means every expected declared Output Variable realization record is present and contains no native no-data cells. It does not claim that the frequency family is complete.
- **Partial-family report** means one record family has usable results while the other is absent or incomplete. The available charts remain usable, and the unavailable family stays visible in coverage and quality findings.
- **Missing record** means an expected realization pathname was not present in the aggregate DSS catalog. The issue table reports the expected pathname and realization.
- **Missing cell** means a record exists, but WAT stored native HEC-DSS no-data for an event/lifecycle coordinate. The row remains represented, and the issue table reports its realization, lifecycle, and event.
- **Malformed or inconsistent metadata** appears in quality findings rather than being silently corrected. Native rows are retained when possible.

Use the **Output** and **Realization** selectors to isolate affected results. The text search matches lifecycle, event, pathname, owner, and guidance fields. The browser creates at most 100 issue rows per page; **Previous** and **Next** move through larger issue sets.

Unexpected missing cells are errors by default. The guidance recommends rerunning the identified realization, but `wat-fra-report` does not repair, rewrite, or delete WAT output. A documented optional-output condition can lower finding severity without making the result complete.

A report can be archived when one family remains usable even if another declared family is incomplete. When the resulting quality includes errors, the command still emits the archive paths but returns a nonzero status so automation does not mistake partial data for a clean run. If neither family contains usable data, preflight returns `no-usable-aggregate-dss-results` and creates no report bundle.

#### Archive and navigation

The aggregate DSS SHA-256 participates in the report-specific state fingerprint. Running the same renderer against unchanged simulation and DSS content reuses the immutable bundle. Changed DSS content creates a new Output Variable Report bundle while the shared model-state fingerprint remains tied to the selected simulation configuration.

Use **Reports for this model state** in any newly generated report header to jump directly to the matching section of the simulation catalog. That section lists the latest available version of each report type for the same model state, including reports generated later. The `simulation_catalog` path from the command JSON opens the full catalog. The report-type catalog retains older immutable Output Variable Report versions.

#### Known limitations

The report does not:

- read lifecycle DSS time series;
- map Output Variable cells or frequency points back to HSX events;
- display a non-missing Output Variable value drill-down;
- derive `Output Variable Thin`;
- display `Frequency Full`, `Frequency 05`, or `Frequency 95`;
- align differing realization frequency grids; or
- extrapolate convergence values beyond a curve's native AEP range.

Concurrent active-writer and network-share behavior is not guaranteed. Run reporting against completed or otherwise stable simulation output.

### 5. Generate the Sampling Season Report

```powershell
uv run wat-fra-report report sampling-season --study $Study --simulation $Simulation
```

The Sampling Season Report has an independent input contract. It requires `.hsx`, not `.hsr`, for realized timing. The report distinguishes the configured `.hs` season, HSX water-year sampling windows, sampled `EventDate`, and `EventDateStart`/`EventDateEnd` hydrograph bounds. The sampled date is a point in time; neither HSX window is the simulation's configured analysis period. It includes aligned water-year date distributions, realized sampling windows, duration and shape-set summaries, realization consistency, date diagnostics, and event details. Date diagnostics flag invalid date/time values and hydrographs whose end precedes their start. The report uses `EventDate` for sampled timing and does not check it against `EventDayOfYear`, which can count across January 1. The realization-consistency table is collapsed by default to avoid laying out the full table until it is requested.

**Configured sampling seasons** omits seasons with an explicit probability of zero. A configuration with one active season is reported as a single season.

**Seasonal date distributions** shows unweighted counts of sampled event dates, hydrograph starts, and hydrograph ends in seven-day bins starting October 1. All years align to a fixed calendar that includes February 29, and the last bin is shortened at September 30. Hover over a bar for its date range, count, and whether the bin is inside or outside the configured sampling season. Green shading marks the configured sampling season for event dates; hydrographs can start or end outside it. A bin is split at the first day and immediately after the last day of each active season, so no bar mixes dates from opposite sides of a season boundary. Split bins are shorter than seven days; heights still show raw counts, not daily rates. Use the chart’s **Shape set** filter to update all three rows and the outside-season counts. Those counts compare exact calendar dates with the active configured seasons, including the boundary dates, rather than using the plotted bins. Next to the filter, the report shows the time from hydrograph start to sampled event date for the current selection. The report shows one value if all selected events have the same offset, or a range and the number of distinct offsets if they vary. This metric does not measure time to the actual flow peak.

**Realized sampling windows** can list hydrographs that start before the beginning or end after the close of their HSX water-year sampling window. A timestamp exactly on the corresponding boundary is not counted. This compares full timestamps from `.hsx`, not the recurring configured season shaded in the chart. After choosing an endpoint filter, narrow the results by realization and lifecycle. The sampling bounds are shown once per distinct window in the summary, not repeated in the event tables. The filtered list identifies each event by realization, lifecycle, and the HSX water-year number (shown as **Event**). **Peak date** displays the HSX sampled event date between the hydrograph start and end; it is not a peak measured from the flow time series.

**Shape-set usage** summarizes event counts and shares of sampled events. Flow-frequency stratification weights are not applied to shape-set usage. Use the linked **Realization** and **Lifecycle** filters and the **Shape set** filter in **Event details** to narrow the event table. **Event** shows the HSX water-year number, and **Peak date** shows the HSX sampled event date between the hydrograph start and end columns. The **Source** column shows HSX paths relative to the study folder. If all events share the same locations, those locations are listed once above the event table. In **Hydrograph duration distribution**, the chart appears above the table of exact counts and shares.

Its bundles are stored beneath the independent `sampling-season` archive namespace. Missing HSX input returns `no-hsx-results` before creating output.

## Reading the Hydrologic Sampler Statistics Report

See the [report-specific guide](reports/hydrologic-sampler-statistics.md) for the two levels of Monte Carlo sampling and how to interpret the report. The section-by-section controls are described below.

The report header identifies the source run, model-state fingerprint, evidence manifest, and configured stratification settings. When present, stratification includes whether it is enabled, its distribution, target location, and the smallest exceedance probability of interest with the equivalent return period.

### Run quality

Starts with one summary row per severity and finding code, with a count. Expand **Finding details** to see explanations and source paths. Filter by severity, code, or search text; individual findings are shown 25 at a time. A valid report can still contain warnings. During preflight, an HSR row with an asterisk after its attempted magnitude produces an `hsr-scaling-failed` warning. The report still generates and shows the realization, lifecycle, water year, location, duration when available, attempted target, and actual magnitude. In the event table, the actual magnitude is the value after the asterisk; the attempted target is shown separately.

### Lifecycle summary

The table initially renders only the pooled row, which combines all parsed lifecycle events. Use the **Rows** dropdown to reveal lifecycle rows, then narrow them with the **Realization** and **Lifecycle** dropdowns. The pooled row remains visible while detailed rows are shown. On narrow screens, scroll horizontally within the table to see all columns.

Each lifecycle row includes event count, mean probability, and minimum and maximum probabilities. Minimum and maximum values include reciprocal return-period descriptions—for example, `0.001 (1/1,000-year)`. A probability of zero has no finite return period.

### Realization results

The table displays sampled `MeanLog`, `StDvLog`, and `Skew` parameters and defaults to realization 1. Use the **Realization** dropdown to select another realization or **All realizations** to show every realization row. Columns that have one common value across every included realization, such as distribution family and duration, are moved into the description above the table.

The table does not pool realizations or include event AEP summary statistics. Each realization retains its own sampled parameters rather than being replaced by the configured `.hs` values.

### Realization parameter convergence

For Log-Pearson III inputs, configured `LP3Mean`, `LP3Stdv`, and `LP3Skew` correspond to realization-specific `MeanLog`, `StDvLog`, and `Skew`. Select a location, duration, and parameter series to compare realization values with the populated configured `.hs` reference. The main chart shows individual realization values, the cumulative mean in realization-ID order, and the configured reference. The smaller chart shows the cumulative-mean difference from that reference.

The accompanying distribution, summary table, and expandable detail table provide exact values and source provenance. Parameters with null `.hs` values are omitted under ADR-0006. Repeated values across lifecycle HSR files are counted once per realization; ambiguous configuration matches and conflicting repeated values are omitted and counted in the report diagnostics. The comparison is descriptive and does not assign pass or warning status.

### Analytical frequency curves

For each complete Log-Pearson Type III parameter set, the report calculates the configured analytical curve from the `.hs` parameters and one analytical curve from each matched realization's `.hsr` parameters. The configured curve is emphasized and realization curves are drawn as thin translucent lines. The realization dropdown defaults to **All realizations** and can isolate one realization curve while retaining the configured curve.

The X-axis is annual exceedance probability on a normal probability scale, with rare events on the right. The Y-axis is logarithmic, but its tick labels show untransformed flow magnitudes. Distribution families other than Log-Pearson Type III and incomplete parameter sets are omitted and counted in the diagnostics.

### Pooled probability distribution

Uses particular probabilities configured in the `.hs` file as bin boundaries. If configured, this includes:

| Probability | Return period |
| ---: | ---: |
| 0.01 | 1/100 |
| 0.005 | 1/200 |
| 0.002 | 1/500 |
| 0.001 | 1/1000 |

The first bin, for example `P <= 0.001`, contains sampled events whose reported exceedance probability corresponds to a 1,000-year return period or longer. The fraction of sampled events in that bin is an unweighted count fraction, not an annual exceedance probability estimate.

### Event-level data

Contains all parsed events with realization, lifecycle, water year, probability, source date strings, shape set, event type, location, and magnitude. Expand the section and use its filter for targeted inspection.

## Reusable PowerShell example

[`examples/run-study-report.ps1`](../examples/run-study-report.ps1) validates a selected simulation, stops if errors exist, generates the report, and optionally opens it.

```powershell
.\examples\run-study-report.ps1 `
    -Study $Study `
    -Simulation $Simulation `
    -OpenReport
```

Custom archive root:

```powershell
.\examples\run-study-report.ps1 `
    -Study $Study `
    -Simulation $Simulation `
    -OutputRoot "..\Reports\wat-fra-report"
```

## Troubleshooting

### No metadata-derived run root exists

Confirm that the selected `.simulation` points to the expected run and that the run directory exists. Use `inventory` only after the WAT simulation has created its run structure.

### Hydrologic Sampling result is missing

The lifecycle directory exists, but no `.hsr` exists under its `Hydrologic Sampling` directory. Recompute that lifecycle or confirm that partial results are intentional.

### Coverage warnings

Compare configured counts from `.simulation` with the result folders currently retained under the run root. Coverage warnings alone do not make the run invalid.

### Validation reports malformed event rows

Open the reported `.hsr` source and inspect the recorded line. Dates remain source strings because HEC-WAT simulations can use years outside Python's normal datetime range.

### The report is large

Event-level records are embedded to keep the report self-contained. Leave the event section collapsed and use its filter when needed. Use `inventory` or `validate` when HTML is unnecessary.

### A command is not found

Run through `uv` from the project directory:

```powershell
uv run wat-fra-report --help
```

Alternatively, activate `.venv` before using `wat-fra-report` directly.

For development setup and test commands, see the [developer guide](./developer-guide.md).

## Safety and current scope

- All study access is read-only.
- Only the requested HTML output file is created or replaced.
- Simulation selection is explicit.
- Run paths are derived from simulation metadata.
- Version 0.1 targets Hydrologic Sampling inventory, validation, and the Hydrologic Sampler Statistics Report.
