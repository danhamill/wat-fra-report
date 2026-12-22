# HEC-WAT DSS test fixture

`rainfra-realization-split-wat-output.dss` is an unchanged aggregate DSS produced by HEC-WAT for the local `RainFRA-RealizationSplit-20261210` study. It was copied from:

```text
runs/Existing_Conditions/RainFRA/RainFRA.dss
```

Fixture identity:

- Size: 829,520 bytes
- SHA-256: `d4c8bc5cc6b57cb30bd47bea72beb66bedb4bfd6322d75640e190aaf54da7db8`
- DSS records: 46
- Paired-data records: 43
- Location-info records: 3

The file contains actual HEC-WAT aggregate output for Hydrologic Sampling and ResSim, including D-parts `Frequency`, `Frequency Thin`, and `Output Variable`. It contains complete realization-1 records and partially reported realization-2 records with native HEC-DSS undefined values. This makes the fixture useful for verifying both successful reads and incomplete-result handling.

Representative records used by the portable tests include:

- a complete 100-ordinate, one-curve realization `Frequency` record;
- a 550-ordinate, one-curve `Frequency Thin` record with 391 native no-data values;
- a complete realization-1 `Output Variable` record with 50 event rows and two lifecycle curves, producing 100 cells; and
- a partial realization-2 `Output Variable` record with 50 native rows and nine lifecycle curves, producing 450 cells with 391 no-data values.

The partial Output Variable record retains all 50 native rows per lifecycle curve, but only 30 ordinates validate as positive integer event numbers; its repeated native undefined ordinates are retained and reported rather than renumbered or dropped. These dimensions describe this fixture, not a universal WAT output shape. The completed RainFRA study used for optional compatibility evidence has different 33-by-20 Output Variable records.

Tests must treat this fixture as read-only and verify that its size, modification time, and SHA-256 remain unchanged. Do not regenerate it during test execution. Synthetic records are appropriate for valid normalization combinations absent from the fixture, such as multi-curve frequency data. Native objects or mocks remain appropriate only for malformed shapes and failure states that valid WAT-produced output cannot represent.
