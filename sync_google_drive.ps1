# One-way local copy into the Google Drive folder.
# Cloud upload is performed by the Drive desktop app and is not checked here.
param(
    [string[]]$ExtraTmp = @()
)

$ErrorActionPreference = "Continue"
$SourceRoot = [IO.Path]::GetFullPath((Split-Path -Parent $MyInvocation.MyCommand.Path))
$DestRoot = [IO.Path]::GetFullPath((Join-Path (Split-Path -Parent $SourceRoot) "_GoogleDrive\NewsCrawler2.0"))
$LockPath = Join-Path $env:TEMP "NewsCrawler2.0-gdrive-sync.lock"

$DirectoryAllow = @(
    "common", "steps", "admin", "tools", "tests", "docs", "config", "logs", "output_json", "output_excel"
)
$RootFiles = @(
    "README.md", "requirements.txt", "run_daily.bat", "main.py", ".gitignore", ".env.example", "sync_google_drive.ps1",
    "profile_comparison.csv", "article_comparison.csv", "query_comparison.csv", "review_cases.csv", "review_manifest.json"
)
$TmpAllow = @("tmp\final_review")
$ExcludeDirNames = @(
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules",
    ".cursor", ".vscode", ".idea", "subscribers", "diagnose", "_GoogleDrive"
)
$ExcludeFileGlobs = @("*.tmp", "*.temp", "*.partial", "~$*", "desktop.ini", "Thumbs.db", ".env")

$script:Blocked = New-Object System.Collections.Generic.List[object]
$script:Notes = New-Object System.Collections.Generic.List[string]
$script:CopyFailed = $false
$script:LockOwned = $false

function Add-Note([string]$Message) {
    $script:Notes.Add($Message) | Out-Null
    Write-Output $Message
}

