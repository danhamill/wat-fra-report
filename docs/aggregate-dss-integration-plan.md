# Aggregate DSS paired-data integration plan

## Goal and boundaries

Read selected paired-data results directly from the aggregate simulation DSS file declared by the selected `.simulation` file, normalize frequency curves and output-variable event/lifecycle cells with pandas, and expose both through one independent detailed aggregate-DSS results report.

The original Phases 1–4 established the frequency and shared read-only foundations. The completed [Output Variable parity plan](./output-variable-parity-plan.md) brought D-part `Output Variable` through those same layers. Phases 5–7 now combine both families while preserving separate table and payload semantics.

Scope:

- Aggregate simulation DSS only
- Paired-data records derived from `FrequencyOutputVariables` and `OutputVariables`
- Realization-specific D-part `Frequency` for all configured realizations
- All-realization D-part `Frequency Thin` for each declared frequency output
- Realization-specific D-part `Output Variable` event-by-lifecycle tables
- Read-only access

Not in the initial scope:

- Lifecycle DSS time series
- Direct ResSim time-series reading
- Mapping aggregate frequency points back to HSX events
- Interpolation between differing probability grids
- D-parts `Frequency Full`, `Frequency 05`, and `Frequency 95`
- Any derived `Output Variable Thin` record family
- DSS writes, deletes, or record updates

## Confirmed source model

- `.simulation` is authoritative for `NumRealizations`, root `FPart`, output declarations, `pdcFileName`, and `pdcDSSPath`.
- The root `FPart` is `<HEC-WAT-alternative>:<HEC-WAT-analysis-period>`.
- The same two fields appear as directories in `pdcFileName`, for example `runs/WCM/RainAP/Rain.dss`.
- Aggregate pathname F-parts use `C:<zero-based-realization-index>|<HEC-WAT-alternative>:<HEC-WAT-analysis-period>`.
- User-facing realization numbers and filesystem realization folders are one-based.
- HSX DSS references point to lifecycle DSS files and are not used to derive aggregate pathnames.
- Detailed conventions and examples are recorded in `docs/hec-wat-dss-paths.md`.

## Phase 1: dependency and compatibility spike

1. Add constrained direct dependencies:
   - `hecdss>=0.1.33,<0.2`
   - `pandas>=3.1,<4`
2. Refresh the `uv` lock file.
3. Against the completed RainFRA aggregate DSS:
   - Require the file to exist before opening it.
   - Capture size, modification time, and content hash before access.
   - Open it once with `hecdss` and read its catalog.
   - Read representative frequency records from the first, middle, and final realization.
   - Record the concrete `PairedData` dimensions, ordinate direction, curve labels, units, types, missing-value behavior, and read performance.
   - Close the file and prove size, modification time, and hash are unchanged.
   - Characterize behavior when the file is locked or still being computed.
4. Stop the implementation if opening an existing DSS mutates it. Released `hecdss` has no explicit read-only open mode, so immutability must be demonstrated rather than assumed.

Status: completed. The live catalog contained seven declared outputs and 333 realizations per output. All 2,331 generated paths matched paired-data catalog records. Reads produced 660-by-1 records, source fingerprints remained unchanged, and the native close report showed zero writes. Probability grids varied by realization for six of seven outputs; active-writer lock behavior remains unverified.

## Phase 2: parse frequency-output metadata independently

Add normalized models for:

- HEC-WAT run identity: study alternative and analysis period
- Frequency output declaration
- Aggregate DSS pathname and parsed F-part
- Generated realization record reference

For each element below any `FrequencyOutputVariables` container, retain:

- Owning program and model-alternative name
- Element tag and class/plugin metadata when present
- Output name and description
- `pdcFileName` and `pdcDSSPath`
- X parameter and units
- Y parameter, units, and type
- Label
- Statistic and data-location metadata when present
- Source reference

Frequency metadata validation must remain report-specific. Existing reports must not fail because an unrelated frequency declaration is absent or malformed.

## Phase 3: implement a pure pathname generator

