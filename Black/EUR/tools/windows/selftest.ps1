# tools/windows/selftest.ps1 - Windows parity + protocol + scenario self-test.
#
# Run from Windows PowerShell 5.1:
#     powershell -NoProfile -ExecutionPolicy Bypass -File tools\windows\selftest.ps1
#
# It proves, without PCSX2 or Python:
#   1. New-BlackPnachText reproduces every contract golden byte-for-byte.
#   2. Update-BlackPnach is idempotent and refuses foreign files.
#   3. PINE TCP framing matches PINE.cpp (lengths, status, fail, non-atomic).
#   4. Detect/apply produce the ARCHITECTURE 9 result codes with a local fake
#      TCP server (live, wrong CRC, PINE off, socket-first, partial, aiming,
#      no player, pnach-write failure, timeout).
#
# The fake server runs in a background runspace in this process (loopback only)
# and shares its RAM/log objects with this script.

$script:Failed = 0
$script:Passed = 0

function Write-Pass {
    param([string]$Label)
    $script:Passed++
    Write-Host ('PASS  ' + $Label)
}

function Write-Fail {
    param([string]$Label, [string]$Detail = '')
    $script:Failed++
    if ([string]::IsNullOrEmpty($Detail)) { Write-Host ('FAIL  ' + $Label) }
    else { Write-Host ('FAIL  ' + $Label + ' :: ' + $Detail) }
}

function Assert-True {
    param([bool]$Condition, [string]$Label, [string]$Detail = '')
    if ($Condition) { Write-Pass $Label }
    else { Write-Fail $Label $Detail }
}

$commonPath = [System.IO.Path]::Combine($PSScriptRoot, 'common.ps1')
. $commonPath

$profile = Get-BlackProfile -Refresh
$Script:TempRoot = [System.IO.Path]::Combine($env:TEMP, ('black-fov-selftest-' + [guid]::NewGuid().ToString('N')))
New-Item -ItemType Directory -Path $Script:TempRoot -Force | Out-Null

function Get-Sha256Hex {
    param([byte[]]$Bytes)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hash = $sha.ComputeHash($Bytes)
        return ([System.BitConverter]::ToString($hash) -replace '-', '').ToLowerInvariant()
    }
    finally {
        $sha.Dispose()
    }
}

function Get-FileBytes {
    param([string]$Path)
    return ,([System.IO.File]::ReadAllBytes($Path))
}

# ===========================================================================
# 1. Golden parity
# ===========================================================================
Write-Host ''
Write-Host '== 1. Golden parity =='
$testData = [System.IO.Path]::Combine($script:BlackToolsDir, 'common', 'tests', 'testdata')

$goldenCases = @(
    @{ File = 'golden_A_3440x1440.pnach';        W = 3440; H = 1440; V = 'A' },
    @{ File = 'golden_B_3440x1440.pnach';        W = 3440; H = 1440; V = 'B' },
    @{ File = 'golden_COMMUNITY_3440x1440.pnach'; W = 3440; H = 1440; V = 'community' },
    @{ File = 'golden_A_2560x1080.pnach';        W = 2560; H = 1080; V = 'A' },
    @{ File = 'golden_A_3840x1600.pnach';        W = 3840; H = 1600; V = 'A' },
    @{ File = 'golden_A_2520x1080.pnach';        W = 2520; H = 1080; V = 'A' }
)

foreach ($case in $goldenCases) {
    $path = [System.IO.Path]::Combine($testData, $case.File)
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Write-Fail ('golden exists: ' + $case.File) $path
        continue
    }
    $expected = Get-FileBytes $path
    $text = New-BlackPnachText -Profile $profile -Width $case.W -Height $case.H -Variant $case.V
    $actual = [System.Text.Encoding]::UTF8.GetBytes($text)
    $same = ((Get-Sha256Hex $expected) -eq (Get-Sha256Hex $actual))
    Assert-True $same ('golden byte-identical: ' + $case.File) ('sha expected ' + (Get-Sha256Hex $expected) + ' got ' + (Get-Sha256Hex $actual))
}

# Also confirm explicit default FOV (55.41) snaps to the same golden.
$textDefault = New-BlackPnachText -Profile $profile -Width 3440 -Height 1440 -Vfov 55.41 -Variant 'A'
$goldA = Get-FileBytes ([System.IO.Path]::Combine($testData, 'golden_A_3440x1440.pnach'))
Assert-True ((Get-Sha256Hex ([System.Text.Encoding]::UTF8.GetBytes($textDefault))) -eq (Get-Sha256Hex $goldA)) 'default V=55.41 snaps to 3C01428C golden'

# ===========================================================================
# 2. Editing, idempotency, foreign-file, spaced path
# ===========================================================================
Write-Host ''
Write-Host '== 2. Editing / idempotency / foreign-file / spaced path =='

$editDir = [System.IO.Path]::Combine($Script:TempRoot, 'edit')
New-Item -ItemType Directory -Path $editDir -Force | Out-Null
$editPath = [System.IO.Path]::Combine($editDir, 'SLES-53886_ADDFF505.pnach')
[System.IO.File]::WriteAllBytes($editPath, $goldA)

