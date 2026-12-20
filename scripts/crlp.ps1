# CRLP commands for Windows. Run from the project folder as: .\crlp <command>
param([string]$Command = 'help', [string]$Option = '', [Parameter(ValueFromRemainingArguments)][string[]]$Rest)

Set-Location (Split-Path -Parent $PSScriptRoot)

function Stop-WithError([string]$message) {
    Write-Host $message -ForegroundColor Red
    exit 1
}

function Test-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Stop-WithError 'Docker was not found. Install Docker Desktop, then try again.'
    }
    docker version --format '{{.Server.Version}}' | Out-Null
    if ($LASTEXITCODE -ne 0) { Stop-WithError 'Docker is not running. Start Docker Desktop, then try again.' }
}

# Creates .env with random passwords, or adds settings that an older .env does not have yet
function Update-EnvFile {
    $have = if (Test-Path .env) { [IO.File]::ReadAllText("$PWD\.env") } else { '' }
    $lines = Get-Content .env.example
    if ($have) { $lines = $lines | Where-Object { $_ -match '^(\w+)=' -and $have -notmatch "(?m)^$($Matches[1])=" } }
    if (-not $lines) { return }
    $new = $lines | ForEach-Object { $_ -replace '=change-me$', "=$([guid]::NewGuid().ToString('N'))" }
    if ($have -and -not $have.EndsWith("`n")) { $have += "`n" }
    [IO.File]::WriteAllText("$PWD\.env", $have + ($new -join "`n") + "`n")
    Write-Host 'Updated .env with random passwords.'
}

# Data from another copy of this project has other passwords than the ones this folder would create
function Test-OtherCopy {
    if ((Test-Path .env) -or $Command -eq 'reset') { return }
    if (docker volume ls --quiet --filter label=com.docker.compose.project=crlp) {
        Stop-WithError ("This computer already has CRLP data, loaded from another folder.`n" +
            "To keep that data, copy the .env file of that folder into this one.`n" +
            'To delete it and load everything again, run ".\crlp reset".')
    }
}

function Initialize-Crlp {
    Test-Docker
    Test-OtherCopy
    Update-EnvFile
}

# A rebuild needs internet now and then. Without it, the images from the last start are used.
function Update-Images {
    docker compose build core_db setup api worker demo
    if ($LASTEXITCODE -eq 0) { return }
    foreach ($image in 'crlp-core-db', 'crlp-setup', 'crlp-services') {
        if (-not (docker image ls --quiet $image)) { Stop-WithError 'The containers could not be built. The first start needs internet access. See the messages above.' }
    }
    Write-Host 'The containers could not be rebuilt, perhaps because there is no internet. Starting the version that was built before.' -ForegroundColor Yellow
}

function Start-Stack {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    Update-Images
    docker compose up --detach --no-build setup  # the databases, then the set-up program
    if ($LASTEXITCODE -ne 0) { Stop-WithError 'The databases did not start. See the messages above.' }
    $id = docker compose ps --all --quiet setup
    docker logs --follow --since (docker inspect --format '{{.State.StartedAt}}' $id) $id
    $code = docker wait $id
    if ($code -ne '0') { Stop-WithError 'Setup failed. Run ".\crlp logs setup" for the full output.' }
    docker compose up --detach --no-build --wait --no-deps api worker demo
    if ($LASTEXITCODE -ne 0) { Stop-WithError 'The services did not start. Run ".\crlp logs api" for details.' }
    Write-Host ('CRLP is ready. Total time: {0:N0} seconds.' -f $timer.Elapsed.TotalSeconds) -ForegroundColor Green
}

switch ($Command) {
    'start' { Initialize-Crlp; Start-Stack }
    'stop' { Initialize-Crlp; docker compose stop; exit $LASTEXITCODE }
    'status' { Initialize-Crlp; docker compose ps --all; exit $LASTEXITCODE }
    'logs' { Initialize-Crlp; if ($Option) { docker compose logs $Option } else { docker compose logs }; exit $LASTEXITCODE }
    'verify' { Initialize-Crlp; docker compose run --rm --no-deps setup python verify.py; exit $LASTEXITCODE }
    'test' { Initialize-Crlp; $parts = @(@($Option) + @($Rest) | Where-Object { $_ }); $image = if ($parts -contains 'web') { 'webtests' } else { 'tests' }; docker compose build --quiet $image; if ($LASTEXITCODE -ne 0 -and -not (docker image ls --quiet "crlp-$image")) { Stop-WithError 'The test programs could not be built. The first test needs internet access.' }; docker compose run --rm $image @parts; exit $LASTEXITCODE }
    'simulate' { Initialize-Crlp; docker compose run --rm --no-deps simulator $Option @Rest; exit $LASTEXITCODE }
    'backup' { Initialize-Crlp; docker compose exec -T -u postgres core_db backup.sh; exit $LASTEXITCODE }
    'reset' {
        Initialize-Crlp
        if ($Option -ne 'yes') {
            $answer = Read-Host 'This deletes all CRLP data and loads it again. Type yes to continue'
            if ($answer -ne 'yes') { Write-Host 'Cancelled.'; exit 1 }
        }
        docker compose down --volumes
        if ($LASTEXITCODE -ne 0) { Stop-WithError 'The old data could not be removed.' }
        Start-Stack
    }
    default {
        Write-Host @'
Usage: .\crlp <command>

  start          Start everything; the first run also creates and loads the data
  stop           Stop everything and keep the data
  status         Show each container and its health
  verify         Check the data in every database
  test [part]    Run the course tests, or one part (2 to 7, api, spoilage, story, drills, load, web), and save the logs
  simulate ...   Send sensor readings as a truck (--help lists the scenarios)
  backup         Back up the core database and start archiving its log
  logs [name]    Show logs, for one service or all of them
  reset [yes]    Delete all data and load it again
'@
        if ($Command -ne 'help') { exit 1 }
    }
}