function Test-ReparsePoint([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    $item = Get-Item -LiteralPath $Path -Force
    return [bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint)
}

function Get-SecretReason([string]$Path) {
    $leaf = [IO.Path]::GetFileName($Path)
    if ($leaf -eq ".env" -or ($leaf.StartsWith(".env.") -and $leaf -ne ".env.example")) {
        return "env_file"
    }
    $ext = [IO.Path]::GetExtension($Path).ToLowerInvariant()
    $textExt = @(".txt", ".json", ".py", ".md", ".js", ".csv", ".example", ".bat", ".ps1", ".log", ".gitignore")
    if ($textExt -notcontains $ext) { return $null }
    $patterns = @(
        @{ Name = "openai_key"; Regex = [regex]"sk-[A-Za-z0-9]{20,}" },
        @{ Name = "telegram_bot"; Regex = [regex]"\d{8,10}:[A-Za-z0-9_-]{30,}" },
        @{ Name = "chat_id_value"; Regex = [regex]"chat_id=\d{5,}" },
        @{ Name = "private_key"; Regex = [regex]"-----BEGIN [A-Z ]*PRIVATE KEY-----" }
    )
    if (-not $leaf.EndsWith(".example")) {
        $patterns += @{ Name = "secret_assignment"; Regex = [regex]"(?m)^[ \t]*(NAVER_CLIENT_ID|NAVER_CLIENT_SECRET|OPENAI_API_KEY|TELEGRAM_BOT_TOKEN|TELEGRAM_CHAT_ID)=\S+" }
    }
    try {
        $text = [IO.File]::ReadAllText($Path)
    } catch {
        return "locked_file"
    }
    foreach ($pattern in $patterns) {
        if ($pattern.Regex.IsMatch($text)) { return $pattern.Name }
    }
    return $null
}

function Add-Block([string]$RelativePath, [string]$Reason) {
    $script:Blocked.Add([pscustomobject]@{ Path = $RelativePath; Reason = $Reason }) | Out-Null
}

function Test-UnderRoot([string]$Path, [string]$Root) {
    $full = [IO.Path]::GetFullPath($Path)
    $base = [IO.Path]::GetFullPath($Root)
    if (-not $base.EndsWith("\")) { $base = $base + "\" }
    return $full.Equals($base.TrimEnd("\"), [StringComparison]::OrdinalIgnoreCase) -or $full.StartsWith($base, [StringComparison]::OrdinalIgnoreCase)
}

function Get-RelativeFiles([string]$RelativeDir) {
    $root = Join-Path $SourceRoot $RelativeDir
    if (-not (Test-Path -LiteralPath $root)) { return @() }
    if (Test-ReparsePoint $root) {
        Add-Note ("SKIP reparse " + $RelativeDir)
        return @()
    }
    $files = New-Object System.Collections.Generic.List[string]
    $stack = New-Object System.Collections.Generic.Stack[string]
    $stack.Push($root)
    while ($stack.Count -gt 0) {
        $current = $stack.Pop()
        if (Test-ReparsePoint $current) { continue }
        foreach ($dir in [IO.Directory]::GetDirectories($current)) {
            $name = [IO.Path]::GetFileName($dir)
            if ($ExcludeDirNames -contains $name) { continue }
            if (-not (Test-ReparsePoint $dir)) { $stack.Push($dir) }
        }
        foreach ($file in [IO.Directory]::GetFiles($current)) {
            $name = [IO.Path]::GetFileName($file)
            $skip = $false
            foreach ($glob in $ExcludeFileGlobs) {
                if ($name -like $glob) { $skip = $true; break }
            }
            if ($skip) { continue }
            $files.Add($file) | Out-Null
        }
    }
    return $files
}

function Invoke-RoboCopy([string]$Source, [string]$Destination, [string[]]$ExcludeNames) {
    if (-not (Test-Path -LiteralPath $Source)) { return 0 }
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    $args = @(
        $Source, $Destination, "/E", "/XJ", "/SL", "/R:1", "/W:1",
        "/COPY:DAT", "/DCOPY:DAT", "/NFL", "/NDL", "/NP", "/XJD", "/XJF"
    )
    foreach ($name in $ExcludeDirNames) { $args += "/XD"; $args += $name }
    foreach ($glob in $ExcludeFileGlobs) { $args += "/XF"; $args += $glob }
    foreach ($name in $ExcludeNames) { $args += "/XF"; $args += $name }
    & robocopy @args | Out-Null
    $code = $LASTEXITCODE
    if ($code -ge 8) {
        $script:CopyFailed = $true
        Add-Note ("ROBOCOPY_FAIL " + $Source + " code=" + $code)
    }
    return $code
}

function Remove-BlockedFromDestination {
    foreach ($item in $script:Blocked) {
        $dest = Join-Path $DestRoot $item.Path
        if (Test-Path -LiteralPath $dest) {
            Remove-Item -LiteralPath $dest -Force -ErrorAction SilentlyContinue
            Add-Note ("REMOVED_DEST_SECRET " + $item.Path + " reason=" + $item.Reason)
        }
    }
}

function Get-DestinationExtras([System.Collections.Generic.HashSet[string]]$Expected) {
    $extras = New-Object System.Collections.Generic.List[string]
    if (-not (Test-Path -LiteralPath $DestRoot)) { return $extras }
    $stack = New-Object System.Collections.Generic.Stack[string]
    $stack.Push($DestRoot)
    while ($stack.Count -gt 0) {
        $current = $stack.Pop()
        foreach ($dir in [IO.Directory]::GetDirectories($current)) {
            if (-not (Test-ReparsePoint $dir)) { $stack.Push($dir) }
        }
        foreach ($file in [IO.Directory]::GetFiles($current)) {
            $relative = $file.Substring($DestRoot.Length).TrimStart("\")
            if ($relative -eq "_sync_report.txt") { continue }
            if (-not $Expected.Contains($relative)) { $extras.Add($relative) | Out-Null }
        }
    }
    return $extras
}

if (Test-Path -LiteralPath $LockPath) {
    $existing = Get-Content -LiteralPath $LockPath -ErrorAction SilentlyContinue | Select-Object -First 1
    $running = $null
    if ($existing) { $running = Get-Process -Id $existing -ErrorAction SilentlyContinue }
    if ($running) {
        Add-Note ("SKIP already_running pid=" + $existing)
        exit 0
    }
}
Set-Content -LiteralPath $LockPath -Value $PID -Encoding ascii
$script:LockOwned = $true

try {
    if ((Split-Path -Leaf $SourceRoot) -ne "NewsCrawler2.0") {
        Add-Note "ABORT source_is_not_newscrawler"
        exit 1
    }
    if ((Split-Path -Leaf (Split-Path -Parent $DestRoot)) -ne "_GoogleDrive") {
        Add-Note "ABORT destination_is_not_under_google_drive"
        exit 1
    }
    if ((Test-UnderRoot $DestRoot $SourceRoot) -or (Test-UnderRoot $SourceRoot $DestRoot)) {
        Add-Note "ABORT source_and_destination_overlap"
        exit 1
    }
    if (Test-ReparsePoint $SourceRoot) {
        Add-Note "ABORT source_reparse_point"
        exit 1
    }
    $driveRoot = Split-Path -Parent $DestRoot
    if (-not (Test-Path -LiteralPath $driveRoot)) {
        Add-Note "ABORT google_drive_folder_missing"
        exit 1
    }
    if (Test-ReparsePoint $driveRoot) {
        Add-Note "ABORT google_drive_reparse_point"
        exit 1
    }
    New-Item -ItemType Directory -Force -Path $DestRoot | Out-Null

    $expected = New-Object "System.Collections.Generic.HashSet[string]" ([StringComparer]::OrdinalIgnoreCase)
    $jobs = New-Object System.Collections.Generic.List[string]
    foreach ($dir in $DirectoryAllow) { $jobs.Add($dir) | Out-Null }
    foreach ($dir in $TmpAllow) { $jobs.Add($dir) | Out-Null }
    foreach ($extra in $ExtraTmp) {
        $relative = ($extra -replace "/", "\").TrimStart("\")
        if ($relative -match "\.\." -or $relative -notmatch "^tmp\\[^\\].+") {
            Add-Note ("REJECT extra_tmp " + $relative)
            continue
        }
        $full = [IO.Path]::GetFullPath((Join-Path $SourceRoot $relative))
        if (-not (Test-UnderRoot $full (Join-Path $SourceRoot "tmp"))) {
            Add-Note ("REJECT extra_tmp_outside " + $relative)
            continue
        }
        $jobs.Add($relative) | Out-Null
    }

    $excludeNamesByDir = @{}
    foreach ($relativeDir in $jobs) {
        $fullDir = Join-Path $SourceRoot $relativeDir
        if (-not (Test-Path -LiteralPath $fullDir)) { continue }
        $blockedNames = New-Object System.Collections.Generic.List[string]
        $keptNames = New-Object System.Collections.Generic.List[string]
        foreach ($file in (Get-RelativeFiles $relativeDir)) {
            $relative = $file.Substring($SourceRoot.Length).TrimStart("\")
            $reason = Get-SecretReason $file
            $leaf = [IO.Path]::GetFileName($file)
            if ($reason) {
                Add-Block $relative $reason
                $blockedNames.Add($leaf) | Out-Null
                continue
            }
            $keptNames.Add($leaf) | Out-Null
            [void]$expected.Add($relative)
        }
        $excludeNamesByDir[$relativeDir] = @($blockedNames | Where-Object { $keptNames -notcontains $_ } | Select-Object -Unique)
    }

    foreach ($fileName in $RootFiles) {
        $full = Join-Path $SourceRoot $fileName
        if (-not (Test-Path -LiteralPath $full)) { continue }
        if (Test-ReparsePoint $full) {
            Add-Note ("SKIP reparse " + $fileName)
            continue
        }
        $reason = Get-SecretReason $full
        if ($reason) {
            Add-Block $fileName $reason
            continue
        }
        [void]$expected.Add($fileName)
        $destFile = Join-Path $DestRoot $fileName
        $sourceInfo = Get-Item -LiteralPath $full
        $copy = $true
        if (Test-Path -LiteralPath $destFile) {
            $destInfo = Get-Item -LiteralPath $destFile
            if ($destInfo.Length -eq $sourceInfo.Length -and $destInfo.LastWriteTimeUtc -ge $sourceInfo.LastWriteTimeUtc.AddSeconds(-2)) {
                $copy = $false
            }
        }
        if ($copy) {
            Copy-Item -LiteralPath $full -Destination $destFile -Force
        }
    }

    foreach ($relativeDir in $jobs) {
        $sourceDir = Join-Path $SourceRoot $relativeDir
        if (-not (Test-Path -LiteralPath $sourceDir)) { continue }
        $names = @()
        if ($excludeNamesByDir.ContainsKey($relativeDir)) { $names = $excludeNamesByDir[$relativeDir] }
        Invoke-RoboCopy $sourceDir (Join-Path $DestRoot $relativeDir) $names | Out-Null
    }

    Remove-BlockedFromDestination
    $extras = @(Get-DestinationExtras $expected)
    $reportPath = Join-Path $DestRoot "_sync_report.txt"
    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add("local_copy_finished " + (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")) | Out-Null
    $lines.Add("cloud_upload_checked false") | Out-Null
    $lines.Add("source " + $SourceRoot) | Out-Null
    $lines.Add("destination " + $DestRoot) | Out-Null
    $lines.Add("copy_failed " + $script:CopyFailed) | Out-Null
    $lines.Add("excluded_dir admin\telegram_admin\subscribers reason=telegram_subscriber_list") | Out-Null
    $lines.Add("blocked " + $script:Blocked.Count) | Out-Null
    foreach ($item in $script:Blocked) {
        $lines.Add("blocked_file " + $item.Path + " reason=" + $item.Reason) | Out-Null
    }
    $lines.Add("destination_extras " + $extras.Count) | Out-Null
    $shown = 0
    foreach ($extra in $extras) {
        if ($shown -ge 30) { break }
        $lines.Add("extra_file " + $extra) | Out-Null
        $shown += 1
    }
    [IO.File]::WriteAllLines($reportPath, $lines, [Text.Encoding]::ASCII)
    Add-Note ("LOCAL_COPY blocked=" + $script:Blocked.Count + " extras=" + $extras.Count + " failed=" + $script:CopyFailed)
    Add-Note "CLOUD_UPLOAD not checked. Confirm in Google Drive on the web."
    if ($script:CopyFailed) { exit 1 }
    exit 0
}
finally {
    if ($script:LockOwned -and (Test-Path -LiteralPath $LockPath)) {
        Remove-Item -LiteralPath $LockPath -Force -ErrorAction SilentlyContinue
    }
}