# Edit default -> byte-identical, changed=false (in-place path is a no-op).
$r0 = Update-BlackPnach -Profile $profile -Path $editPath -Vfov 0 -Variant 'A' -Width 3440 -Height 1440
Assert-True (($r0.Code -eq 'OK') -and (-not $r0.Changed)) 'default in-place edit is byte-identical (changed=false)'
Assert-True ((Get-Sha256Hex (Get-FileBytes $editPath)) -eq (Get-Sha256Hex $goldA)) 'default in-place edit leaves golden bytes'

# Change to V=60 -> changed, backup, static bridge plus literal 42960000.
$r1 = Update-BlackPnach -Profile $profile -Path $editPath -Vfov 60 -Variant 'A' -Width 3440 -Height 1440
Assert-True (($r1.Code -eq 'OK') -and $r1.Changed) 'V=60 edit reports changed'
Assert-True (Test-Path -LiteralPath ($editPath + '.bak')) 'V=60 edit writes a .bak backup'
$afterFirst = Get-FileBytes $editPath
$content = [System.Text.Encoding]::UTF8.GetString($afterFirst)
Assert-True ($content -match '(?m)^patch=0,EE,0010FDFC,word,3C010039 ') 'V=60 init bridge is 3C010039'
Assert-True ($content -match '(?m)^patch=0,EE,00397008,word,42960000 ') 'V=60 shared FOV literal is 42960000'
Assert-True ($content -match 'Vertical FOV 59\.84 \(base 75\.0\)') 'V=60 vertical comment shows 59.84 / 75.0'

# Second identical edit -> byte-identical, changed=false, no new backup.
$r2 = Update-BlackPnach -Profile $profile -Path $editPath -Vfov 60 -Variant 'A' -Width 3440 -Height 1440
$afterSecond = Get-FileBytes $editPath
Assert-True (($r2.Code -eq 'OK') -and (-not $r2.Changed)) 'second V=60 edit reports changed=false'
Assert-True ((Get-Sha256Hex $afterFirst) -eq (Get-Sha256Hex $afterSecond)) 'second V=60 edit is byte-identical'

# patch=1 FOV line is converted to patch=0 with a warning.
$patch1Path = [System.IO.Path]::Combine($editDir, 'patch1.pnach')
$badText = [System.Text.Encoding]::UTF8.GetString($goldA) -replace '(?m)^patch=0,EE,0010FDFC', 'patch=1,EE,0010FDFC'
[System.IO.File]::WriteAllText($patch1Path, $badText, ([System.Text.UTF8Encoding]::new($false)))
$r3 = Update-BlackPnach -Profile $profile -Path $patch1Path -Vfov 60 -Variant 'A' -Width 3440 -Height 1440
$converted = [System.Text.Encoding]::UTF8.GetString((Get-FileBytes $patch1Path))
Assert-True (($r3.Code -eq 'OK') -and ($converted -notmatch '(?m)^patch=1,EE,0010FDFC')) 'patch=1 FOV line is forced to patch=0'
Assert-True (@($r3.Warnings) -contains 'converted a patch=1/2 FOV line to patch=0 (it must not run every frame)') 'patch=1 conversion warning returned'

# Foreign file refusal: byte-untouched, ERR_FOREIGN_FILE.
$foreignPath = [System.IO.Path]::Combine($editDir, 'foreign.pnach')
$foreignText = "gametitle=Another Game SLES-12345 DEADBEEF`n`n[Ultrawide 21:9 3440x1440]`npatch=0,EE,0010FDFC,word,3C01428C`n"
[System.IO.File]::WriteAllText($foreignPath, $foreignText, ([System.Text.UTF8Encoding]::new($false)))
$foreignBefore = Get-FileBytes $foreignPath
$r4 = Update-BlackPnach -Profile $profile -Path $foreignPath -Vfov 60 -Variant 'A' -Width 3440 -Height 1440
Assert-True ($r4.Code -eq 'ERR_FOREIGN_FILE') 'foreign file refused (ERR_FOREIGN_FILE)'
Assert-True ((Get-Sha256Hex $foreignBefore) -eq (Get-Sha256Hex (Get-FileBytes $foreignPath))) 'foreign file left byte-untouched'

# Project file without a group -> ERR_NO_GROUP.
$noGroupPath = [System.IO.Path]::Combine($editDir, 'nogroup.pnach')
$noGroupText = "gametitle=BLACK (Europe) SLES-53886 ADDFF505 3440x1440`n`n[Something Else]`npatch=1,EE,203BE8BC,word,00000001`n"
[System.IO.File]::WriteAllText($noGroupPath, $noGroupText, ([System.Text.UTF8Encoding]::new($false)))
$r5 = Update-BlackPnach -Profile $profile -Path $noGroupPath -Vfov 60 -Variant 'A' -Width 3440 -Height 1440
Assert-True ($r5.Code -eq 'ERR_NO_GROUP') 'project file without UW group -> ERR_NO_GROUP'

# Spaced path (Windows cannot use ':' in filenames).
$spacedDir = [System.IO.Path]::Combine($Script:TempRoot, '21-9 Ultrawide Patches', 'Black JPN')
New-Item -ItemType Directory -Path $spacedDir -Force | Out-Null
$spacedPath = [System.IO.Path]::Combine($spacedDir, 'SLES-53886_ADDFF505.pnach')
[System.IO.File]::WriteAllBytes($spacedPath, $goldA)
$rSpaced = Update-BlackPnach -Profile $profile -Path $spacedPath -Vfov 60 -Variant 'A' -Width 3440 -Height 1440
Assert-True ($rSpaced.Code -eq 'OK') 'write succeeds on a space-containing path'
Assert-True ((Get-Sha256Hex (Get-FileBytes $spacedPath)) -eq (Get-Sha256Hex $afterFirst)) 'spaced-path output matches the normal V=60 output'

