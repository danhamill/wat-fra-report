[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateScript({ Test-Path -LiteralPath $_ -PathType Container })]
    [string] $Study,

    [Parameter(Mandatory)]
    [string] $Simulation,

    [string] $OutputRoot,

    [switch] $OpenReport
)

$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    Write-Host "Validating $Simulation..."
    $validationText = & uv run wat-fra-report validate --study $Study --simulation $Simulation
    $validationExitCode = $LASTEXITCODE
    if ($validationExitCode -ne 0) {
        $validationText | Write-Output
        throw "wat-fra-report validation failed with exit code $validationExitCode"
    }

    $validation = ($validationText -join [Environment]::NewLine) | ConvertFrom-Json
    Write-Host (
        "Validation passed: {0} errors, {1} warnings, {2} informational findings" -f
        $validation.quality.errors,
        $validation.quality.warnings,
        $validation.quality.information
    )

    $reportArguments = @(
        "run",
        "wat-fra-report",
        "report",
        "hydrologic-sampler-statistics",
        "--study",
        $Study,
        "--simulation",
        $Simulation
    )
    if ($OutputRoot) {
        $reportArguments += @("--output-root", $OutputRoot)
    }

    Write-Host "Generating report..."
    $reportText = & uv @reportArguments
    if ($LASTEXITCODE -ne 0) {
        $reportText | Write-Output
        throw "wat-fra-report report generation failed"
    }

    $report = ($reportText -join [Environment]::NewLine) | ConvertFrom-Json
    $archiveAction = if ($report.reused) { "Reused" } else { "Created" }
    Write-Host "$archiveAction report bundle $($report.bundle_fingerprint)"
    Write-Host "Model state: $($report.state_fingerprint)"
    Write-Host "Report: $($report.report)"
    Write-Host "Manifest: $($report.manifest)"
    Write-Host "Catalog: $($report.catalog)"
    if ($OpenReport) {
        Start-Process -FilePath $report.report
    }
}
finally {
    Pop-Location
}
