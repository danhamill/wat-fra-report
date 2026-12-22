# wat-fra-report developer guide

This guide covers the local development toolchain and quality checks. For installing and using `wat-fra-report` with a HEC-WAT study, see the [user guide](./user-guide.md).

## Development setup

From the project directory, install the development dependencies:

```powershell
uv sync --group dev
```

## Local quality checks

Run the default checks:

```powershell
uv run pytest
uv run ruff check .
uv run pyright
uv run pytest --cov=wat_fra_report --cov-report=term-missing
```

The portable test suite uses flat, fully synthetic RainFRA-like inputs and independent expected values under `tests\fixtures\synthetic` for XML, HSR, and HSX behavior. Parser tests read those files directly; discovery and study-level tests build only the directory layout they need under a temporary directory. DSS adapter integration tests use a separate compact aggregate DSS copied unchanged from HEC-WAT output and documented under `tests\fixtures\dss`; tests verify its fixed size, SHA-256, and read-only state. Synthetic in-memory DSS records and mocks are reserved for malformed shapes and native failure states that valid WAT output cannot represent. The large live RainFRA study remains optional and is not a test dependency.

The flat `tests\fixtures\hundredFootDam` pair comes from realization 3, lifecycle 5 of the HEC-WAT `A1-HSBS1` simulation using the `HSFC` alternative. The pair covers an HSX day count spanning January 1, a February 29 event, and a starred HSR magnitude followed by a second numeric value. The flat `tests\fixtures\shafer` pair covers a successful `Days7` scaling case in the `RainHS` alternative from realization 1, lifecycle 1. Parser tests supply both IDs explicitly; neither pair requires a model directory or DSS file. Paired tests compare shared event fields independently of file order and use raw HSX XML to check selected HSR magnitudes at printed precision. An unstarred HSR magnitude can match the target even when HSX reports a different duration output.

### Browser checks

Browser tests exercise reports from local `file:` URLs, including lifecycle and event filters, aggregate frequency output-type and realization controls, canvas rendering, and the absence of HTTP requests:

```powershell
uv run playwright install chromium
uv run pytest -m browser
```

### Performance check

The generated medium-scale performance test is excluded from normal test runs and uses a generous regression budget:

```powershell
uv run pytest -m performance
```

For aggregate-DSS changes, run the DSS-backed batches serially so independent native sessions do not contend for the committed fixture:

```powershell
uv run pytest tests\test_simulation.py tests\test_dss_paths.py -q
uv run pytest tests\test_dss_paired.py -q
uv run pytest tests\test_dss_output_variables.py tests\test_dss_tables.py -q
uv run pytest tests\test_output_variable_report.py -q
uv run pytest tests\test_archive.py tests\test_reports.py -q
uv run pytest tests\test_output_variable_report.py -m browser -q
uv run pytest tests\test_output_variable_report.py -m performance -q
uv run ruff check .
uv run pyright
uv lock --check
uv run pytest --cov=wat_fra_report --cov-report=term-missing
```

No CI provider is configured yet. These commands define the local quality gates for development.

## Result-source modules

Result handling is separated by source format:

```text
src/wat_fra_report/results/
|-- dss_output_variables.py # event-by-lifecycle result normalization and findings
|-- dss_paired.py           # read-only paired-data DSS adapter
|-- dss_paths.py            # aggregate DSS pathname parsing and realization expansion
|-- dss_tables.py           # separate pandas tables, coverage, and quality findings
|-- hsr.py                  # fixed-width HSR parsing and discovery
|-- hsx.py                  # structured XML HSX parsing and discovery
`-- run_root.py             # shared metadata-driven run-root resolution
```

`build_dss_result_tables` accepts one parsed simulation and one immutable paired-data read result. It returns separate nullable pandas tables for frequency points and output-variable event/lifecycle cells. The result also carries the DSS source fingerprint, family-specific coverage, and structured findings. The tables intentionally remain separate: a frequency row represents one probability/value point, while an output-variable row represents one event/lifecycle cell.

Nullable pandas dtypes are part of the table contract: result values and coordinates use `Float64` or `Int64`, strings use `string`, and missing-state flags use `boolean`. Native HEC-DSS no-data becomes a missing `Float64` value while the row and `is_missing` flag remain present. The builder retains native frequency probability grids and does not align or interpolate realization curves.

### Frequency-point schema

A row represents one probability/value point on one curve in one source record. Column order is defined by `FREQUENCY_POINT_COLUMNS`.

| Columns | pandas dtype | Nullable | Meaning |
| --- | --- | --- | --- |
| `simulation`, `owner_program`, `owner_name` | `string` | No | Selected simulation and declaration owner |
| `output_name`, `statistic`, `data_location_name`, `declared_units` | `string` | Yes | Optional declaration metadata |
| `record_scope` | `string` | No | `frequency` or `frequency_thin` |
| `realization_index`, `realization_number` | `Int64` | Yes | Zero-based stored index and one-based display number; both are missing for `Frequency Thin` |
| `curve_index` | `Int64` | No | Zero-based curve column in the paired-data record |
| `curve_label` | `string` | No | Native paired-data curve label |
| `probability` | `Float64` | No | Native probability ordinate; grids are not aligned |
| `value` | `Float64` | Yes | Result value; native DSS no-data becomes missing |
| `is_missing` | `boolean` | No | Whether `value` is missing |
| `declared_x_parameter`, `declared_x_units`, `declared_y_parameter`, `declared_y_units`, `declared_y_type` | `string` | Yes | Metadata retained from the `.simulation` declaration |
| `dss_independent_units`, `dss_independent_type`, `dss_dependent_units`, `dss_dependent_type` | `string` | No | Native paired-data metadata |
| `source_dss`, `source_pathname` | `string` | No | Source provenance |

A record with $n$ ordinates and $m$ curves produces exactly $n \times m$ rows. Probability ordinates must be finite, bounded by 0 and 1, and strictly ordered in either direction. Missing or non-finite result values remain visible and make the record incomplete or invalid; they are not silently removed.

### Output-variable-cell schema

A row represents one native event ordinate and lifecycle curve cell. Column order is defined by `OUTPUT_VARIABLE_CELL_COLUMNS`.

| Columns | pandas dtype | Nullable | Meaning |
| --- | --- | --- | --- |
| `simulation`, `owner_program`, `owner_name` | `string` | No | Selected simulation and declaration owner |
| `output_name`, `statistic`, `data_location_name`, `declared_units` | `string` | Yes | Optional declaration metadata |
| `realization_index`, `realization_number` | `Int64` | No | Zero-based stored index and one-based display number |
| `event_ordinate` | `Float64` | No | Native paired-data event ordinate, retained even when invalid |
| `event_number` | `Int64` | Yes | Validated positive integer event number |
| `lifecycle_label` | `string` | No | Native lifecycle curve label |
| `lifecycle_number`, `lifecycle_position` | `Int64` | Yes | Parsed global lifecycle number and validated position within the realization |
| `value` | `Float64` | Yes | Event/lifecycle result; native DSS no-data becomes missing |
| `is_missing` | `boolean` | No | Whether `value` is missing |
| `declared_x_parameter`, `declared_x_units`, `declared_y_parameter`, `declared_y_units`, `declared_y_type` | `string` | Yes | Metadata retained from the `.simulation` declaration |
| `dss_independent_units`, `dss_independent_type`, `dss_dependent_units`, `dss_dependent_type` | `string` | No | Native paired-data metadata |
| `source_dss`, `source_pathname` | `string` | No | Source provenance |

Configured lifecycle and event expectations are applied only when the simulation ratios divide evenly. Invalid ordinates, labels, or dimensions produce findings while the native rows remain available. Legitimate zero and negative values are never treated as missing. Unexpected no-data is error-level by default and identifies the output, realization, lifecycle, and event with rerun guidance. A warning downgrade requires a documented explanation and still leaves the record incomplete.

### Coverage and finding rules

Each family independently reports:

- declared and invalid declarations;
- expected, present, missing, invalid, and incomplete records; and
- normalized row count.

Missing declarations, missing DSS records, invalid records, and no-data cells are distinct. Duplicate declaration paths cannot claim the same record as valid coverage. A usable frequency family does not hide missing Output Variable records, and usable Output Variable cells do not require frequency records to exist.

### Paired-data adapter contract

`read_paired_data_records` requires an existing regular file, catalogs requested paths once, accepts paired data only, closes the native handle before returning, and exposes no write API. It fingerprints size, nanosecond modification time, and SHA-256 before and after access. Its stable errors are:

| Code | Condition |
| --- | --- |
| `dss-file-missing` | The source is absent or not a regular file |
| `dss-file-busy` | Permission or recognizable lock contention prevents access |
| `dss-file-changed` | Size, timestamp, or SHA-256 changes during access |
| `dss-path-missing` | A requested pathname is absent in strict mode |
| `dss-record-not-paired-data` | A requested record has another DSS type |
| `dss-read-failed` | Native catalog or record access fails otherwise |
| `dss-shape-invalid` | Ordinates, values, or curve labels have incompatible dimensions |

Valid reads use the committed WAT-produced fixture documented in `tests/fixtures/dss/README.md`. Synthetic records are appropriate for valid normalization combinations not present in that compact fixture, such as a multi-curve frequency record. Native mocks are limited to malformed shapes, native `None`, permission/lock errors, generic native failures, and simulated source changes. Active-writer and network-share behavior are not guaranteed.

### Output Variable Report contract

See [HEC-WAT terminology](hec-wat-terminology.md#probabilities-and-output-variables) for the distinction between an event-level output variable, the DSS `Output Variable` record label, and the report product.

Preflight reads every valid declared pathname with missing-path tolerance, then builds both families independently. It succeeds when either family has at least one finite usable value and fails with `no-usable-aggregate-dss-results` when neither does. A partial report must retain the absent family's coverage and findings.

The report payload contains normalized tables only; the renderer does not reacquire the DSS. The aggregate DSS is hashed into report-state identity but is not copied into the archive. A DSS content change creates a new state and bundle fingerprint without changing the simulation-configuration model-state fingerprint.

The renderer serializes frequency curves, convergence values, and missing-data issues. It does not serialize every non-missing Output Variable cell. The issue table creates at most 100 rows per page in the browser. Generated-scale coverage verifies that 100,000 non-missing cells do not cause proportional initial HTML growth.

Report implementations should import the specific result module they consume. A report must not acquire a DSS, HSR, or HSX requirement through a generic result loader.

The `output-variable-report` renderer displays `Frequency Thin` as the best estimate and uses one output-variable selector plus best-estimate-only, all-realization, and individual-realization views. Curves are drawn on a canvas using their native probability grids and a normal-probability X-axis, with realization curves drawn before the best estimate so the best estimate remains on top. Frequency and convergence canvases label the Y axis from the declared result parameter and DSS units. Outflow-only convergence canvases show realization quantiles, running means, and `Frequency Thin` references at 1/50-, 1/100-, and 1/200-year AEPs; interpolation is linear in standard-normal z-space and never extrapolates beyond a curve's native AEP range. A plot selector toggles between all three canvases and each individual return period. Output Variable missingness is summarized above the chart and exposed through a filterable, 100-row paginated issue table rather than rendering every result cell into the initial DOM. The aggregate DSS participates in the archive state fingerprint but is not copied into the bundle.

Archive provenance is captured as each source is read and passed to the archive with the prepared report. The manifest and state fingerprints describe the data consumed, even if a result file is replaced or removed afterward. Configuration copies are checked against the consumed SHA-256 before publishing; a mismatch aborts bundle creation. The `report-bundle-v3` fingerprint scope prevents reuse of older bundles whose provenance could have been captured after preparation. Older bundles remain in the catalog and are not rewritten.

Archive schema version 3 distinguishes a common model-state fingerprint from each report's full source-state fingerprint. The common identity hashes the simulation-configuration source, allowing the simulation-level catalog to group HSR-, HSX-, and DSS-backed reports for the same selected model state even though their report-specific result sources differ. Per-report catalogs emphasize report links, readable capture times, coverage, and quality; each links to the simulation catalog, which presents the latest report of every type and expandable immutable version history.

Python callers should render HTML in memory or use the shared archive writer for on-disk reports. The archive checks derived bundle and catalog destinations before writing. Catalog refreshes replace files rather than overwriting them in place, so an existing hard link does not change the linked file's contents.

## Architecture and policy

Architecture rationale and policy decisions are documented in the [decision log](./decisions/README.md). When changing an architectural default, update or supersede the relevant ADR rather than silently changing the policy.