Create a pure-Python DSS pathname module that:

1. Parses `/A/B/C/D/E/F/` into exactly six parts.
2. Parses the aggregate F-part by splitting at `|` first.
3. Parses the left side as `C:<numeric-index>`.
4. Parses the right side as `<WAT-alternative>:<analysis-period>`.
5. Preserves the observed numeric width and every non-F pathname part exactly.
6. Generates D-part `Frequency` paths for indices `0..NumRealizations-1`.
7. Exposes the one-based realization number separately.
8. Derives one D-part `Frequency Thin` path by removing the realization prefix from F while preserving A, B, C, and E.

Validate:

- The pathname grammar.
- The configured index range.
- Agreement between pathname F-part and root `WatSimulation.FPart`.
- Agreement between those fields and the directories in `pdcFileName`.
- Safe study-relative file resolution with no path escape.

Never derive aggregate paths from `pdcLabel`, HSX `DssFile`, or folder names when the `.simulation` declaration is available.

## Phase 4: add a narrow paired-data DSS adapter

Add `src/wat_fra_report/results/dss_paired.py` with no write API. It should:

- Reject missing paths before constructing `HecDss`, preventing accidental file creation.
- Open each aggregate file through a context manager.
- Catalog and validate requested paths in one session.
- Read paired data only.
- Never expose the raw `HecDss` handle to report code.
- Recheck source stability after reading.
- Convert native failures and `None` returns into structured domain errors.

Read-access evidence: a temporary paired-data DSS was opened concurrently by two independent local Python processes without denied locks, writes, or source changes. This was a diagnostic probe only. Multi-process and multi-user reading are not supported product contracts, and the adapter will not coordinate concurrent access. Network-share readers and concurrent writer behavior remain unverified.

Planned error codes:

- `dss-file-missing`
- `dss-file-busy`
- `dss-file-changed`
- `dss-path-missing`
- `dss-record-not-paired-data`
- `dss-read-failed`
- `dss-shape-invalid`
- `dss-source-file-mismatch`
- `dss-record-metadata-mismatch`

`dss-file-busy` is retained for an external lock or active writer that prevents opening or reading the selected DSS. It reports environmental contention; it does not indicate that concurrent reading is supported.

Status: completed. `dss_paired.py` requires an existing regular file, fingerprints size/mtime/SHA-256 before and after access, catalogs once, accepts paired-data records only, validates dimensions and labels, returns immutable normalized records, and exposes no write API. Temporary-DSS tests cover successful one- and two-curve reads, case-insensitive catalog matching, missing files and paths, wrong record types, malformed native shapes, native `None`, source changes, permission failures, and generic native failures. A live `Frequency` plus `Frequency Thin` read completed in 0.629 seconds with the expected 660 and 78,118 ordinates and an unchanged source hash.

## Phase 5: normalize both paired-data families with pandas

Build two separate long-form DataFrames. They may share provenance columns, but their row semantics differ and they must not be concatenated into one ambiguous table.

### Frequency-point table

Include at least:

- Simulation
- Owning program and model alternative
- Output-variable name, statistic, and data location
- Record scope: realization-specific `Frequency` or aggregate `Frequency Thin`
- Zero-based stored realization index when applicable
- One-based realization number when applicable
- Curve index and label
- Probability ordinate
- Result value
- X/Y parameters, units, and types
- Aggregate DSS file and source pathname

Validate:

- Ordinates and value dimensions agree.
- Probabilities are finite, bounded, and consistently ordered.
- DSS metadata agrees with `.simulation` metadata where both exist.
- Duplicate output/realization/path combinations are rejected.

Preserve every native realization curve and the existing `Frequency Thin` curve on their respective probability grids. Probability vectors vary by realization for six of seven RainFRA outputs. Do not calculate new cross-realization statistics until a separate alignment or interpolation policy is defined and tested; exact ordinate grouping is not valid for these outputs.

### Output-variable cell table

Include at least:

