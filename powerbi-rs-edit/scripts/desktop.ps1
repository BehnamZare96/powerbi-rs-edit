param(
    [Parameter(Mandatory=$true)][ValidateSet('doctor','open','model','check','wait','dependencies')][string]$Mode,
    [Parameter(Mandatory=$true)][string]$Config,
    [string]$Report,
    [string]$Session,
    [string]$Plan,
    [string]$Details
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$cfg = Get-Content -Raw -Encoding UTF8 -LiteralPath $Config | ConvertFrom-Json
$exe = (Get-Item -LiteralPath $cfg.desktop_exe).FullName
$version = (Get-Item -LiteralPath $exe).VersionInfo.FileVersion
if ($version.Trim() -ne $cfg.desktop_version) {
    throw "Desktop version $version differs from configured $($cfg.desktop_version)."
}
$bin = Split-Path $exe
$libraries = @('Microsoft.PowerBI.Amo.Core.dll', 'Microsoft.PowerBI.Tabular.dll',
    'Microsoft.PowerBI.Tabular.Json.dll', 'Microsoft.PowerBI.AdomdClient.dll')
$libraries | ForEach-Object {
    if (!(Test-Path -LiteralPath (Join-Path $bin $_) -PathType Leaf)) { throw "Missing Desktop library: $_" }
}
function Read-Json([string]$Path) { Get-Content -Raw -Encoding UTF8 -LiteralPath $Path | ConvertFrom-Json }
function Write-Json([string]$Path, $Data) {
    [IO.File]::WriteAllText($Path, ($Data | ConvertTo-Json -Depth 16), [Text.UTF8Encoding]::new($false))
}
function Output-Json($Data) { $Data | ConvertTo-Json -Depth 16 -Compress }
function Creation-Token($Process) { $Process.CreationDate.ToUniversalTime().Ticks.ToString() }
function Fingerprint($Data) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $raw = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $Data -Depth 8 -Compress))
        [BitConverter]::ToString($sha.ComputeHash($raw)).Replace('-', '').ToLowerInvariant()
    } finally { $sha.Dispose() }
}
function Model-Signature($Model, $Operations) {
    $edited = @($Operations | ForEach-Object { $_.table + '|' + $_.name })
    $tables = @($Model.Tables | Sort-Object Name | ForEach-Object {
        [ordered]@{
            name=$_.Name
            columns=@($_.Columns | Sort-Object Name | ForEach-Object {
                [ordered]@{name=$_.Name; dataType="$($_.DataType)"}
            })
            partitions=@($_.Partitions | Sort-Object Name | ForEach-Object {
                [ordered]@{name=$_.Name; mode="$($_.Mode)"; source="$($_.SourceType)"}
            })
        }
    })
    $relations = @($Model.Relationships | Sort-Object Name | ForEach-Object {
        [ordered]@{name=$_.Name; from="$($_.FromTable.Name).$($_.FromColumn.Name)"
            to="$($_.ToTable.Name).$($_.ToColumn.Name)"; active=$_.IsActive
            filter="$($_.CrossFilteringBehavior)"; fromCardinality="$($_.FromCardinality)"
            toCardinality="$($_.ToCardinality)"}
    })
    $untouched = @($Model.Tables | Sort-Object Name | ForEach-Object {
        $tableName = $_.Name
        $_.Measures | Sort-Object Name | ForEach-Object {
            if (($tableName + '|' + $_.Name) -notin $edited) {
                [ordered]@{table=$tableName; name=$_.Name; expression=$_.Expression
                    format=$_.FormatString; description=$_.Description}
            }
        }
    })
    [ordered]@{
        sha256=(Fingerprint @($tables, $relations, $untouched))
        expected_measure_count=$untouched.Count + $edited.Count
    }
}