# ===========================================================================
# Fake PINE server (background runspace)
# ===========================================================================
$script:FakeServerScript = @'
param($listener, $state, $uuid, $gameId, $title, $version, $mem, $log, $hang, $holdWrites)

function Fake-Mapped {
    param([uint32]$a)
    $top = [uint32]($a -band [uint32]0xE0000000)
    if ($top -eq [uint32]0 -or $top -eq [uint32]0x80000000 -or $top -eq [uint32]0xA0000000) {
        return (($a -band [uint32]0x1FFFFFFF) -lt [uint32]0x02000000)
    }
    if ($a -ge [uint32]0x70000000 -and $a -lt [uint32]0x70004000) { return $true }
    return $false
}

function Fake-Phys {
    param([uint32]$a)
    if ($a -ge [uint32]0x70000000 -and $a -lt [uint32]0x70004000) {
        return [int](0x70000000 + ($a -band 0x3FFF))
    }
    return [int]($a -band [uint32]0x1FFFFFFF)
}

function Fake-ReadExact {
    param($stream, [int]$n)
    $buf = [byte[]]::new($n)
    $off = 0
    while ($off -lt $n) {
        $r = $stream.Read($buf, $off, $n - $off)
        if ($r -le 0) { return $null }
        $off += $r
    }
    return ,$buf
}

while ($true) {
    try { $client = $listener.AcceptTcpClient() } catch { break }
    try {
        if ($hang) {
            [System.Threading.Thread]::Sleep(2500)
            continue
        }
        $stream = $client.GetStream()
        while ($true) {
            [byte[]]$hdr = Fake-ReadExact $stream 4
            if ($null -eq $hdr) { break }
            [uint32]$len = [System.BitConverter]::ToUInt32($hdr, 0)
            if ($len -lt 4 -or $len -gt 650000) { break }
            [byte[]]$payload = Fake-ReadExact $stream ([int]$len - 4)
            if ($null -eq $payload) { break }

            $out = [System.Collections.Generic.List[byte]]::new()
            $fail = $false
            $i = 0
            while ($i -lt $payload.Length) {
                $op = [int]$payload[$i]
                $i++
                if ($op -ge 0 -and $op -le 3) {
                    $size = @(1, 2, 4, 8)[$op]
                    if (($i + 4) -gt $payload.Length) { $fail = $true; break }
                    [uint32]$addr = [System.BitConverter]::ToUInt32($payload, $i)
                    $i += 4
                    [void]$log.Enqueue(('R {0:X8} {1}' -f $addr, $size))
                    if ($state -eq 2) { $fail = $true; break }
                    if (-not (Fake-Mapped $addr)) { $fail = $true; break }
                    $off = Fake-Phys $addr
                    for ($k = 0; $k -lt $size; $k++) { $out.Add($mem[$off + $k]) }
                }
                elseif ($op -ge 4 -and $op -le 7) {
                    $size = @(1, 2, 4, 8)[$op - 4]
                    if (($i + 4 + $size) -gt $payload.Length) { $fail = $true; break }
                    [uint32]$addr = [System.BitConverter]::ToUInt32($payload, $i)
                    $i += 4
                    $val = [byte[]]::new($size)
                    [System.Array]::Copy($payload, $i, $val, 0, $size)
                    $i += $size
                    [void]$log.Enqueue(('W {0:X8} {1}' -f $addr, [System.BitConverter]::ToString($val)))
                    if ($state -eq 2) { $fail = $true; break }
                    if (Fake-Mapped $addr) {
                        $off = Fake-Phys $addr
                        if (-not $holdWrites) {
                            for ($k = 0; $k -lt $size; $k++) { $mem[$off + $k] = $val[$k] }
                        }
                    }
                }
                elseif ($op -eq 8) {
                    $raw = [System.Text.Encoding]::UTF8.GetBytes($version + [char]0)
                    $out.AddRange([System.BitConverter]::GetBytes([uint32]$raw.Length))
                    $out.AddRange($raw)
                }
                elseif ($op -eq 11 -or $op -eq 12 -or $op -eq 13 -or $op -eq 14) {
                    if ($state -eq 2) { $fail = $true; break }
                    $s = $title
                    if ($op -eq 12) { $s = $gameId }
                    elseif ($op -eq 13) { $s = $uuid }
                    elseif ($op -eq 14) { $s = $version }
                    $raw = [System.Text.Encoding]::UTF8.GetBytes($s + [char]0)
                    $out.AddRange([System.BitConverter]::GetBytes([uint32]$raw.Length))
                    $out.AddRange($raw)
                }
                elseif ($op -eq 15) {
                    $out.AddRange([System.BitConverter]::GetBytes([uint32]$state))
                }
                else { $fail = $true; break }
            }

            if ($fail) {
                [byte[]]$reply = @(5, 0, 0, 0, 0xFF)
            }
            else {
                [int]$replyLen = 5 + $out.Count
                $reply = [byte[]]::new($replyLen)
                [System.Array]::Copy([System.BitConverter]::GetBytes([uint32]$replyLen), 0, $reply, 0, 4)
                $reply[4] = 0
                if ($out.Count -gt 0) { [System.Array]::Copy($out.ToArray(), 0, $reply, 5, $out.Count) }
            }
            $stream.Write($reply, 0, $reply.Length)
            $stream.Flush()
        }
    }
    catch { [void]$log.Enqueue(('ERR ' + $_.Exception.Message)) }
    finally { try { $client.Close() } catch { } }
}
'@

