# HEC-WAT DSS paths and run folders

This document records the DSS pathname and folder conventions for aggregate paired-data support. `wat-fra-report` parses the relevant `.simulation` metadata, generates aggregate pathnames, reads paired data through a source-verifying adapter, normalizes separate pandas tables, and renders native-grid frequency curves in the `output-variable-report` report.

## Source authority

The selected `.simulation` file is authoritative for locating the aggregate simulation DSS file and for declaring its output-variable pathnames. In particular:

- `WatSimulation.FPart` identifies the [study alternative and analysis period](hec-wat-terminology.md#study-and-simulation-setup), not the owning model alternative. In the example below, the owner appears with the program in DSS part B.
- `WatSimulation.NumRealizations` gives the configured realization count.
- `pdcFileName` identifies the aggregate DSS file relative to the study root.
- `pdcDSSPath` supplies a complete pathname for one output-variable record.
- `FrequencyOutputVariables` identifies paired-data frequency records.

An `.hsx` file has a different role. Its `DssFile` and `DssPath` values refer to records in a lifecycle DSS file. In the examined RainFRA HSX file, none of those references pointed to the aggregate simulation DSS file. Embedded HSX file paths may also contain stale worker locations, so they must be retained as provenance rather than opened directly.

## Aggregate run-folder structure

The examined RainFRA simulation declares:

```xml
<WatSimulation FPart="WCM:RainAP" NumRealizations="333" ...>
```

Its aggregate DSS output declarations contain:

```text
pdcFileName="runs/WCM/RainAP/Rain.dss"
```

The observed relationship is:

```text
runs/<HEC-WAT-alternative>/<HEC-WAT-analysis-period>/<simulation-name>.dss
```

For the example:

| Component | Value |
| --- | --- |
| HEC-WAT alternative | `WCM` |
| HEC-WAT analysis period | `RainAP` |
| Simulation | `Rain` |
| Aggregate DSS file | `runs/WCM/RainAP/Rain.dss` |

The selected `.simulation` metadata takes precedence over reconstructing this path by convention. The directory structure is useful for validating the parsed metadata, not for replacing it.

## Lifecycle run-folder structure

Realization and lifecycle artifacts are stored below the same alternative and analysis-period directory. The observed structure is:

```text
runs/
`-- <HEC-WAT-alternative>/
    `-- <HEC-WAT-analysis-period>/
        |-- <simulation-name>.dss
        `-- realization 1/
            `-- lifecycle 1/
                |-- <simulation-name>.dss
                `-- Hydrologic Sampling/
                    `-- <simulation-name>.hsx
```

The aggregate DSS and lifecycle DSS files can have the same basename but have different scopes. Aggregate paired-data records must be read from `pdcFileName`; lifecycle references from HSX must not be redirected to the aggregate file.

Filesystem realization and lifecycle folder names are one-based. This differs from the realization index encoded in aggregate DSS pathnames.

## DSS pathname structure

A DSS pathname has six slash-delimited parts:

```text
/A/B/C/D/E/F/
```

One observed frequency pathname is:

```text
/Rain/Hydrologic Sampling-RainHS/Probability-Flow/Frequency/SCC-SCC N Inflow-Tule - PEAK/C:000332|WCM:RainAP/
```

It decomposes as follows:

| DSS part | Value | Observed meaning |
| --- | --- | --- |
| A | `Rain` | Simulation |
| B | `Hydrologic Sampling-RainHS` | Program and model alternative |
| C | `Probability-Flow` | X and Y parameters |
| D | `Frequency` | Record purpose |
| E | `SCC-SCC N Inflow-Tule - PEAK` | Output-variable name |
| F | `C:000332\|WCM:RainAP` | Realization context, WAT alternative, and analysis period |

Spaces, punctuation, capitalization, and source text in pathname parts are significant and must be preserved.

## Aggregate F-part grammar

The aggregate DSS pathname F-part has the observed structure:

```text
C:<zero-based-realization-index>|<HEC-WAT-alternative>:<HEC-WAT-analysis-period>[:<record-context>]
```

For example:

```text
C:000332|WCM:RainAP
```

contains:

| Field | Parsed value |
| --- | --- |
| Stored realization index | `332` |
| User-facing realization number | `333` |
| HEC-WAT alternative | `WCM` |
| HEC-WAT analysis period | `RainAP` |

The `C:` token is inside the pathname **F-part**; it is not the DSS C-part. The observed realization index is zero-based and zero-padded to six digits:

| User-facing realization | Encoded F-part prefix |
| ---: | --- |
| 1 | `C:000000` |
| 2 | `C:000001` |
| 333 | `C:000332` |

For a simulation with `NumRealizations="333"`, the generated aggregate record indices are therefore `0` through `332` inclusive.

The first two components after the pipe match `WatSimulation.FPart`. The declared pathname may append model-specific context. For example, Hundred Foot Dam ResSim outputs use `C:000004|A1:HSBS1:ResSim-A1`; the simulation run identity is `A1:HSBS1`. Keep the entire declared text after the pipe when building DSS lookups. Do not infer the suffix from the plugin name or DSS part B.

The unqualified RainFRA example uses only the run identity:

```text
<HEC-WAT-alternative>:<HEC-WAT-analysis-period>
```

In the example, `WCM:RainAP` also corresponds to the `WCM/RainAP` directories in `pdcFileName`.

## Frequency record families

The aggregate DSS contains two frequency record families needed for reporting:

| D-part | Scope | F-part | RainFRA records | Points per record |
| --- | --- | --- | ---: | ---: |
| `Frequency` | One realization | `C:<zero-based-index>\|<alternative>:<analysis-period>` | 2,331 | 660 |
| `Frequency Thin` | All realizations | `<alternative>:<analysis-period>` | 7 | 78,118 |

The `.simulation` file directly declares a realization-specific `Frequency` pathname. The corresponding `Frequency Thin` pathname is derived by:

1. Preserving pathname parts A, B, C, and E exactly.
2. Replacing D-part `Frequency` with `Frequency Thin`.
3. Removing `C:<zero-based-index>|` from the F-part.
4. Retaining the complete declared context after `|`, including any model-specific suffix, as the F-part.

For example:

```text
/Rain/Hydrologic Sampling-RainHS/Probability-Flow/Frequency/SCC-SCC N Inflow-Tule - PEAK/C:000332|WCM:RainAP/
```

becomes:

```text
/Rain/Hydrologic Sampling-RainHS/Probability-Flow/Frequency Thin/SCC-SCC N Inflow-Tule - PEAK/WCM:RainAP/
```

When present, the `Frequency 05` and `Frequency 95` records supply the confidence bounds for `Frequency Thin`. They use the same aggregate F-part, including any model-specific suffix; only the D-part changes. The report plots the three native probability grids together in **Best estimate + confidence bounds** mode when all three curves are available. Absent bound records are optional. A single no-data value at either endpoint of an otherwise populated bound is a warning; the remaining points are still plotted. Interior gaps, additional missing values, and missing values in required frequency curves remain errors.

Both records are paired data but serve different report purposes. `Frequency` preserves realization identity and supports individual realization curves. `Frequency Thin` is the existing aggregate `All Realizations` curve and is labeled as the best estimate in the report. It supplements rather than replaces the realization-specific records.

The frequency report provides one selector containing every declared output. The selected best estimate remains visible while the user displays no realization curve, every available realization, or one realization. Flow records use their declared logarithmic value scale; elevation records use a linear value scale. Displayed frequency curves retain native probability points and use a normal-probability X-axis without interpolation.

Frequency-curve Y axes combine the result parameter with DSS units or, if absent, simulation-declared units. If neither is present, the report labels flow as `cfs`, storage as `ac-ft`, and elevation as `ft`, marking these units as assumed without converting the values. A separate outflow-only convergence view evaluates 1/50-, 1/100-, and 1/200-year AEPs and can display all three plots or one selected return period. For each realization and the `Frequency Thin` reference, AEP is transformed with $z=\Phi^{-1}(1-p)$ and the result value is linearly interpolated between the two surrounding z ordinates. No value is produced when a target lies outside the native AEP range. Realization values are ordered by realization number and accumulated into a running arithmetic mean.

The DSS also contains `Frequency Full`, which has 219,780 points per RainFRA output. It is outside the current scope because `Frequency Thin` provides the reduced aggregate curve selected for reporting.

## Output Variable record family

D-part `Output Variable` contains realization-specific event-by-lifecycle paired tables. It uses the same zero-based realization F-part as D-part `Frequency`:

```text
/A/B/Event-<parameter>/Output Variable/<output-name>/C:<index>|<alternative>:<analysis-period>/
```

A complete read-only RainFRA scan found:

- 8 output families and 333 realization records per output;
- 2,664 paired-data records total;
- 33 integer event-number ordinates, from 1 through 33;
- 20 lifecycle-labeled curves per record;
- global lifecycle labels, from `lifecycle 1` through `lifecycle 6660`; and
- 1,758,240 result cells across all outputs and realizations.

The configured dimensions agree with 6,660 lifecycles divided among 333 realizations, giving 20 lifecycle curves per realization. The 660 configured years per realization divide across those curves into 33 event rows. Implementations must validate these ratios before using them as expectations rather than hard-coding the observed dimensions.

HEC-DSS no-data is a finite sentinel, not NaN. `hecdss 0.1.33` exposes it as `hecdss.hecdss.DSS_UNDEFINED_VALUE`, currently `-3.4028234663852886e+38`. A compatibility probe proved that this exact value and bit pattern survive a write/read round trip. Repository integration tests now read native no-data from a compact HEC-WAT-produced DSS fixture. The paired-data adapter converts the sentinel to `None`, preserves its row and column position, and reports a missing-value count. Finite zero and negative values remain unchanged.

For these result tables, an unexpected undefined cell normally means an event did not report during the HEC-WAT compute. The DSS read itself succeeded, but the realization is incomplete. Normalization emits an error-level finding that identifies the output, realization, lifecycle, and event and recommends rerunning that realization. The sentinel alone does not prove why the value is missing, so a documented optional-output or known compute condition may downgrade the finding without hiding the missing cell or marking the result complete.

`OutputVariables` metadata is parsed separately from `FrequencyOutputVariables`. The output-variable normalizer preserves every event-by-lifecycle cell, validates configured dimensions, integer event ordinates, global lifecycle labels, and realization identity, and retains invalid native tables with explicit findings instead of silently reshaping them.

## Path generation and validation

A paired-data reader should treat each `FrequencyOutputVariables` and `OutputVariables` entry as a pathname template and:

1. Resolve `pdcFileName` relative to the selected study root.
2. Parse `pdcDSSPath` as six DSS parts instead of performing an unrestricted string replacement.
3. Split the F-part at `|`, then parse its `C:<index>` prefix and validate the first two components of the declared record context against `WatSimulation.FPart`.
4. Generate realization indices from zero through `NumRealizations - 1` while retaining the observed index width.
5. Expose user-facing realization numbers as the stored index plus one.
6. Require D-part `Frequency` or `Output Variable` according to the declaration family.
7. Derive one `Frequency Thin` path from each frequency declaration by replacing the D-part and removing the realization prefix from the F-part.
8. Do not derive a thin record for `Output Variable`; no such family was observed.
9. Preserve every other pathname part exactly as recorded.
10. Confirm generated and derived records against the DSS catalog before reading them.

Validation should report inconsistencies when:

- `pdcFileName` does not exist or resolves outside the selected study.
- The F-part does not match the expected grammar.
- The realization index is outside the configured range.
- The F-part alternative or analysis period differs from `WatSimulation.FPart`.
- The `pdcFileName` alternative or analysis-period directories disagree with the parsed F-part.
- A generated pathname is absent from the DSS catalog.
- A declared frequency or output-variable record is not paired data.

The implementation must keep these identifiers distinct:

- zero-based realization index in the aggregate DSS F-part;
- one-based realization number shown to users;
- one-based realization and lifecycle folder names for event-level artifacts.

## Read-only paired-data adapter

The paired-data adapter accepts an existing DSS file and an explicit sequence of pathnames. It:

- refuses a missing file before constructing `HecDss`, preventing accidental file creation;
- fingerprints file size, modification time, and SHA-256 before opening;
- opens the file once with a context manager and catalogs it once;
- resolves requested pathnames case-insensitively against the catalog;
- rejects missing paths and non-paired-data record types before reading;
- converts native paired data into immutable Python records without exposing the DSS handle;
- validates ordinate, value, and curve-label dimensions;
- closes the file and repeats the source fingerprint;
- rejects the result if the file changed during access; and
- exposes no write or delete operation.

Structured failures use these codes:

| Code | Meaning |
| --- | --- |
| `dss-file-missing` | The selected DSS does not exist or is not a regular file. |
| `dss-file-busy` | A recognizable permission or lock failure prevented access. |
| `dss-file-changed` | The DSS changed or became unavailable during source-state verification. |
| `dss-path-missing` | A requested pathname is absent from the catalog. |
| `dss-record-not-paired-data` | A requested pathname has another DSS record type. |
| `dss-read-failed` | Native catalog or paired-data access failed for another reason. |
| `dss-shape-invalid` | Native paired-data dimensions or labels are inconsistent. |

Path generation separately reports specific `.simulation`, pathname, realization-range, and run-identity error codes. Table normalization uses `dss-source-file-mismatch` or `dss-record-metadata-mismatch` when declared file or unit/type metadata disagrees with the read source. Report preflight preserves the originating stable code instead of replacing it with a generic metadata error.

Because released `hecdss` reports open failures through limited exception information, `dss-file-busy` is used only when permission or lock contention is recognizable. Unclassified native open failures use `dss-read-failed`.

## Pandas table contracts

Aggregate paired data is normalized into two independent nullable pandas tables:

- The frequency-point table contains one row per probability, curve, and source record. Its scope distinguishes realization-specific `Frequency` from aggregate `Frequency Thin`. Native probability grids are preserved without alignment or interpolation.
- The output-variable cell table contains one row per event ordinate and lifecycle curve. It retains zero-based and one-based realization identities, native lifecycle labels, parsed global lifecycle numbers, validated lifecycle positions, missing-state flags, and source provenance.

Both tables include simulation, owner, output metadata, declared X/Y metadata, native DSS units and types, source DSS, and source pathname. Result values use pandas `Float64`; nullable coordinates use `Int64`; strings use `string`; missing flags use `boolean`. A HEC-DSS no-data cell remains as a row with a missing value and `is_missing=true`.

The combined preparation result stores the DSS size, nanosecond modification time, and SHA-256 once rather than repeating the fingerprint in every row. It also reports family-specific declared, expected, present, missing, invalid, incomplete, and row counts. Missing records, malformed records, and missing cells remain distinct findings. One family can still produce a usable table when the other is absent or invalid.

## Committed fixture evidence

Portable adapter and normalization tests use the unchanged WAT-produced fixture documented in `tests/fixtures/dss/README.md`. Its fixed identity is 829,520 bytes with SHA-256 `d4c8bc5cc6b57cb30bd47bea72beb66bedb4bfd6322d75640e190aaf54da7db8`.

The fixture proves actual catalog and paired-data behavior for:

- a complete 100-by-1 realization `Frequency` record;
- a 550-by-1 `Frequency Thin` record containing 391 native no-data values;
- a complete 50-by-2 realization-1 `Output Variable` table; and
- a partial 50-by-9 realization-2 `Output Variable` table containing 391 no-data cells.

Every native Output Variable row and curve position is retained. The partial record has 50 native rows per lifecycle curve but only 30 valid positive integer event ordinates; repeated undefined ordinates remain invalid findings rather than being dropped or silently renumbered. Tests verify size, timestamp, and SHA-256 before and after reads. Synthetic frequency records cover valid multi-curve row expansion because that combination is absent from the compact fixture.

These are fixture observations, not universal WAT dimensions. The completed RainFRA study below is separate optional evidence and is not required by a clean checkout or portable test run.

## Compatibility evidence

A read-only compatibility spike against the completed RainFRA aggregate DSS used `hecdss 0.1.33` and established the following:

- The catalog contained 11,691 records, including 2,331 realization-specific `Frequency` records and seven `Frequency Thin` records.
- All 2,338 records in those two families were paired data.
- The seven `.simulation` frequency declarations generated exactly 2,331 paths: 333 realizations for each output.
- Every generated realization path was present in the catalog, with no undeclared `Frequency` paths remaining.
- All seven derived `Frequency Thin` paths were present in the catalog.
- Realization-specific records returned one curve with 660 ordinates; thin aggregate records returned one curve with 78,118 ordinates.
- Curve labels followed the one-based form `Realization 1` through `Realization 333`.
- The independent metadata was `PROB` with `Exceedance` units.
- No NaN, non-finite, or DSS undefined values were found in the examined frequency records.
- Reading all frequency records took approximately 1.3 seconds after opening the local file.
- Two concurrent read handles in one process both read the same paired record successfully.
- A separate temporary-DSS probe opened and read the same paired record concurrently from two independent Python processes. Both processes remained open together, read twice, exited successfully, and returned identical values.
- Each reader reported zero physical writes and zero denied locks, and the temporary DSS size, modification time, and SHA-256 hash remained unchanged.
- File length, modification time, and SHA-256 hash were unchanged after catalog and paired-data access.

The completed `Output Variable` parity check additionally established:

- all eight `.simulation` declarations generated exactly 2,664 unique realization paths;
- every generated path resolved through the paired-data adapter;
- all records had 33 event rows and 20 lifecycle columns;
- representative first, middle, and final realizations for every output normalized to complete 660-cell tables;
- no undefined cells occurred in the completed RainFRA results;
- all 2,664 records were read in approximately 1.7 seconds from the local DSS; and
- source size, modification time, and SHA-256 remained unchanged, while `hecdss` reported zero physical writes.

A representative pandas-normalization check then selected the first, middle, and final realization for one frequency output and one output-variable family, plus the corresponding `Frequency Thin` record. It produced 80,098 frequency-point rows and 1,980 output-variable-cell rows in approximately 0.96 seconds. The selected records had no missing or invalid results, nullable dtypes and source fingerprints were retained, and `hecdss` again reported zero writes.

The `Frequency` probability ordinates are not universally identical across realizations. Only one of the seven examined outputs had exactly equal ordinate arrays for every realization. Other outputs had realization-specific probability grids. Summaries calculated from the realization curves must therefore define an explicit alignment or interpolation policy; they cannot group all curves by exact ordinate equality. Native per-realization curves are displayed without interpolation, and the existing `Frequency Thin` curve is reported directly on its own aggregate grid. The outflow convergence quantiles are the first derived summary and use the explicit standard-normal z-space interpolation policy described above.

The released `hecdss` API still has no explicit read-only open mode. Requiring an existing file and checking source stability remain mandatory safeguards. The multi-process probe was diagnostic evidence, not a supported product contract; `wat-fra-report` will not coordinate or guarantee concurrent access. Network-share multi-user behavior and behavior while another process is actively writing the DSS remain unverified.

## Current boundaries

These observations support aggregate paired-data reading, separate pandas normalization, native-grid frequency rendering, and Output Variable missing-data reporting. The report summarizes missing cells and records at the top and exposes their event/lifecycle coordinates through a filterable, paginated issue table. It does not establish a mapping from an aggregate frequency-curve point back to an individual HSX event, read lifecycle DSS time series, or authorize rewriting either aggregate or lifecycle DSS files. The integration remains read-only.
