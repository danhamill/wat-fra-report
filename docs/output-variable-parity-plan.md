# Output Variable paired-data parity plan

## Goal and boundary

Bring aggregate-DSS records with D-part `Output Variable` through the same metadata, pathname-generation, and read-only adapter layers as `Frequency` and `Frequency Thin` before shared pandas normalization.

This track includes event-by-lifecycle paired tables from the aggregate simulation DSS. It does not read lifecycle DSS time series, join cells to HSX events, or add report rendering.

## Verified RainFRA structure

A full read-only catalog and record scan established:

- Eight `OutputVariables` declarations produce eight output families: three Scripting results and five Hydrologic Sampling results, including `Bin Weight`.
- Each output has 333 realization records, for 2,664 records total.
- Every record is paired data with 33 event ordinates and 20 lifecycle curves, yielding 660 cells per output and realization.
- Ordinates are strictly ascending integer event numbers 1 through 33.
- Curve labels are global lifecycle labels. Realization index 0 contains `lifecycle 1` through `lifecycle 20`; realization index 332 contains `lifecycle 6641` through `lifecycle 6660`.
- The F-part uses the same zero-based realization grammar as `Frequency`: `C:<index>|<alternative>:<analysis-period>`.
- HEC-DSS undefined data uses the finite sentinel exposed by `hecdss.hecdss.DSS_UNDEFINED_VALUE`, currently `-3.4028234663852886e+38`; pandas does not recognize it as missing automatically.

## OV-1: generalize `.simulation` output metadata

1. Use a common DSS output declaration model without duplicating all metadata fields.
2. Retain separate `frequency_outputs` and `output_variables` collections so report contracts remain explicit.
3. Parse `OutputVariables` beneath every model alternative and the hydrologic-event alternative.
4. Preserve owner program/name, element tag/class/plugin, name, description, units, `pdcFileName`, `pdcDSSPath`, X/Y metadata, label, statistic, data location, and `SrcFile` when present.
5. Keep malformed or incomplete declarations available for report-specific preflight; existing reports must not depend on valid DSS output metadata.

**Status: completed.** A shared `DssOutputDeclaration` model backs separate `frequency_outputs` and `output_variables` collections. Parsing includes every model alternative and the hydrologic-event alternative, including optional `Statistic`, `DataLocationName`, and `SrcFile` values. RainFRA produced all eight expected declarations.

## OV-2: generate and validate realization paths

1. Reuse the six-part pathname parser and realization expansion because `Output Variable` uses the same realization F-part grammar as `Frequency`.
2. Require D-part `Output Variable` while preserving A, B, C, and E exactly.
3. Generate indices `0..NumRealizations-1` and expose one-based realization numbers separately.
4. Resolve `pdcFileName` with the same study-root and run-identity validation.
5. Validate every generated path against the DSS catalog and require paired-data record type.
6. Do not derive a thin record; no `Output Variable Thin` family was observed.

**Status: completed.** `generate_output_variable_pathnames` requires D-part `Output Variable`, reuses strict run-identity and realization validation, and preserves all other pathname parts. Eight live declarations generated 2,664 unique paths, all of which resolved through the paired-data adapter.

## OV-3: define table semantics and configured expectations

For each record, retain:

- owning program, model alternative, and output variable;
- zero-based realization index and one-based realization number;
- event number from the ordinate;
- source lifecycle label and parsed global lifecycle number;
- lifecycle position within the realization when it can be validated;
- value, units, type, source DSS file, and source pathname; and
- explicit missing-value state.

Derive configured expectations only when metadata divides cleanly:

- lifecycles per realization from `NumLifeCycles / NumRealizations`;
- expected event rows per lifecycle from `YearsInRealization / lifecycles_per_realization`.

If either ratio is non-integral, preserve the native table and emit a structured finding rather than forcing dimensions. Validate integer, unique, ascending event ordinates and lifecycle-label uniqueness. Treat label/metadata disagreement as a finding; never silently renumber a source label.

**Status: completed.** `dss_output_variables.py` produces immutable event-by-lifecycle cells with source provenance and validates configured ratios, dimensions, positive integer event ordinates, global lifecycle labels, and pathname realization identity. Invalid native tables remain present with structured findings.

## OV-4: normalize HEC-DSS no-data explicitly

1. Verify the official HEC-DSS undefined sentinel through a temporary paired-data DSS round trip.
2. Use one centralized missing-value predicate at the adapter boundary.
3. Convert native undefined cells to `None` while preserving row and curve positions.
4. Expose a missing-value count.
5. Preserve finite zero and negative values that are not the sentinel.
6. In pandas, convert `None` to a documented nullable/NaN representation while retaining rows.
7. Keep missing cells distinct from missing DSS records and missing realizations. No-data is a result-completeness finding, not `dss-read-failed`.
8. Default unexpected undefined cells to error-level incomplete-realization findings identifying output, realization, lifecycle, and event and recommending a rerun.
9. Do not infer a cause from the sentinel alone. A documented optional-output or known compute condition may downgrade severity without hiding missingness.
10. Exclude missing cells from calculations only with explicit counts and incomplete status.

**Status: completed.** A compatibility probe proved exact sentinel round-trip behavior, and adapter integration tests now exercise native undefined values from a committed HEC-WAT-produced DSS fixture. The adapter converts only that sentinel to `None`, exposes missing counts, and preserves zero and negative values. Output normalization emits coordinate-specific incomplete-realization findings with rerun guidance. Warning downgrades require a documented explanation and never mark the table complete.

## OV-5: prove adapter parity

Fixture-backed adapter tests and focused in-memory normalization tests cover:

- one 33-by-20-style `Output Variable` table;
- zero-based realization expansion and global lifecycle labels;
- undefined cells in the first, middle, and final positions;
- multiple missing cells without row or column loss;
- incomplete-realization findings with output/realization/lifecycle/event coordinates and rerun guidance;
- documented severity downgrade without hiding missingness;
- legitimate zero and negative values;
- malformed event ordinates, duplicate lifecycle labels, and dimension mismatches;
- missing catalog paths and wrong record types; and
- byte-identical DSS state before and after reads.

**Status: completed.** The live parity check read all 2,664 records, normalized 24 first/middle/final representative tables, found zero undefined cells, completed in 1.721 seconds, and preserved the 195,576,400-byte source fingerprint with zero native writes.

## Exit criteria and handoff

Parity required both selected record families to pass through:

- `.simulation` declaration parsing;
- safe aggregate-file resolution;
- strict pathname generation;
- catalog and paired-data validation;
- immutable read-only records;
- explicit HEC-DSS no-data representation; and
- a committed WAT-produced DSS fixture plus optional live evidence.

**Status: parity reached.** `Frequency`, `Frequency Thin`, and `Output Variable` records are ready for Phase 5 of the main aggregate DSS integration plan. Phase 5 must produce separate frequency-point and output-variable-cell pandas tables because their row semantics differ.