function Start-FakePine {
    param(
        [int]$State = 0,
        [string]$Uuid = '5c891ff1',
        [string]$GameId = 'SLES-53886',
        [string]$Title = 'BLACK (Europe)',
        [bool]$Hang = $false,
        [bool]$HoldWrites = $false
    )
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = ([System.Net.IPEndPoint]$listener.LocalEndpoint).Port
    $mem = New-Object byte[] 0x00800000
    $log = New-Object 'System.Collections.Concurrent.ConcurrentQueue[string]'

    $runspace = [runspacefactory]::CreateRunspace()
    $runspace.Open()
    $ps = [powershell]::Create()
    $ps.Runspace = $runspace
    [void]$ps.AddScript($script:FakeServerScript)
    [void]$ps.AddArgument($listener)
    [void]$ps.AddArgument($State)
    [void]$ps.AddArgument($Uuid)
    [void]$ps.AddArgument($GameId)
    [void]$ps.AddArgument($Title)
    [void]$ps.AddArgument('PCSX2 v2.8.2-fake')
    [void]$ps.AddArgument($mem)
    [void]$ps.AddArgument($log)
    [void]$ps.AddArgument($Hang)
    [void]$ps.AddArgument($HoldWrites)
    $async = $ps.BeginInvoke()
    Start-Sleep -Milliseconds 150

    return [pscustomobject]@{
        Listener = $listener
        Port = $port
        Mem = $mem
        Log = $log
        PowerShell = $ps
        Runspace = $runspace
        Async = $async
    }
}

function Stop-FakePine {
    param($Fake)
    try { $Fake.Listener.Stop() } catch { }
    try { [void]$Fake.PowerShell.Stop() } catch { }
    try { $Fake.PowerShell.Dispose() } catch { }
    try { $Fake.Runspace.Close(); $Fake.Runspace.Dispose() } catch { }
}

function Find-FreePort {
    $l = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $l.Start()
    $p = ([System.Net.IPEndPoint]$l.LocalEndpoint).Port
    $l.Stop()
    return $p
}

function Set-MemU8 {
    param([byte[]]$Mem, [uint32]$Address, [byte]$Value)
    $off = [int]($Address -band [uint32]0x0FFFFFFF)
    $Mem[$off] = $Value
}
function Set-MemU32 {
    param([byte[]]$Mem, [uint32]$Address, [uint32]$Value)
    $off = [int]($Address -band [uint32]0x0FFFFFFF)
    [byte[]]$b = [System.BitConverter]::GetBytes($Value)
    [System.Array]::Copy($b, 0, $Mem, $off, 4)
}
function Set-MemF32 {
    param([byte[]]$Mem, [uint32]$Address, [double]$Value)
    Set-MemU32 -Mem $Mem -Address $Address -Value (ConvertTo-BlackF32Bits $Value)
}
function Get-MemU32 {
    param([byte[]]$Mem, [uint32]$Address)
    $off = [int]($Address -band [uint32]0x0FFFFFFF)
    return [uint32][System.BitConverter]::ToUInt32($Mem, $off)
}

function Read-FakeLog {
    param($Fake)
    return @($Fake.Log.ToArray())
}

# ===========================================================================
# 3. PINE framing
# ===========================================================================
Write-Host ''
Write-Host '== 3. PINE framing =='

