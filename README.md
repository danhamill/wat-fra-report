# wat-fra-report

Read-only study inspection, validation, and durable self-contained HTML reporting for HEC-WAT Hydrologic Sampling. Source studies and run results are never modified; report archives are written outside `runs`.

`wat-fra-report` explicitly selects one WAT simulation, follows its configured model linkage, compares configured scope with present results, and generates independent Hydrologic Sampler Statistics, Output Variable, and Sampling Season reports. Report types have separate input contracts and archive namespaces.

[Browse the hosted Hundred Foot Dam report catalog](https://danhamill.github.io/wat-fra-report/).

## Quick start

Requirements: Python 3.11 or newer and [`uv`](https://docs.astral.sh/uv/).

From the repository root, set `$Study` to your study folder and `$Simulation` to the simulation you want to report on. The example assumes the study folder is next to the repository.

```powershell
uv sync

$Study = "..\RainFRA"
$Simulation = "RainFRA"

uv run wat-fra-report validate --study $Study --simulation $Simulation
uv run wat-fra-report report hydrologic-sampler-statistics --study $Study --simulation $Simulation
uv run wat-fra-report report output-variable-report --study $Study --simulation $Simulation
```

Reports are archived outside the disposable `runs` directory. The default content-addressed bundle is:

```text
<study-parent>\wat-fra-report\<study>\<simulation>\
|-- catalog.html
`-- <report-type>\
    |-- catalog.html
    |-- catalog.json
    `-- run-<bundle-fingerprint>\
        |-- report.html
        |-- manifest.json
        `-- sources\
```

If the new archive folder is absent and an existing `wat-hydro-reports` folder is present, reports continue to use that folder. Use `--output-root` to choose a different location.

The simulation catalog groups all report types by their shared simulation-configuration model state and links to the latest report of each type. Each report-type catalog presents its immutable version history in a human-readable table. Unchanged source state and report revision reuse the same immutable bundle. The manifest records model-state and report-specific source-state fingerprints separately from the report bundle fingerprint. Changed source content or a changed report schema/renderer revision creates a new bundle.

## Common commands

```powershell
# Emit normalized simulation configuration and present-result inventory as JSON
uv run wat-fra-report inventory --study $Study --simulation $Simulation

# Validate compute state, coverage, lifecycle results, and sampler identity
uv run wat-fra-report validate --study $Study --simulation $Simulation

# Verify byte-exact parsing of the selected simulation, its sampler, and present HSR files
uv run wat-fra-report verify-roundtrip --study $Study --simulation $Simulation

# Archive the Hydrologic Sampler Statistics Report
uv run wat-fra-report report hydrologic-sampler-statistics --study $Study --simulation $Simulation

# Generate the aggregate-DSS Output Variable Report
uv run wat-fra-report report output-variable-report --study $Study --simulation $Simulation

# Generate the independent HSX-based Sampling Season Report
uv run wat-fra-report report sampling-season --study $Study --simulation $Simulation

# Select a different archive collection root
uv run wat-fra-report report hydrologic-sampler-statistics --study $Study --simulation $Simulation --output-root "..\Reports\wat-fra-report"
```

Simulation selection can be a name, a `.simulation` path relative to the study, or an absolute path. Explicit selection prevents reporting from the wrong simulation (a study alternative paired with an analysis period).

## Documentation and examples

- [User guide](docs/user-guide.md): installation, study structure, complete command workflow, output interpretation, automation, and troubleshooting
- [Hydrologic Sampler Statistics Report](docs/reports/hydrologic-sampler-statistics.md): how to interpret realization curves and sampled events for HEC-WAT’s Correlated Flow Frequency Curves method
- [Developer guide](docs/developer-guide.md): development setup, local quality checks, and architecture guidance
- [HEC-WAT terminology](docs/hec-wat-terminology.md): study and model alternatives, FRA sampling, and report terminology
- [HEC-WAT DSS paths and run folders](docs/hec-wat-dss-paths.md): aggregate and lifecycle DSS locations, pathname structure, and realization indexing
- [Aggregate DSS integration plan](docs/aggregate-dss-integration-plan.md): implementation phases, acceptance contract, traceability audit, and remaining Phase 7 work
- [Browsable report package](examples/report-package/README.md): all three report types for one compact, synthetic ten-realization model state
- [Hundred Foot Dam example reports](https://danhamill.github.io/wat-fra-report/): one version of each report, with study-relative provenance and no raw source copies. Use [the example export script](examples/export-report-example.py) to create a sanitized copy of an existing archive.
- [PowerShell workflow](examples/run-study-report.ps1): validate, generate, and optionally open a report
- [Architecture decisions](docs/decisions/README.md): source authority and discovery rationale

Run the reusable example from the repository root with the same settings:

```powershell
.\examples\run-study-report.ps1 `
    -Study $Study `
    -Simulation $Simulation `
    -OpenReport
```

## Source authority

| Source | Authority |
| --- | --- |
| `.simulation` | Simulation configuration, model linkage, configured dimensions, and run metadata |
| `.hs` | Configured hydrologic inputs and probability thresholds |
| `.hsr` | Realization-specific distributions, exceedance probabilities, and generated events |
| `.hsx` | Structured sampled dates, sampling windows, hydrograph bounds, shape sets, and event provenance |
| Aggregate simulation `.dss` | Catalog presence, paired-data dimensions, native ordinates and labels, result values, units and types, and DSS no-data cells for declared aggregate outputs |
| Filesystem | Results that are actually present |

Configured and present scope remain separate throughout inventory, validation, and reporting.

## Development

See the [developer guide](docs/developer-guide.md) for setup, quality checks, and test details.