if ($Mode -eq 'doctor') {
    Output-Json @{desktop=$exe; version=$version; dlls=$libraries.Count; powershell="$($PSVersionTable.PSVersion)"}
    exit
}
if ($Mode -eq 'wait') {
    $previous = ''
    $stable = 0
    for ($i = 0; $i -lt 90; $i++) {
        Start-Sleep -Seconds 2
        if (!(Test-Path -LiteralPath $Report -PathType Leaf)) { continue }
        $file = Get-Item -LiteralPath $Report
        $stamp = "$($file.Length):$($file.LastWriteTimeUtc.Ticks)"
        if ($file.Length -gt 0 -and $stamp -eq $previous) { $stable++ } else { $stable = 0 }
        $previous = $stamp
        if ($stable -ge 3) {
            # A completed writer must release the file. Do not read it during save.
            try {
                $stream = [IO.File]::Open($Report, 'Open', 'Read', 'None')
                $stream.Dispose()
                Output-Json @{stable=$true; bytes=$file.Length}
                exit
            } catch [System.IO.IOException] { $stable = 0 }
        }
    }
    throw "Native Save As did not produce a closed, stable file: $Report"
}
if ($Mode -eq 'open') {
    $work = (Get-Item -LiteralPath $Report).FullName
    $open = @(Get-CimInstance Win32_Process -Filter "Name='PBIDesktop.exe'")
    if ($open.Count -eq 0) {
        $process = Start-Process -FilePath $exe -ArgumentList ('"' + $work + '"') -PassThru
        $open = @(Get-CimInstance Win32_Process -Filter "ProcessId=$($process.Id)")
    }
    if ($open.Count -ne 1 -or $open[0].ExecutablePath -ne $exe -or
        !$open[0].CommandLine.TrimEnd().EndsWith('"' + $work + '"')) {
        throw 'Close unrelated Desktop sessions. No unique Desktop process was found for this exact file.'
    }
    $owned = $open[0]
    $binding = @{pid=$owned.ProcessId; created=(Creation-Token $owned); file=$work; executable=$exe}
    Write-Json $Session $binding
    Output-Json $binding
    exit
}

$binding = Read-Json $Session
$request = Read-Json $Plan
$expectedFile = if ($Mode -eq 'check') { $request.output } else { $request.working }
if ($binding.file -ne $expectedFile -or $binding.executable -ne $exe) { throw 'Session does not belong to this run.' }
$desktopId = [int]$binding.pid
$owned = Get-CimInstance Win32_Process -Filter "ProcessId=$desktopId"
if (!$owned -or $owned.ExecutablePath -ne $exe -or (Creation-Token $owned) -ne $binding.created -or
    !$owned.CommandLine.TrimEnd().EndsWith('"' + $binding.file + '"')) {
    throw 'Desktop session is stale or belongs to a different report.'
}
$titlePrefix = [IO.Path]::GetFileNameWithoutExtension($binding.file) + ' - '
$modelReady = $false
for ($attempt = 0; $attempt -lt 40; $attempt++) {
    $process = Get-Process -Id $desktopId
    if ($process.MainWindowTitle.StartsWith($titlePrefix, [StringComparison]::OrdinalIgnoreCase)) {
        $modelReady = $true
        break
    }
    Start-Sleep -Seconds 1
}
if (!$modelReady) { throw 'The expected report title did not appear in Desktop.' }

$engine = @(Get-CimInstance Win32_Process -Filter "Name='msmdsrv.exe' AND ParentProcessId=$desktopId")
if ($engine.Count -ne 1 -or $engine[0].ExecutablePath -ne (Join-Path $bin 'msmdsrv.exe')) {
    throw 'Expected exactly one matching local engine child. Wait until Desktop opens the report.'
}
$engineId = [int]$engine[0].ProcessId
$ports = @(Get-NetTCPConnection -OwningProcess $engineId -State Listen |
    Where-Object LocalAddress -in '127.0.0.1','::1' | Select-Object -ExpandProperty LocalPort -Unique)