$fake = Start-FakePine -State 0 -Uuid '5c891ff1' -GameId 'SLES-53886'
try {
    $tcp = ConvertTo-PineTcpClient -HostName '127.0.0.1' -Port $fake.Port -TimeoutMs 1500
    $stream = $tcp.GetStream()
    try {
        # Read32 reply: 4 header + 1 status + 4 data = 9.
        [byte[]]$payload = @(0x02, 0x2C, 0xFE, 0x10, 0x00)
        Send-PinePacket -Stream $stream -Payload $payload -TimeoutMs 1500
        $reply = Receive-PineReply -Stream $stream
        Assert-True (($reply.Length -eq 9) -and ($reply.Status -eq 0) -and ($reply.Data.Length -eq 4)) 'Read32 reply length 9 / status 0 / 4 bytes'

        # Write32 reply: 4 + 1 = 5.
        [byte[]]$payload = @(0x06, 0x2C, 0xFE, 0x10, 0x00, 0x34, 0x12, 0x78, 0x56)
        Send-PinePacket -Stream $stream -Payload $payload -TimeoutMs 1500
        $reply = Receive-PineReply -Stream $stream
        Assert-True (($reply.Length -eq 5) -and ($reply.Status -eq 0) -and ($reply.Data.Length -eq 0)) 'Write32 reply length 5 / status 0 / no data'

        # Status reply: 9.
        [byte[]]$payload = @(0x0F)
        Send-PinePacket -Stream $stream -Payload $payload -TimeoutMs 1500
        $reply = Receive-PineReply -Stream $stream
        Assert-True (($reply.Length -eq 9) -and ($reply.Status -eq 0) -and ([System.BitConverter]::ToUInt32($reply.Data, 0) -eq 0)) 'Status reply length 9 / status running'

        # Read32 + Status in one packet: 4 + 1 + 4 + 4 = 13.
        [byte[]]$payload = @(0x02, 0x2C, 0xFE, 0x10, 0x00, 0x0F)
        Send-PinePacket -Stream $stream -Payload $payload -TimeoutMs 1500
        $reply = Receive-PineReply -Stream $stream
        Assert-True (($reply.Length -eq 13) -and ($reply.Status -eq 0) -and ($reply.Data.Length -eq 8)) 'Read32+Status reply length 13'

        # Fail reply: 5 / status 0xFF (raw 0x2xxxxxxx is unmapped).
        [byte[]]$payload = @(0x02, 0x00, 0x00, 0x00, 0x20)
        Send-PinePacket -Stream $stream -Payload $payload -TimeoutMs 1500
        $reply = Receive-PineReply -Stream $stream
        Assert-True (($reply.Length -eq 5) -and ($reply.Status -eq 0xFF) -and ($reply.Data.Length -eq 0)) 'unmapped read -> 5-byte fail reply (status 0xFF)'

        # A write followed by a failing read: write still lands (not atomic).
        [byte[]]$payload = @(0x06, 0x2C, 0xFE, 0x10, 0x00, 0xDD, 0xCC, 0xBB, 0xAA, 0x02, 0x00, 0x00, 0x00, 0x20)
        Send-PinePacket -Stream $stream -Payload $payload -TimeoutMs 1500
        $reply = Receive-PineReply -Stream $stream
        $wrote = Get-MemU32 -Mem $fake.Mem -Address ([uint32]0x0010FDFC)
        Assert-True (($reply.Length -eq 5) -and ($reply.Status -eq 0xFF) -and ($wrote -eq [uint32]0xAABBCCDD)) 'failed packet is not atomic (earlier write lands)'

        # Status / ID / UUID strings.
        $st = Get-PineStatus -Stream $stream -TimeoutMs 1500
        $uuid = Get-PineString -Stream $stream -Op ([byte]0x0D) -TimeoutMs 1500
        $gid = Get-PineString -Stream $stream -Op ([byte]0x0C) -TimeoutMs 1500
        Assert-True (($st -eq 0) -and ($uuid -eq '5c891ff1') -and ($gid -eq 'SLES-53886')) 'Status/ID/UUID read'

        # Normalization: write 0x2xxxxxxx lands at 0x0xxxxxxx and reads back.
        Write-PineU32 -Stream $stream -Address ([uint32]0x203BE8BC) -Value ([uint32]0x11223344) -TimeoutMs 1500
        $back = Read-PineU32 -Stream $stream -Address ([uint32]0x203BE8BC) -TimeoutMs 1500
        $phys = Get-MemU32 -Mem $fake.Mem -Address ([uint32]0x003BF03C)
        Assert-True (($back -eq [uint32]0x11223344) -and ($phys -eq [uint32]0x11223344)) '0x2xxxxxxx normalized to 0x0xxxxxxx (read-back)'
    }
    finally {
        try { $stream.Dispose() } catch { }
        try { $tcp.Close() } catch { }
    }
}
finally {
    Stop-FakePine $fake
}

# Connect timeout / read timeout against a listener that accepts but never replies.
$hangFake = Start-FakePine -State 0 -Hang $true
try {
    $tcp = ConvertTo-PineTcpClient -HostName '127.0.0.1' -Port $hangFake.Port -TimeoutMs 1500
    $stream = $tcp.GetStream()
    $timedOut = $false
    try { $null = Get-PineStatus -Stream $stream -TimeoutMs 400 }
    catch { $timedOut = $true }
    finally { try { $stream.Dispose() } catch { }; try { $tcp.Close() } catch { } }
    Assert-True $timedOut 'read timeout raises a typed error (hang server)'
}
finally {
    Stop-FakePine $hangFake
}

# Refused connection raises promptly.
$closedPort = Find-FreePort
$refused = $false
try { $null = ConvertTo-PineTcpClient -HostName '127.0.0.1' -Port $closedPort -TimeoutMs 500 }
catch { $refused = $true }
Assert-True $refused 'refused connection raises'

# ===========================================================================
# 4. Detect / apply scenarios
# ===========================================================================
Write-Host ''
Write-Host '== 4. Apply scenarios =='

function New-TestContext {
    param(
        [string]$PatchesDir,
        [string]$Deployed,
        [int]$Port,
        [object]$PineEnabled,
        [string]$PineSource = 'ini'
    )
    $cfg = [pscustomobject]@{
        Path = ''
        Width = 3440
        Height = 1440
        Fov = 55.41
        Variant = 'A'
        PatchesDir = $PatchesDir
        LiveEnabled = $true
        WriteAlt = $true
        SocketOverride = ''
        TimeoutMs = 1200
    }
    $pine = [pscustomobject]@{
        Enabled = $PineEnabled
        Slot = $Port
        IniPath = $null
        Source = $PineSource
    }
    return [pscustomobject]@{
        Profile = $profile
        Config = $cfg
        ConfigPath = ''
        Paths = $null
        PatchesDir = $PatchesDir
        Deployed = $Deployed
        Pine = $pine
        PineHost = '127.0.0.1'
        TimeoutMs = 1200
    }
}