- Simulation
- Owning program and model alternative
- Output-variable name, statistic, and data location
- Zero-based stored realization index and one-based realization number
- Event ordinate and validated event number
- Source lifecycle label and parsed global lifecycle number
- Validated lifecycle position within the realization when available
- Result value and explicit missing-value state
- X/Y parameters, units, and types
- Aggregate DSS file and source pathname

Validate:

- Configured realization, lifecycle, and event dimensions agree when the configured ratios are integral.
- Event numbers are positive, unique, and strictly ascending.
- Lifecycle labels are unique and agree with their expected global lifecycle numbers.
- Pathname realization identity agrees with the normalized realization.
- Duplicate output/realization/lifecycle/event cells are rejected.
- Native `None` values become documented pandas missing values without dropping rows or changing zero and negative values.

Unexpected missing output-variable cells remain error-level incomplete-realization findings with output, realization, lifecycle, and event coordinates and rerun guidance. A documented exception may downgrade severity, but the missing cell and incomplete status remain visible.

### Shared output contract

Return the two tables with family-specific quality findings, coverage summaries, and source fingerprints. Keep missing records, missing realizations, malformed records, and missing cells as distinct conditions. Complete Phase 5 only when both tables can be produced independently from the same selected simulation without making one family a prerequisite for reading the other.

Status: completed. `dss_tables.py` builds separate nullable frequency-point and output-variable-cell DataFrames, retains source pathname provenance and one shared DSS fingerprint, validates family-specific metadata and coordinates, rejects duplicate declared paths from valid coverage, and reports declared/expected/present/missing/invalid/incomplete counts independently. Fixture-backed tests cover real WAT frequency, thin, output-variable, and native no-data records. A representative live RainFRA check produced 80,098 frequency rows and 1,980 output-variable rows from first/middle/final realizations plus `Frequency Thin` in 0.955 seconds, with no missing or invalid selected records and zero native writes.

## Phase 6: add an independent Output Variable Report

Report ID: `output-variable-report`. The user-facing page title follows `FRA Simulation: <simulation> - Output Variable Report`. The report includes frequency curves and output-variable event/lifecycle results.

The report should have its own preparation, preflight, payload schema, renderer revision, source list, archive namespace, and CLI registration. Archive schema version 3 also provides readable per-report history and a simulation-level catalog that groups all report types by their common simulation-configuration model state. It should provide:

### Shared inventory and quality

- Declared outputs grouped by record family, owning program, and model alternative
- Configured, present, missing, invalid, and incomplete realization counts
- Output metadata, units, DSS paths, and source provenance
- Separate family-level coverage so one unavailable family does not hide usable records in the other
- Aggregate DSS source fingerprinting without copying the large DSS file

### Frequency section

- Per-realization D-part `Frequency` curves
- Existing all-realization D-part `Frequency Thin` curves, labeled as the best estimate
- One output-variable selector containing every frequency output
- Best-estimate-only, all-realization, and individual-realization display modes
- Native probability grids without interpolation
- Normal-probability X-axis consistent with the Hydrologic Sampler report
- Logarithmic result scaling for declared log-flow curves and linear scaling for elevation
- Explicit limitations for differing realization grids and the absence of event mapping
- Outflow-only convergence plots at 1/50-, 1/100-, and 1/200-year AEPs
- Standard-normal z-space interpolation to each target AEP with no extrapolation outside native curve ranges
- Per-realization quantiles, running means, and interpolated `Frequency Thin` references

### Output Variable section

- Event-by-lifecycle results grouped by output and realization
- Event and global lifecycle coordinates
- Missing-cell, missing-record, incomplete-record, affected-output, and affected-realization counts at the top of the report
- Rerun guidance for unexpected no-data
- Output, realization, and text filters over a 100-row paginated missing-data issue table
- Presentation that avoids rendering every result cell into one initial unbounded table

Recommended partial-data policy:

- Fail preflight only when neither family contains a usable paired-data record.
- Generate a partial report when at least one family is usable, with explicit family-level coverage and quality findings.
- Treat a declared but absent family as a visible coverage failure, not as permission to omit it silently.
- Preserve usable rows from an incomplete output-variable realization, but mark that realization incomplete and exclude it from calculations that require complete results.

