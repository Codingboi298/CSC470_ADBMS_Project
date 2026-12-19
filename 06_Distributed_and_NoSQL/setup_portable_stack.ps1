$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$toolsDir = 'D:\CSC470_ADBMS_Project\tools'
New-Item -ItemType Directory -Path $toolsDir -Force | Out-Null

Write-Output '=== 1. Installing pymongo Python package ==='
& 'C:\Users\Neon_\AppData\Local\Python\bin\python.exe' -m pip install --quiet pymongo
if ($LASTEXITCODE -ne 0) { throw 'pip install pymongo failed.' }
& 'C:\Users\Neon_\AppData\Local\Python\bin\python.exe' -c "import pymongo, psycopg; print('pymongo:', pymongo.__version__, '| psycopg:', psycopg.__version__)"

function Find-FirstValidUrl([string[]]$candidates) {
    foreach ($url in $candidates) {
        try {
            $req = [System.Net.HttpWebRequest]::Create($url)
            $req.Method = 'HEAD'
            $req.Timeout = 8000
            $resp = $req.GetResponse()
            $code = [int]$resp.StatusCode
            $resp.Close()
            if ($code -ge 200 -and $code -lt 400) {
                return $url
            }
        } catch {
            continue
        }
    }
    return $null
}

# 2. Portable PostgreSQL
$pgBin = "$toolsDir\pgsql\bin\postgres.exe"
if (-not (Test-Path $pgBin)) {
    Write-Output '=== 2. Probing official EDB PostgreSQL Windows x64 binaries ==='
    $pgUrls = @(
        'https://get.enterprisedb.com/postgresql/postgresql-17.5-1-windows-x64-binaries.zip',
        'https://get.enterprisedb.com/postgresql/postgresql-17.4-1-windows-x64-binaries.zip',
        'https://get.enterprisedb.com/postgresql/postgresql-17.2-1-windows-x64-binaries.zip',
        'https://get.enterprisedb.com/postgresql/postgresql-17.0-1-windows-x64-binaries.zip',
        'https://get.enterprisedb.com/postgresql/postgresql-16.9-1-windows-x64-binaries.zip',
        'https://get.enterprisedb.com/postgresql/postgresql-16.8-1-windows-x64-binaries.zip',
        'https://get.enterprisedb.com/postgresql/postgresql-16.6-1-windows-x64-binaries.zip',
        'https://get.enterprisedb.com/postgresql/postgresql-16.4-1-windows-x64-binaries.zip'
    )
    $pgUrl = Find-FirstValidUrl $pgUrls
    if (-not $pgUrl) { throw 'No valid EDB PostgreSQL portable ZIP URL found.' }
    Write-Output "Downloading: $pgUrl"
    $pgZip = "$toolsDir\pgsql.zip"
    Invoke-WebRequest -Uri $pgUrl -OutFile $pgZip -UseBasicParsing
    Write-Output 'Extracting PostgreSQL...'
    Expand-Archive -Path $pgZip -DestinationPath $toolsDir -Force
    Remove-Item $pgZip -Force
}
if (-not (Test-Path $pgBin)) { throw "postgres.exe missing at $pgBin" }
Write-Output ("PostgreSQL ready: " + (& $pgBin --version))

# 3. Portable MongoDB
$existingMongod = Get-ChildItem -Path "$toolsDir\mongodb" -Filter 'mongod.exe' -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $existingMongod) {
    Write-Output '=== 3. Probing official MongoDB Windows x64 binaries ==='
    $mongoUrls = @(
        'https://fastdl.mongodb.org/windows/mongodb-windows-x86_64-8.0.10.zip',
        'https://fastdl.mongodb.org/windows/mongodb-windows-x86_64-8.0.9.zip',
        'https://fastdl.mongodb.org/windows/mongodb-windows-x86_64-8.0.8.zip',
        'https://fastdl.mongodb.org/windows/mongodb-windows-x86_64-8.0.6.zip',
        'https://fastdl.mongodb.org/windows/mongodb-windows-x86_64-8.0.4.zip',
        'https://fastdl.mongodb.org/windows/mongodb-windows-x86_64-8.0.3.zip',
        'https://fastdl.mongodb.org/windows/mongodb-windows-x86_64-7.0.18.zip',
        'https://fastdl.mongodb.org/windows/mongodb-windows-x86_64-7.0.16.zip',
        'https://fastdl.mongodb.org/windows/mongodb-windows-x86_64-7.0.14.zip'
    )
    $mongoUrl = Find-FirstValidUrl $mongoUrls
    if (-not $mongoUrl) { throw 'No valid MongoDB portable ZIP URL found.' }
    Write-Output "Downloading: $mongoUrl"
    $mongoZip = "$toolsDir\mongodb.zip"
    Invoke-WebRequest -Uri $mongoUrl -OutFile $mongoZip -UseBasicParsing
    Write-Output 'Extracting MongoDB...'
    New-Item -ItemType Directory -Path "$toolsDir\mongodb" -Force | Out-Null
    Expand-Archive -Path $mongoZip -DestinationPath "$toolsDir\mongodb" -Force
    Remove-Item $mongoZip -Force
    $existingMongod = Get-ChildItem -Path "$toolsDir\mongodb" -Filter 'mongod.exe' -Recurse | Select-Object -First 1
}
if (-not $existingMongod) { throw 'mongod.exe not found after extraction.' }
Write-Output ("MongoDB ready: " + (& $existingMongod.FullName --version | Select-Object -First 1))