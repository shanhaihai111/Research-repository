# Optional local diagnostic entry point. GitHub Actions is the production scheduler.
$Project = Split-Path -Parent $PSScriptRoot
$Python = "python"
Set-Location $Project
& $Python .\src\run_routes_weekly.py --no-email
exit $LASTEXITCODE
