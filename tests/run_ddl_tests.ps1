param([int]$Port=5433)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$env:PGPORT="$Port"
if (!$env:PGHOST) { $env:PGHOST='127.0.0.1' }
if (!$env:PGUSER) { $env:PGUSER='postgres' }
$env:PGCLIENTENCODING='UTF8'
$previous=$env:SRB_DB
$env:SRB_DB='srb_beta_ddl_'+[guid]::NewGuid().ToString('N').Substring(0,8)
Push-Location $root
try {
    Write-Output "Creating isolated test database $env:SRB_DB"
    createdb -T template0 -E UTF8 $env:SRB_DB
    if ($LASTEXITCODE) {throw 'Cannot create test database'}
    psql -X -q -v ON_ERROR_STOP=1 -d $env:SRB_DB -f sql/schema.sql -f sql/srb_anno.sql -f sql/public_projection.sql
    if ($LASTEXITCODE) {throw 'Schema failed'}
    python -m tests.test_ddl_pg16
    if ($LASTEXITCODE) {throw 'DDL tests failed'}
} finally {
    $env:SRB_DB=$previous
    Pop-Location
}