The report remains paired-data only. It does not read lifecycle DSS time series, join output-variable cells to HSX events, or create interpolated frequency statistics.

Status: completed for the accepted Phase 7 release contract. Renderer revision 8 fingerprints but does not archive the aggregate DSS, reads both selected paired-data families, and applies the combined-family partial-data preflight. The frequency chart displays `Frequency Thin` as the best estimate with one output selector and best-estimate-only, all-realization, or individual-realization views; realization curves are drawn first so the best estimate remains on top. Frequency and convergence Y axes use declared parameters and units. Outflow convergence plots evaluate 1/50-, 1/100-, and 1/200-year quantiles through standard-normal z-space interpolation, showing realization values, running means, and `Frequency Thin` references without extrapolation; a plot filter shows all return periods or one at a time. Output Variable completeness is prominent at the top, while a filterable, paginated table presents missing cells and records with native coordinates and rerun guidance. Unit, archive, CLI-registration, fixture-browser, missing-record, output-only partial-family, and completed live RainFRA checks cover this work. A richer drill-down for non-missing Output Variable values and the complete shared inventory presentation are explicitly deferred and are not Phase 7 acceptance criteria.

## Phase 7: assurance, performance, and documentation for both families

Phase 7 closes the aggregate-DSS work with traceable tests, performance evidence, and durable documentation. It should not introduce another report feature. The remaining Phase 6 ideas—a non-missing Output Variable value drill-down and a fuller shared inventory presentation—are explicitly deferred. Tests and documentation describe only the accepted report contract.

### Phase 7.1: freeze the acceptance contract and build a traceability checklist

1. Map every Phase 2–6 behavior to a test, document, or optional live-evidence check.
2. Classify each item as already covered, needing a stronger assertion, or missing.
3. Keep three evidence levels separate:
   - portable automated tests using the synthetic study or committed compact DSS fixture;
   - browser and generated-scale tests;
   - optional live RainFRA checks that are not required by CI or a clean checkout.
4. Record explicit exclusions: lifecycle DSS time series, HSX event joins, DSS writes, `Frequency Full`, confidence-bound frequency families, and extrapolated convergence quantiles.

Traceability audit completed on 2026-12-16:

