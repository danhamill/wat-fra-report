# Browsable example report package

This compact synthetic package contains all three report types for the same `ExampleRain` model state. Open [`index.html`](./index.html) and use the model-state catalog to move between reports.

GitHub Pages publishes the [Hundred Foot Dam catalog](../HundredFootDamSimpleFRA_2023-08-10/A1-HSBS1/catalog.html) instead of this synthetic example.

Included reports:

- Hydrologic Sampler Statistics Report: 10 realizations, 40 complete lifecycles, and 120 events;
- Sampling Season Report: the same 10 realizations, 40 complete lifecycles, and 120 structured HSX events; and
- Output Variable Report: three frequency outputs, 10 realization curves, three outflow convergence quantiles, and 400 Output Variable cells.

Two Output Variable cells intentionally contain no-data so the missing-data workflow is visible. The other two reports are valid with no warnings.

The data are illustrative and are not study results. Result sources (`.hsr`, `.hsx`, and `.dss`) are fingerprinted in each manifest but are not copied into the report bundles, matching production archive behavior. Local source paths were replaced with the generic `C:\example\wat-fra-report\ExampleStudy` path.

For shorter Windows and Git paths, each content-addressed run directory was renamed to `run-example`. This static showcase uses the current project name in its labels and placeholder paths; fingerprints still identify the original synthetic captures.