function New-ScenarioDir {
    param([string]$Name)
    $d = [System.IO.Path]::Combine($Script:TempRoot, $Name)
    New-Item -ItemType Directory -Path $d -Force | Out-Null
    return $d
}

function Setup-LiveMemory {
    param([byte[]]$Mem)
    $player = [uint32]0x00123400
    Set-MemU32 -Mem $Mem -Address ([uint32]0x0040F53C) -Value $player
    Set-MemU8 -Mem $Mem -Address ([uint32]($player + 0x7E1)) -Value ([byte]0)
    Set-MemF32 -Mem $Mem -Address ([uint32]($player + 0x700)) -Value 70.0
    Set-MemF32 -Mem $Mem -Address ([uint32]($player + 0x750)) -Value 70.0
    Set-MemU32 -Mem $Mem -Address ([uint32](0x004CACE0 + 0x68)) -Value ([uint32]($player + 0x700))
    Set-MemU32 -Mem $Mem -Address ([uint32]($player + 0x700 + 0x30)) -Value ([uint32]0x004CACE0)
    Set-MemU32 -Mem $Mem -Address ([uint32]0x0010FDFC) -Value ([uint32]0x3C010039)
    Set-MemU32 -Mem $Mem -Address ([uint32]0x0010FE00) -Value ([uint32]0xC4207008)
    Set-MemU32 -Mem $Mem -Address ([uint32]0x001580F0) -Value ([uint32]0x3C010039)
    Set-MemU32 -Mem $Mem -Address ([uint32]0x001580F4) -Value ([uint32]0xC42C7008)
    return $player
}

# --- OK_LIVE ---------------------------------------------------------------
$dir = New-ScenarioDir 'live'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$fake = Start-FakePine -State 0
try {
    $player = Setup-LiveMemory -Mem $fake.Mem
    $ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port $fake.Port -PineEnabled $true
    $res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 5
    Assert-True ($res.Code -eq 'OK_LIVE') ('OK_LIVE returned') $res.Code
    Assert-True ((Get-MemU32 -Mem $fake.Mem -Address ([uint32]($player + 0x700))) -eq [uint32]0x42960000) 'live write player+0x700 = 0x42960000'
    Assert-True ((Get-MemU32 -Mem $fake.Mem -Address ([uint32]($player + 0x750))) -eq [uint32]0x42960000) 'live write player+0x750 = 0x42960000'
    $pn = [System.Text.Encoding]::UTF8.GetString((Get-FileBytes $deployed))
    Assert-True ($pn -match '(?m)^patch=0,EE,00397008,word,42960000 ') 'OK_LIVE also wrote pnach literal 42960000'
    Assert-True ((Get-MemU32 -Mem $fake.Mem -Address ([uint32]0x00397008)) -eq [uint32]0x42960000) 'live write FOV literal = 0x42960000'
    $writes = @(Read-FakeLog $fake | Where-Object { $_ -match '^W ' })
    Assert-True ($writes.Count -ge 3) 'fake server recorded live writes'
}
finally { Stop-FakePine $fake }

# --- mirror normalization: 0x0 / 0x2 / 0x8 / 0xA ---------------------------
foreach ($mir in @([uint32]0x00000000, [uint32]0x20000000, [uint32]0x80000000, [uint32]0xA0000000)) {
    $fake = Start-FakePine -State 0
    try {
        $norm = [uint32]0x00123400
        $p700 = [uint32]($norm + 0x700)
        $p750 = [uint32]($norm + 0x750)
        $cam = [uint32]0x004CACE0
        Set-MemU32 -Mem $fake.Mem -Address ([uint32]0x0040F53C) -Value ([uint32]($mir -bor $norm))
        Set-MemU8 -Mem $fake.Mem -Address ([uint32]($norm + 0x7E1)) -Value ([byte]0)
        Set-MemF32 -Mem $fake.Mem -Address $p700 -Value 70.0
        Set-MemF32 -Mem $fake.Mem -Address $p750 -Value 70.0
        Set-MemU32 -Mem $fake.Mem -Address ([uint32]($cam + 0x68)) -Value ([uint32]($mir -bor $p700))
        Set-MemU32 -Mem $fake.Mem -Address ([uint32]($p700 + 0x30)) -Value ([uint32]($mir -bor $cam))

        $tcp = ConvertTo-PineTcpClient -HostName '127.0.0.1' -Port $fake.Port -TimeoutMs 1500
        $stream = $tcp.GetStream()
        try {
            $plan = Get-BlackLivePlan -Stream $stream -Profile $profile -Vfov 60 -Variant 'A' -WriteAlt $true
        }
        finally {
            try { $stream.Dispose() } catch { }
            try { $tcp.Close() } catch { }
        }
        $label = ('mirror 0x{0:X8}' -f $mir)
        $addrs = @($plan.Writes | ForEach-Object { [uint32]$_.Address })
        Assert-True (($plan.Mode -eq 'camera') -and ($plan.Bits -eq [uint32]0x42960000)) ($label + ': camera mode + snapped bits')
        Assert-True (($addrs -contains $p700) -and ($addrs -contains $p750)) ($label + ': normalized player+0x700/+0x750 targets')
    }
    finally { Stop-FakePine $fake }
}