| Accepted behavior | Portable automated evidence | Documentation owner | Audit result | Follow-up |
| --- | --- | --- | --- | --- |
| Parse root F-part and both declaration families across owners | `tests/test_simulation.py::test_parses_simulation_and_sampler_authority` | Developer guide and DSS path guide | Covered | Documentation detail in 7.6 |
| Generate zero-based realization paths for both families | `tests/test_dss_paths.py::test_generates_every_configured_realization_from_template` and `test_generates_output_variable_paths_with_required_d_part` | DSS path guide | Covered for exact realization 1, 2, and 333 identities | Completed in 7.2 |
| Derive `Frequency Thin` only from `Frequency` | `tests/test_dss_paths.py::test_derives_all_realization_frequency_thin_path` plus table-driven unsupported-D-part coverage | DSS path guide | Covered, including direct rejection of an `Output Variable` template | Completed in 7.2 |
| Reject malformed paths, identity mismatches, folder mismatches, and study-root escapes | Table-driven cases in `tests/test_dss_paths.py` | DSS path guide | Covered | Retain in 7.2 |
| Read only existing paired-data DSS records without creating a missing file | `tests/test_dss_paired.py` missing-file, strict-path, paired-record, and native-failure cases | ADR-0014 and developer guide | Covered | Policy documentation in 7.6 |
| Preserve committed fixture bytes across actual WAT reads | Fixed size/SHA-256 checks plus before/after size, mtime, and hash in `tests/test_dss_paired.py` | Fixture README and DSS path guide | Covered; serial suite and independent before/after verification passed | Completed in 7.3; optional live evidence in 7.7 |
| Translate native adapter failures into stable domain errors | Shape, native `None`, permission, generic failure, missing path, wrong record type, and source-change tests in `tests/test_dss_paired.py` | Developer guide | Covered for the accepted local-file contract | Completed in 7.3; document active-writer/network-share uncertainty in 7.6 |
| Normalize native-grid frequency records into a separate nullable table | `tests/test_dss_tables.py::test_builds_separate_nullable_tables_from_wat_output`, explicit multi-curve row expansion, and invalid-probability coverage | Developer guide | Covered for one-curve, valid multi-curve, native-grid, and invalid-grid behavior | Completed in 7.4 |
| Normalize Output Variable event/lifecycle cells without row loss | Real nine-curve fixture assertions in `tests/test_dss_paired.py` and per-realization/per-curve row assertions in `tests/test_dss_tables.py` | Developer guide | Covered without assuming invalid native event ordinates are unique | Completed in 7.4; strengthen schema documentation in 7.6 |
| Preserve no-data as nullable values and preserve legitimate zero/negative values | `tests/test_dss_output_variables.py::test_normalizes_33_by_20_table_with_missing_coordinates` | User and developer guides | Covered | Completed in 7.4 |
| Emit structured incomplete-result evidence with coordinates, severity, and rerun guidance | Output-variable normalization and report missing-data payload tests | User and developer guides | Output identity, realization, lifecycle, event, severity, and guidance are covered | Completed in 7.4 |
| Keep frequency and Output Variable family coverage independent | `tests/test_dss_tables.py::test_keeps_families_independent_when_records_are_missing` | ADR-0014 and developer guide | Covered at table level with stable empty schemas | Completed in 7.4 |
| Generate a report when either family is usable and reject when neither is usable | Frequency-only, Output-Variable-only, declared-but-unusable, and no-declaration preflight tests in `tests/test_output_variable_report.py` | ADR-0014 and user guide | Covered symmetrically | Completed in 7.5 |
| Render native frequency curves, best estimate ordering, filters, and self-contained browser output | Payload tests and `test_output_and_missing_data_controls_work_in_browser` | User and developer guides | Covered | Retain in 7.5 |
| Interpolate only outflow convergence targets in z-space without extrapolation | Interpolation, quantile payload, omitted-realization, and browser filter tests | User guide, developer guide, and DSS path guide | Covered | Retain in 7.5 |
| Summarize and paginate missing cells and missing records | Missing-cell, missing-record, and browser pagination/filter tests | User guide | Covered | Retain in 7.5 |
| Generate through the public CLI and registry | Focused CLI generation/reuse, registry coverage, and report-definition preparation | README and user guide | Covered with a parsed one-realization, complete Output Variable simulation | Completed in 7.5 |
| Archive DSS-backed reports without copying the DSS | `test_report_definition_prepares_archives_and_does_not_copy_dss` | Developer guide and ADR-0014 | Initial bundle, exact reuse, changed-DSS state/bundle, stable model state, two-entry catalog, and no DSS copy are covered | Completed in 7.5 |
| Bound initial DOM growth for large non-missing Output Variable tables | Generated 100,000-cell performance case plus browser proof of 100-row issue pagination | Developer guide | Covered; non-missing values are absent from HTML and initial HTML growth remains below 1,000 bytes | Completed in 7.5 |
| Explain source authority, supported families, partial policy, and exclusions | ADR-0014, user/developer guides, DSS path guide, fixture provenance, and top-level README | ADR-0014 plus guide owners | Covered with explicit schema, adapter, preflight, archive, scale, workflow, and limitation contracts | Completed in 7.6 |
| Confirm completed-study behavior without making RainFRA a test dependency | Prior manual RainFRA reads and generated report | DSS path guide | Optional evidence remains historical and separate from portable acceptance tests | Live rerun skipped in 7.7 by request |

Evidence-level decision:

- Portable automated tests are the release gate.
- Browser and generated-scale checks are separate required gates for renderer behavior.
- The completed RainFRA study is optional corroborating evidence and cannot satisfy a missing portable test.
- Active-writer locking and network-share behavior remain explicitly unverified and are not release guarantees.

