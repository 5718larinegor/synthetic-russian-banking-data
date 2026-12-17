# Windows quick start. No overwrites, automatic download or server configuration.
param(
    [string]$Database = 'srb_beta_local',
    [int]$Port = 5433,
    [ValidateSet('demo','full')][string]$Profile = 'demo',
    [switch]$Resume,
    [switch]$Export
)
$ErrorActionPreference='Stop'
$Profile = $Profile.ToLowerInvariant()
if ($Database -cnotmatch '^srb_beta_[a-z0-9_]{1,48}$') { throw 'Expected srb_beta_<name>' }
$env:SRB_DB=$Database
$env:PGPORT="$Port"
if (!$env:PGHOST) { $env:PGHOST='127.0.0.1' }
if (!$env:PGUSER) { $env:PGUSER='postgres' }
$env:PGCLIENTENCODING='UTF8'
$env:PYTHONIOENCODING='utf-8'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    if (!$Resume) {
        createdb -T template0 -E UTF8 $Database
        if ($LASTEXITCODE) {throw 'Cannot create an empty DB. For an existing beta use -Resume.'}
        psql -X -v ON_ERROR_STOP=1 -q -d $Database -f sql/schema.sql -f sql/public_projection.sql
        if ($LASTEXITCODE) {throw 'Schema failed'}
    }
    python -u -m generator.pipeline.run --profile $Profile --seed 42
    if ($LASTEXITCODE) {throw 'Generation or verification failed'}
    if ($Profile -eq 'demo') {
        python -m unittest tests.test_beta
        if ($LASTEXITCODE) {throw 'Regression tests failed'}
    }
    python -m validation.check
    if ($LASTEXITCODE) {throw 'Core invariants failed'}
    python -m validation.independent_checks
    if ($LASTEXITCODE) {throw 'Independent checks failed'}
    if ($Export) {
        $dest = "exports/out/$Database"
        python -m exports.export --profile $Profile --out $dest
        if ($LASTEXITCODE) {throw 'Export failed or destination already exists'}
        python -m exports.verify $dest
        if ($LASTEXITCODE) {throw 'Export comparison failed'}
    }
} finally {
    Pop-Location
}