# --- OK_LIVE_PAUSED --------------------------------------------------------
$dir = New-ScenarioDir 'paused'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$fake = Start-FakePine -State 1
try {
    $null = Setup-LiveMemory -Mem $fake.Mem
    $ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port $fake.Port -PineEnabled $true
    $res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 5
    Assert-True ($res.Code -eq 'OK_LIVE_PAUSED') 'paused status -> OK_LIVE_PAUSED'
}
finally { Stop-FakePine $fake }

# --- ERR_BAD_FOV / ERR_NO_PATCHES_DIR --------------------------------------
$dir = New-ScenarioDir 'badfov'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port (Find-FreePort) -PineEnabled $false
$res = Invoke-BlackApply -Context $ctx -Vfov 5 -Variant 'A'
Assert-True ($res.Code -eq 'ERR_BAD_FOV') 'V below UI range -> ERR_BAD_FOV'
Assert-True (-not (Test-Path -LiteralPath $deployed)) 'ERR_BAD_FOV writes nothing'

$ctxNo = New-TestContext -PatchesDir '' -Deployed '' -Port (Find-FreePort) -PineEnabled $null -PineSource 'none'
$res = Invoke-BlackApply -Context $ctxNo -Vfov 60 -Variant 'A'
Assert-True ($res.Code -eq 'ERR_NO_PATCHES_DIR') 'missing patches dir -> ERR_NO_PATCHES_DIR'

# --- wrong CRC: pnach written, zero memory writes --------------------------
$dir = New-ScenarioDir 'wrongcrc'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$fake = Start-FakePine -State 0 -Uuid 'deadbeef' -GameId 'SLES-20999'
try {
    $null = Setup-LiveMemory -Mem $fake.Mem
    $ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port $fake.Port -PineEnabled $true
    $res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 5
    $writes = @(Read-FakeLog $fake | Where-Object { $_ -match '^W ' })
    Assert-True ($res.Code -eq 'OK_PNACH_WRONG_GAME') 'wrong CRC -> OK_PNACH_WRONG_GAME'
    Assert-True ($writes.Count -eq 0) 'wrong CRC performs zero memory writes'
    Assert-True (Test-Path -LiteralPath $deployed) 'wrong CRC still writes the pnach'
}
finally { Stop-FakePine $fake }

# --- PINE off --------------------------------------------------------------
$dir = New-ScenarioDir 'pineoff'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port (Find-FreePort) -PineEnabled $false -PineSource 'ini'
$res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 3
Assert-True ($res.Code -eq 'OK_PNACH_PINE_OFF') 'PINE off -> OK_PNACH_PINE_OFF'
Assert-True (Test-Path -LiteralPath $deployed) 'PINE off still writes the pnach'

# --- INI says on, but nothing is listening ---------------------------------
$dir = New-ScenarioDir 'notlistening'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port (Find-FreePort) -PineEnabled $true -PineSource 'ini'
$res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 3
Assert-True ($res.Code -eq 'OK_PNACH_NOT_LISTENING') 'INI on + no listener -> OK_PNACH_NOT_LISTENING'

# --- no INI / not running --------------------------------------------------
$dir = New-ScenarioDir 'nopcsx2'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port (Find-FreePort) -PineEnabled $null -PineSource 'none'
$res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 3
Assert-True ($res.Code -eq 'OK_PNACH_NO_PCSX2') 'no INI + refused -> OK_PNACH_NO_PCSX2'

# --- socket-first (listener answers while INI says off) ---------------------
$dir = New-ScenarioDir 'socketfirst'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$fake = Start-FakePine -State 0
try {
    $player = Setup-LiveMemory -Mem $fake.Mem
    $ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port $fake.Port -PineEnabled $false -PineSource 'ini'
    $res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 5
    Assert-True ($res.Code -eq 'OK_LIVE') 'socket-first: listening server beats INI EnablePINE=false'
}
finally { Stop-FakePine $fake }

# --- no-live (apply.bat path) ---------------------------------------------
$dir = New-ScenarioDir 'nolive'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$fake = Start-FakePine -State 0
try {
    $null = Setup-LiveMemory -Mem $fake.Mem
    $ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port $fake.Port -PineEnabled $true
    $res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -NoLive -DeadlineSeconds 5
    $writes = @(Read-FakeLog $fake | Where-Object { $_ -match '^W ' })
    $fmt = Format-BlackResult $res
    Assert-True ($res.Code -eq 'OK_PNACH_UNKNOWN') 'no-live -> OK_PNACH_UNKNOWN'
    Assert-True ($fmt.Detail -eq 'Live FOV is disabled.') 'no-live detail is "Live FOV is disabled."'
    Assert-True ($writes.Count -eq 0) 'no-live performs zero writes'
}
finally { Stop-FakePine $fake }

# --- partial live verification --------------------------------------------
$dir = New-ScenarioDir 'partial'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$fake = Start-FakePine -State 0 -HoldWrites $true
try {
    $null = Setup-LiveMemory -Mem $fake.Mem
    $ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port $fake.Port -PineEnabled $true
    $res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 5
    Assert-True ($res.Code -eq 'PARTIAL_LIVE_FAILED') 'held writes -> PARTIAL_LIVE_FAILED'
    Assert-True (Test-Path -LiteralPath $deployed) 'partial result still wrote the pnach'
}
finally { Stop-FakePine $fake }