Deferred and excluded behavior is fixed: no non-missing Output Variable drill-down, no fuller shared inventory, no lifecycle DSS time series, no HSX event join, no DSS writes, no `Frequency Full` or confidence-bound families, and no convergence extrapolation.

Exit criterion: satisfied. The accepted contract, evidence levels, deferred work, known gaps, and destinations in Phases 7.2–7.7 are now explicit. Status: completed.

### Phase 7.2: close metadata and pathname test gaps

Primary tests: `tests/test_simulation.py` and `tests/test_dss_paths.py`.

1. Retain the synthetic `.simulation` assertions for the root F-part, `FrequencyOutputVariables`, and `OutputVariables` across owners.
2. Assert realization 1 (`C:000000`), realization 2 (`C:000001`), and realization 333 (`C:000332`) for both realization-specific families.
3. Assert that `Frequency Thin` can be derived only from D-part `Frequency`, including a direct rejection test for an `Output Variable` template.
4. Retain malformed six-part path, malformed F-part, invalid count/index, run-identity mismatch, aggregate-directory mismatch, and study-root escape cases.
5. Prefer table-driven assertions for error codes so failures identify the violated contract.

Exit criterion: every pathname rule in `docs/hec-wat-dss-paths.md` has a focused portable test.

Status: completed. Exact zero-based identities for realizations 1, 2, and 333 are asserted for both families; an `Output Variable` template is directly rejected for `Frequency Thin` derivation; the focused metadata/pathname suite passes 16 tests.

### Phase 7.3: finish real-DSS adapter integration tests

Primary test: `tests/test_dss_paired.py` and fixture documentation under `tests/fixtures/dss`.

1. Continue using the committed WAT-produced DSS for all valid read paths: `Frequency`, `Frequency Thin`, multi-curve `Output Variable`, native no-data, case-insensitive catalog lookup, and wrong record type.
2. Keep fixed size and SHA-256 provenance assertions and the class-level before/after state check. Do not generate or rewrite the fixture during tests.
3. Keep mocks limited to malformed native shapes, native `None`, permission/lock failures, generic native failures, and simulated source mutation.
4. Confirm missing-file behavior cannot create a DSS and strict versus `allow_missing=True` behavior remains distinct.
5. Keep active-writer and network-share behavior documented as unverified unless a safe external test environment becomes available.

Exit criterion: valid adapter behavior is demonstrated by actual WAT output, failure translation is deterministic, and the fixture remains byte-identical.

Status: completed. The 11-test adapter suite passed serially against the committed WAT fixture. Independent temporary-copy probes confirmed `Frequency`, `Frequency Thin`, multi-curve `Output Variable`, case-insensitive lookup, strict and optional missing paths, and wrong-record-type handling with zero byte, timestamp, or hash changes. The committed fixture ended at 829,520 bytes with SHA-256 `d4c8bc5cc6b57cb30bd47bea72beb66bedb4bfd6322d75640e190aaf54da7db8`. No adapter or test changes were required.

### Phase 7.4: close normalization and quality-rule test gaps

Primary tests: `tests/test_dss_output_variables.py` and `tests/test_dss_tables.py`.

1. Add an explicit synthetic valid multi-curve frequency record and prove every ordinate/curve value becomes exactly one frequency-point row with the correct curve index and label.
2. Retain the committed fixture test for event-by-lifecycle normalization and assert no row or column loss.
3. Retain explicit checks that DSS no-data becomes nullable pandas data while legitimate zero and negative values remain values.
4. Cover missing records and realizations, malformed event/lifecycle metadata, duplicate coordinates and paths, inconsistent probability grids, and declaration/record metadata mismatches.
5. Strengthen incomplete-realization assertions so the structured evidence includes output, realization, lifecycle, event, severity, and report-level rerun guidance without relying only on rendered prose.
6. Verify empty and partial families preserve stable nullable schemas and independent coverage.

Exit criterion: both DataFrame schemas, all family-specific coverage counters, and every quality policy claimed in the developer guide have direct tests.