if ($ports.Count -ne 1) { throw 'Expected exactly one loopback engine port.' }
foreach ($library in $libraries) { [void][Reflection.Assembly]::LoadFrom((Join-Path $bin $library)) }
$server = New-Object Microsoft.AnalysisServices.Tabular.Server
$source = "Data Source=localhost:$($ports[0])"
$server.Connect($source)
try {
    if ($server.Databases.Count -ne 1) { throw 'Expected exactly one Desktop model database.' }
    $db = $server.Databases[0]
    $model = $db.Model
    $changes = 0
    $ops = @($request.operations | Where-Object kind -eq 'measure')
    if ($Mode -eq 'dependencies') { $ops = @() }
    $baselineFile = Join-Path (Split-Path $Plan) 'model-baseline.json'
    if ($Mode -eq 'model' -and !(Test-Path -LiteralPath $baselineFile)) {
        Write-Json $baselineFile (Model-Signature $model $ops)
    }
    foreach ($op in $ops) {
        $table = $model.Tables.Find($op.table)
        if (!$table) { throw "No table named $($op.table)." }
        $measure = $table.Measures.Find($op.name)
        if (!$measure) {
            if ($Mode -eq 'check') { throw "Measure is missing: $($op.name)" }
            if (@($model.Tables | Where-Object { $_.Measures.Contains($op.name) }).Count) {
                throw "A measure named $($op.name) belongs to another table."
            }
            if (!$op.expression) { throw 'Creating a measure requires an expression.' }
            $measure = New-Object Microsoft.AnalysisServices.Tabular.Measure
            $measure.Name = $op.name
            $table.Measures.Add($measure)
            $changes++
        }
        foreach ($field in 'Expression','FormatString','Description') {
            $property = $op.PSObject.Properties[$field]
            if ($property -and ([string]$measure.$field -replace "\r\n","`n").Trim() -cne
                ([string]$property.Value -replace "\r\n","`n").Trim()) {
                if ($Mode -eq 'check') { throw "Persisted $field differs for $($op.name)." }
                $measure.$field = $property.Value
                $changes++
            }
        }
    }
    if ($changes) { $model.SaveChanges() | Out-Null }

    $connection = New-Object Microsoft.AnalysisServices.AdomdClient.AdomdConnection("$source;Catalog=$($db.ID)")
    $connection.Open()
    try {
        if ($Mode -eq 'dependencies') {
            $cmd = $connection.CreateCommand()
            $cmd.CommandText = 'SELECT * FROM $SYSTEM.DISCOVER_CALC_DEPENDENCY'
            try {
                $reader = $cmd.ExecuteReader()
                $rows = [Collections.Generic.List[object]]::new()
                try {
                    while ($reader.Read()) {
                        $row = [ordered]@{}
                        for ($i = 0; $i -lt $reader.FieldCount; $i++) {
                            if ($reader.GetName($i) -notmatch 'EXPRESSION|QUERY') { $row[$reader.GetName($i)] = "$($reader.GetValue($i))" }
                        }
                        $rows.Add($row)
                    }
                } finally { $reader.Dispose() }
                Write-Json $Details @{dependencies=$rows}
                Output-Json @{rows=$rows.Count; details=$Details}
                exit
            } finally { $cmd.Dispose() }
        }
        $expected = @{}
        foreach ($op in @($request.operations | Where-Object kind -eq 'measure')) {
            if ($op.PSObject.Properties['expected_number']) { $expected[$op.name] = [double]$op.expected_number }
        }
        $measureCount = 0
        $evaluations = 0
        $errors = [Collections.Generic.List[object]]::new()
        $notReady = [Collections.Generic.List[object]]::new()
        foreach ($table in $model.Tables) {
            if ($Mode -eq 'check') {
                foreach ($partition in $table.Partitions) {
                    if ("$($partition.State)" -ne 'Ready') { $notReady.Add("$($table.Name)/$($partition.Name)") }
                }
            }
            foreach ($measure in $table.Measures) {
                $measureCount++
                if ("$($measure.State)" -ne 'Ready') { $notReady.Add($measure.Name) }
                if ($Mode -ne 'check' -and !$expected.ContainsKey($measure.Name)) { continue }
                $evaluations++
                $cmd = $connection.CreateCommand()
                $cmd.CommandTimeout = 60
                $cmd.CommandText = 'EVALUATE ROW("v", [' + $measure.Name.Replace(']', ']]') + '])'
                try {
                    $reader = $cmd.ExecuteReader()
                    try {
                        if (!$reader.Read()) { throw 'No row returned.' }
                        if ($expected.ContainsKey($measure.Name)) {
                            $value = $reader.GetValue(0)
                            if ($value -is [DBNull] -or $value -is [string] -or [double]$value -ne $expected[$measure.Name]) {
                                throw 'Numeric assertion failed.'
                            }
                        }
                    } finally { $reader.Dispose() }
                } catch { $errors.Add(@{measure=$measure.Name; error=$_.Exception.Message}) }
                finally { $cmd.Dispose() }
            }
        }
        $result = @{changes=$changes; measures=$measureCount; evaluated=$evaluations; errors=$errors.Count
            not_ready=$notReady.Count; tables=$model.Tables.Count; relationships=$model.Relationships.Count}
        if ($Mode -eq 'check' -and (Test-Path -LiteralPath $baselineFile)) {
            $baseline = Read-Json $baselineFile
            $persisted = Model-Signature $model $ops
            if ($baseline.sha256 -ne $persisted.sha256 -or $baseline.expected_measure_count -ne $measureCount) {
                throw 'Unexpected change to model structure or to an unedited measure.'
            }
            $result.baseline_verified = $true
        }
        Write-Json $Details @{summary=$result; errors=$errors; not_ready=$notReady}
        if ($errors.Count -or $notReady.Count) { throw "Model validation failed. See $Details." }
        Output-Json $result
    } finally { $connection.Dispose() }
} finally { $server.Disconnect() }