# --- aiming ----------------------------------------------------------------
$dir = New-ScenarioDir 'aiming'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$fake = Start-FakePine -State 0
try {
    $player = Setup-LiveMemory -Mem $fake.Mem
    Set-MemU8 -Mem $fake.Mem -Address ([uint32]($player + 0x7E1)) -Value ([byte]1)
    $ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port $fake.Port -PineEnabled $true
    $res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 5
    $writes = @(Read-FakeLog $fake | Where-Object { $_ -match '^W ' })
    Assert-True ($res.Code -eq 'OK_PNACH_AIMING') 'aiming -> OK_PNACH_AIMING'
    Assert-True ($writes.Count -eq 0) 'aiming performs zero writes'
}
finally { Stop-FakePine $fake }

# --- no player -------------------------------------------------------------
$dir = New-ScenarioDir 'noplayer'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$fake = Start-FakePine -State 0
try {
    $ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port $fake.Port -PineEnabled $true
    $res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 5
    $writes = @(Read-FakeLog $fake | Where-Object { $_ -match '^W ' })
    Assert-True ($res.Code -eq 'OK_PNACH_BAD_POINTER') 'no player -> OK_PNACH_BAD_POINTER'
    Assert-True ($writes.Count -eq 0) 'no player performs zero writes'
}
finally { Stop-FakePine $fake }

# --- pnach-write failure: no memory writes --------------------------------
$dir = New-ScenarioDir 'readonly'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
[System.IO.File]::WriteAllBytes($deployed, $goldA)
$readonlyItem = Get-Item -LiteralPath $deployed -Force
$readonlyItem.IsReadOnly = $true
$fake = Start-FakePine -State 0
try {
    $null = Setup-LiveMemory -Mem $fake.Mem
    $ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port $fake.Port -PineEnabled $true
    $res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 5
    $writes = @(Read-FakeLog $fake | Where-Object { $_ -match '^W ' })
    Assert-True ($res.Code -eq 'ERR_PNACH_WRITE') 'read-only pnach -> ERR_PNACH_WRITE'
    Assert-True ($writes.Count -eq 0) 'pnach-write failure performs zero memory writes'
}
finally {
    Stop-FakePine $fake
    try { $readonlyItem.IsReadOnly = $false } catch { }
}

# --- timeout ---------------------------------------------------------------
$dir = New-ScenarioDir 'timeout'
$deployed = [System.IO.Path]::Combine($dir, 'SLES-53886_ADDFF505.pnach')
$hang = Start-FakePine -State 0 -Hang $true
try {
    $ctx = New-TestContext -PatchesDir $dir -Deployed $deployed -Port $hang.Port -PineEnabled $true
    $res = Invoke-BlackApply -Context $ctx -Vfov 60 -Variant 'A' -DeadlineSeconds 2
    Assert-True ($res.Code -eq 'ERR_TIMEOUT') 'hung server -> ERR_TIMEOUT'
    Assert-True (Test-Path -LiteralPath $deployed) 'timeout result still wrote the pnach first'
}
finally { Stop-FakePine $hang }

# ===========================================================================
# Result-string spot checks (exact catalog wording)
# ===========================================================================
Write-Host ''
Write-Host '== 5. Result strings =='
$fmt = Format-BlackResult (New-BlackApplyResult -Code 'OK_PNACH_NO_PCSX2' -Mode 'pnach-only')
Assert-True ($fmt.Title -eq 'Updated the patch file only.') 'OK_PNACH_NO_PCSX2 title'
$fmt = Format-BlackResult (New-BlackApplyResult -Code 'OK_PNACH_WRONG_GAME' -Mode 'pnach-only' -Id 'SLES-20999' -Crc 'DEADBEEF')
Assert-True ($fmt.Title -eq 'Updated the patch file. No game memory was touched.') 'OK_PNACH_WRONG_GAME title'
$fmt = Format-BlackResult (New-BlackApplyResult -Code 'ERR_BAD_FOV' -Mode 'error' -Min 30 -Max 100)
Assert-True ($fmt.Detail -eq 'Enter a vertical FOV between 30 and 100 degrees.') 'ERR_BAD_FOV detail'
$fmt = Format-BlackResult (New-BlackApplyResult -Code 'OK_LIVE' -Mode 'live+pnach' -UsedV 59.8404 -UsedBase 75.0 -Horizontal 107.94 -PnachPath 'C:\p\SLES-53886_ADDFF505.pnach')
Assert-True (($fmt.Detail -like 'FOV 59.84*') -and ($fmt.Detail -like '*pnach: C:\p\SLES-53886_ADDFF505.pnach*') -and ($fmt.Detail -like '*saved for the next boot*')) 'OK_LIVE detail shape'

# ===========================================================================
# Summary
# ===========================================================================
Write-Host ''
Write-Host ('Passed: ' + $script:Passed + '  Failed: ' + $script:Failed)

# Cleanup the temp tree (clear read-only attributes first).
try {
    Get-ChildItem -LiteralPath $Script:TempRoot -Recurse -Force -ErrorAction SilentlyContinue | ForEach-Object {
        try { $_.IsReadOnly = $false } catch { }
    }
    Remove-Item -LiteralPath $Script:TempRoot -Recurse -Force -ErrorAction SilentlyContinue
}
catch { }

if ($script:Failed -eq 0) {
    Write-Host 'SELFTEST PASS'
    exit 0
}
Write-Host 'SELFTEST FAIL'
exit 1