Status: completed. A valid two-curve, three-ordinate realization record now proves six ordered frequency rows with retained curve indices, labels, probabilities, and values, alongside its three-row `Frequency Thin` record. The WAT fixture asserts 100 cells for realization 1 and 450 for realization 2, with all 11 native lifecycle curves retaining 50 rows even when source event ordinates are invalid. Missing-value findings now explicitly assert output identity in addition to coordinates, severity, and rerun guidance. The 14 focused normalization tests pass and preserve the fixture hash.

### Phase 7.5: close report, archive, browser, and scale tests

Primary tests: `tests/test_output_variable_report.py`, `tests/test_archive.py`, `tests/test_report_browser.py`, and `tests/test_performance.py`.

1. Add symmetric preflight cases for frequency-only, Output-Variable-only, and neither-family-usable inputs.
2. Retain CLI generation, report registration, renderer payload validation, self-contained browser behavior, draw ordering, filters, pagination, and convergence controls.
3. Add Output Variable report archive tests for bundle reuse and a changed aggregate-DSS source fingerprint producing a new state and bundle.
4. Add a generated-scale test with many non-missing Output Variable cells. Assert bounded initial HTML/DOM growth and a generous runtime budget rather than a machine-specific microbenchmark.
5. Ensure scale coverage proves that non-missing result cells are not serialized into an unbounded initial table; the missing-data issue payload may grow only with actual issues.
6. Keep browser tests focused on user-visible interactions and absence of network requests.

Exit criterion: both partial-data directions, immutable archive identity, browser behavior, and bounded initial rendering have regression coverage.

Status: completed. Portable tests now cover frequency-only and Output-Variable-only success, declared-but-unusable rejection, public CLI generation and reuse, archive reuse, and a changed aggregate-DSS fingerprint producing a new report state and bundle while preserving model-state identity. The generated-scale test renders 100,000 non-missing Output Variable cells in 0.15 seconds on the validation host, keeps initial HTML growth below 1,000 bytes relative to one cell, and proves the result values are not serialized. The focused browser interaction test and archive/registry regression suites pass.

### Phase 7.6: documentation tasks

Documentation is split so architectural policy, developer contracts, user workflow, and empirical DSS evidence do not become mixed together.

#### 7.6.1 Architecture decision

Add ADR-0014 for aggregate DSS paired-data reporting and add it to `docs/decisions/README.md`. It should:

- identify `.simulation` as the declaration and pathname authority and the aggregate simulation DSS as the result-value authority;
- support only paired-data D-parts `Frequency`, `Frequency Thin`, and `Output Variable`;
- require the narrow `hecdss` adapter, existing-file checks, before/after fingerprints, and no exposed write API;
- preserve separate frequency-point and output-variable-cell models;
- define partial-family reporting and explicitly list unsupported families and joins;
- reference ADR-0002 and ADR-0008 rather than duplicate or supersede their broader authority/read-only policies.

#### 7.6.2 Developer reference

Expand `docs/developer-guide.md` with:

- a column-and-nullability table for each pandas schema;
- family-specific validation, coverage, and missing-data rules;
- the adapter error-code contract and the boundary between real-fixture tests and mocks;
- report preflight, payload, archive fingerprint, renderer revision, and bounded-DOM responsibilities;
- exact targeted, browser, performance, lint, type, and coverage commands.

#### 7.6.3 User workflow

Expand `docs/user-guide.md` with:

- how to generate and navigate the Output Variable Report;
- how to interpret best estimate, realization curves, convergence interpolation, and units;
- how to interpret complete, partial, missing-record, and missing-cell states;
- filters, pagination, rerun guidance, archive/catalog navigation, and known limitations;
- a warning that report generation is read-only and does not repair incomplete WAT output.

#### 7.6.4 DSS evidence and fixture provenance

