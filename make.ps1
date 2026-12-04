# CustodyChain — Windows equivalents of the Makefile targets (PowerShell + Docker Desktop)
#   .\make.ps1 setup | seed | run | worker | test | test-fast | db-down | screenshots
#   .\make.ps1 demo-race | demo-deadlock | demo-append-only | demo-tamper | demo-tamper-full
#   .\make.ps1 demo-failover | demo-mapreduce | demo-gps | demo-all
param([Parameter(Position = 0)][string]$Target = "help")
$ErrorActionPreference = "Stop"
$Py = ".venv\Scripts\python.exe"

function Ensure-Venv {
    if (-not (Test-Path ".venv")) { python -m venv .venv }
    & $Py -m pip install -q -r requirements.txt
}
function Ensure-Env {
    if (-not (Test-Path ".env")) {
        (Get-Content ".env.example") -replace '^DB_MODE=.*', 'DB_MODE=docker' | Set-Content ".env"
    }
    New-Item -ItemType Directory -Force -Path docker\mongo, anchors, evidence_store | Out-Null
    if (-not (Test-Path "docker\mongo\keyfile")) {
        $bytes = New-Object byte[] 756
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        [Convert]::ToBase64String($bytes) | Set-Content -NoNewline "docker\mongo\keyfile"
    }
}

switch ($Target) {
    "setup" {
        Ensure-Venv; Ensure-Env
        docker compose up -d
        Write-Host "waiting for replica-set init..."
        docker wait coc-mongo-init | Out-Null
        docker logs coc-mongo-init | Select-Object -Last 3
        & $Py scripts/setup.py
    }
    "db-down"          { docker compose down }
    "seed"             { & $Py scripts/seed.py }
    "run"              { & $Py -m flask --app app:create_app run --port 5050 }
    "worker"           { & $Py worker/ledger_worker.py }
    "test"             { & $Py -m pytest -q tests }
    "test-fast"        { & $Py -m pytest -q tests -m "not browser" }
    "screenshots"      { & $Py tests/take_screenshots.py }
    "demo-race"        { & $Py demos/demo_race.py }
    "demo-deadlock"    { & $Py demos/demo_deadlock.py }
    "demo-append-only" { & $Py demos/run_sql_demo.py demos/demo_append_only.sql }
    "demo-tamper"      { & $Py demos/demo_tamper.py }
    "demo-tamper-full" { & $Py demos/demo_tamper_full.py }
    "demo-failover"    { & $Py demos/demo_failover.py }
    "demo-mapreduce"   { & $Py demos/demo_mapreduce.py }
    "demo-gps"         { & $Py demos/gps_simulator.py --seal-break }
    "demo-all"         { & $Py demos/run_all.py }
    default            { Get-Content $PSCommandPath | Select-Object -First 5 }
}
