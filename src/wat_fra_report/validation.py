"""Run-quality checks for normalized HEC-WAT inventories."""

from __future__ import annotations

from collections import Counter

from wat_fra_report.models import (
    ResultInventory,
    RunQualitySummary,
    SimulationConfig,
    SourceReference,
    ValidationFinding,
)


def validate_run(
    simulation: SimulationConfig,
    inventory: ResultInventory,
) -> RunQualitySummary:
    """Validate run state and present results without modifying study files."""
    findings: list[ValidationFinding] = []
    simulation_source = simulation.source or SourceReference(inventory.run_root)

    def add(
        severity: str,
        code: str,
        message: str,
        source: SourceReference = simulation_source,
        realization: int | None = None,
        lifecycle: int | None = None,
    ) -> None:
        findings.append(
            ValidationFinding(
                severity=severity,
                code=code,
                message=message,
                source=source,
                realization=realization,
                lifecycle=lifecycle,
            )
        )

    if simulation.compute_error:
        add("error", "simulation-compute-error", "Simulation metadata reports a compute error")
    if not simulation.has_computed:
        add("warning", "simulation-not-computed", "Simulation metadata does not report a completed compute")

    if inventory.realization_count == 0:
        add("error", "no-present-realizations", "No realization directories were discovered")
    if inventory.lifecycle_count == 0:
        add("error", "no-present-lifecycles", "No lifecycle directories were discovered")

    if inventory.realization_count != simulation.configured_realizations:
        add(
            "warning",
            "realization-coverage-mismatch",
            f"Configured realizations: {simulation.configured_realizations}; present realizations: {inventory.realization_count}",
        )
    if inventory.lifecycle_count != simulation.configured_lifecycles:
        add(
            "warning",
            "lifecycle-coverage-mismatch",
            f"Configured lifecycles: {simulation.configured_lifecycles}; present lifecycles: {inventory.lifecycle_count}",
        )

    identities = Counter(
        (result.realization, result.lifecycle) for result in inventory.lifecycles
    )
    for (realization, lifecycle), count in identities.items():
        if count > 1:
            add(
                "error",
                "duplicate-lifecycle-identity",
                f"Realization {realization}, lifecycle {lifecycle} occurs {count} times",
                next(
                    item.source
                    for item in inventory.lifecycles
                    if item.realization == realization and item.lifecycle == lifecycle
                ),
                realization,
                lifecycle,
            )

    configured_sampler = simulation.hydrologic_sampler.name
    for result in inventory.lifecycles:
        for finding in result.findings:
            add(
                finding.severity,
                "hsr-parse-finding",
                finding.message,
                finding.source,
                result.realization,
                result.lifecycle,
            )
        for event in result.events:
            if event.scaling_target is not None:
                duration = f" ({event.duration})" if event.duration else ""
                add(
                    "warning",
                    "hsr-scaling-failed",
                    f"Realization {result.realization}, lifecycle {result.lifecycle}, "
                    f"water year {event.water_year}: scaling failed at {event.location}{duration}. "
                    f"Attempted magnitude: {event.scaling_target}; actual magnitude: {event.magnitude}.",
                    event.source,
                    result.realization,
                    result.lifecycle,
                )
        if result.sampler_name is not None and result.sampler_name != configured_sampler:
            add(
                "error",
                "sampler-name-mismatch",
                f"HSR sampler {result.sampler_name!r} does not match configured sampler {configured_sampler!r}",
                result.source,
                result.realization,
                result.lifecycle,
            )

    if inventory.lifecycle_count > 0 and inventory.complete_lifecycle_count == inventory.lifecycle_count:
        add(
            "information",
            "all-present-lifecycles-complete",
            f"All {inventory.lifecycle_count} present lifecycles are complete",
            SourceReference(inventory.run_root),
        )

    severity_counts = Counter(finding.severity for finding in findings)
    return RunQualitySummary(
        errors=severity_counts["error"],
        warnings=severity_counts["warning"],
        information=severity_counts["information"],
        findings=tuple(findings),
    )