Audit `docs/hec-wat-dss-paths.md` and `tests/fixtures/dss/README.md` together. Keep pathname grammar, zero-based realization identity, record dimensions, native no-data behavior, observed RainFRA counts, source hashes, and read-only evidence synchronized with the tests. Clearly label completed-study observations as evidence rather than a universal DSS guarantee.

#### 7.6.5 Top-level discoverability

Update `README.md` only where the command list, report names, archive layout, or documentation links need synchronization. Do not duplicate schema and policy details already owned by the developer guide and ADR.

Documentation exit criterion: each behavior has one authoritative explanation, links point to that explanation, and no guide promises behavior that is only optional live evidence.

Status: completed. ADR-0014 defines aggregate DSS authority, supported families, the narrow read-only adapter, separate table semantics, partial-family preflight, archive identity, and exclusions while referencing ADR-0002, ADR-0008, and ADR-0009. The developer guide now owns schema/nullability tables, quality and coverage rules, adapter errors and mock boundaries, renderer/archive responsibilities, and exact test commands. The user guide owns report interpretation, partial and missing-data states, filters, return status, navigation, rerun guidance, and limitations. The DSS evidence guide and fixture README now distinguish compact-fixture dimensions from optional completed RainFRA evidence. The top-level README includes the report command and aggregate DSS source authority.

### Phase 7.7: final validation and optional live evidence

1. Run DSS-backed tests serially to avoid native-library interference with the committed fixture.
2. Run focused metadata/path, adapter, normalization, report/archive, browser, and performance batches.
3. Run Ruff, Pyright, lockfile verification, `git diff --check`, the full non-browser suite, and branch coverage at or above the configured threshold.
4. Optionally rerun the completed RainFRA study check, recording aggregate file size/mtime/SHA-256 before and after, family coverage, no-data counts, report generation time, and zero observed writes.
5. Regenerate the RainFRA Output Variable Report only if renderer behavior or documented output changes.
6. Mark Phase 7 complete only after the traceability checklist, documentation tasks, automated gates, and any claimed live evidence agree.

Status: completed. DSS-backed batches ran serially and preserved the 829,520-byte fixture at SHA-256 `d4c8bc5cc6b57cb30bd47bea72beb66bedb4bfd6322d75640e190aaf54da7db8`. Focused results were 16 metadata/path tests, 11 adapter tests, 14 normalization tests, 13 portable Output Variable Report tests, 13 archive/registry tests, 3 browser tests, and 2 performance tests. The 100,000-cell Output Variable performance case completed in 0.20 seconds and the existing medium report case in 0.81 seconds on the validation host. Ruff, Pyright, lockfile verification, and `git diff --check` passed. The full non-browser suite passed 123 tests, skipped 1, deselected 5 marker-specific tests, and passed 41 subtests with 94.30% branch coverage against the 85% gate. The optional live RainFRA rerun and report regeneration were skipped as requested because renderer behavior did not change. Phase 7 is complete.

## Decisions carried into Phase 6

1. Read all declared `FrequencyOutputVariables` and `OutputVariables` regardless of owning program, with report filters by family, owner, and output. Implemented in Phase 5.
2. Keep frequency points and output-variable cells in separate pandas tables and payload sections because their row semantics differ. Implemented in Phase 5.
3. Permit a partial report when either family has usable records, while reporting exact coverage and declared-but-missing families. Recommended: yes.
4. Use report ID `output-variable-report` and title `FRA Simulation: <simulation> - Output Variable Report`.
5. Keep HSX enrichment and lifecycle DSS time-series reading out of this report. Recommended: yes.
6. Do not calculate new cross-realization frequency statistics until an explicit alignment/interpolation policy is approved. Enforced in Phase 5.
7. Treat unexpected output-variable no-data as an incomplete realization by default, with error severity and rerun guidance. Confirmed and implemented.

## Completed prerequisite: Output Variable parity

The completed `Output Variable` parity work has been moved to [the dedicated Output Variable parity plan](./output-variable-parity-plan.md). Its metadata parsing, pathname generation, no-data handling, event-by-lifecycle normalization, synthetic tests, and live RainFRA verification are prerequisites already satisfied before Phase 5.