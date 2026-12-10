# tools/windows/common.ps1 - shared logic for the BLACK (Japan) 21:9 + live FOV tool.
#
# Windows PowerShell 5.1 + .NET Framework 4.x only. Zero install: no Python, no
# third-party modules. Addresses/constants come from tools/common/black_profile.json
# (the single source of truth); the golden pnach files are the byte contract.
#
# This file is dot-sourced by fov-win.ps1 and selftest.ps1:
#     . "$PSScriptRoot\common.ps1"
#
# Source is ASCII only (special UI glyphs are built with [char] below) so that
# Windows PowerShell 5.1 decodes this file correctly regardless of the BOM.

# ---------------------------------------------------------------------------
# Localisation / glyphs
# ---------------------------------------------------------------------------
$script:BlackInv = [System.Globalization.CultureInfo]::InvariantCulture
$script:BlackDeg = [string][char]0x00B0       # degree sign
$script:BlackApprox = [string][char]0x2248    # almost-equal sign
$script:BlackArrow = [string][char]0x2192     # right arrow
$script:BlackDot = [string][char]0x00B7       # middle dot
$script:BlackEmDash = [string][char]0x2014    # em dash
$script:BlackEllipsis = [string][char]0x2026  # ellipsis

# ---------------------------------------------------------------------------
# Paths / locations
# ---------------------------------------------------------------------------
$script:BlackWindowsDir = $PSScriptRoot
if ([string]::IsNullOrEmpty($script:BlackWindowsDir)) {
    $script:BlackWindowsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
}
$script:BlackToolsDir = Split-Path -Parent $script:BlackWindowsDir
$script:BlackProjectDir = Split-Path -Parent $script:BlackToolsDir
$script:BlackProfilePath = [System.IO.Path]::Combine($script:BlackToolsDir, 'common', 'black_profile.json')
$script:BlackConfigPath = [System.IO.Path]::Combine($script:BlackToolsDir, 'config.ini')

# A soft overall PINE deadline (UTC). When set, PINE helpers cap their own
# timeouts to the remaining budget and throw when it is exhausted.
$script:BlackDeadlineUtc = $null

# Lazy-loaded profile cache.
$script:BlackProfileCache = $null

# ---------------------------------------------------------------------------
# Basic helpers
# ---------------------------------------------------------------------------
function Get-BlackProfile {
    param([switch]$Refresh)
    if ($null -ne $script:BlackProfileCache -and -not $Refresh) {
        return $script:BlackProfileCache
    }
    if (-not (Test-Path -LiteralPath $script:BlackProfilePath -PathType Leaf)) {
        throw ("Profile not found: {0}" -f $script:BlackProfilePath)
    }
    $text = [System.IO.File]::ReadAllText($script:BlackProfilePath, [System.Text.Encoding]::UTF8)
    $profile = $text | ConvertFrom-Json
    $script:BlackProfileCache = $profile
    return $profile
}

function ConvertTo-BlackUInt32 {
    param([string]$Hex)
    if ([string]::IsNullOrEmpty($Hex)) { throw 'Empty hex value.' }
    $s = $Hex.Trim()
    if ($s.StartsWith('0x') -or $s.StartsWith('0X')) { $s = $s.Substring(2) }
    return [uint32][Convert]::ToUInt32($s, 16)
}

function ConvertTo-PineAddress {
    # Normalise an EE address to the mapped 0x0xxxxxxx RAM mirror for PINE I/O.
    param([uint32]$Address)
    return [uint32]($Address -band [uint32]0x0FFFFFFF)
}

function Get-BlackPnachAddr {
    # Profile address ("0x204CAD54") -> bare uppercase 8-digit pnach address.
    param([string]$Hex)
    if ([string]::IsNullOrEmpty($Hex)) { throw 'Empty pnach address.' }
    $s = $Hex.Trim()
    if ($s.StartsWith('0x') -or $s.StartsWith('0X')) { $s = $s.Substring(2) }
    return $s.ToUpperInvariant().PadLeft(8, '0')
}

function Get-BlackFovBridge {
    param($Profile)
    if ($null -eq $Profile) { $Profile = Get-BlackProfile }
    [uint32]$literal = ConvertTo-BlackUInt32 ([string]$Profile.fov.literal_addr)
    [uint32]$hi = [uint32](($literal -shr 16) -band 0xFFFF)
    [uint32]$lo = [uint32]($literal -band 0xFFFF)
    [uint32]$lui = [uint32](0x3C010000L -bor [long]$hi)
    [uint32]$loadF0 = [uint32](0xC4200000L -bor [long]$lo)
    [uint32]$loadF12 = [uint32](0xC42C0000L -bor [long]$lo)
    return [pscustomobject]@{
        Literal = [uint32]$literal
        LiteralAddr = ('{0:X8}' -f $literal)
        Lui = [uint32]$lui
        LoadF0 = [uint32]$loadF0
        LoadF12 = [uint32]$loadF12
    }
}

function Test-BlackFovBridgeActive {
    param([System.IO.Stream]$Stream, $Profile)
    $bridge = Get-BlackFovBridge $Profile
    $initAddr = ConvertTo-BlackUInt32 ([string]$Profile.fov.init_addr)
    $adsAddr = ConvertTo-BlackUInt32 ([string]$Profile.fov.ads_addr)
    $addresses = [uint32[]]@($initAddr, [uint32]($initAddr + 4), $adsAddr, [uint32]($adsAddr + 4))
    $expected = [uint32[]]@($bridge.Lui, $bridge.LoadF0, $bridge.Lui, $bridge.LoadF12)
    $got = Read-PineU32Batch -Stream $Stream -Addresses $addresses
    for ($i = 0; $i -lt $expected.Count; $i++) {
        if ($got[$i] -ne $expected[$i]) { return $false }
    }
    return $true
}

function Update-BlackFovBridgeText {
    param([string]$Text, $Profile, [string]$Word)
    $bridge = Get-BlackFovBridge $Profile
    $initAddr = Get-BlackPnachAddr $Profile.fov.init_addr
    $adsAddr = Get-BlackPnachAddr $Profile.fov.ads_addr
    $initLoad = ('{0:X8}' -f [uint32]([Convert]::ToUInt32($initAddr, 16) + 4))
    $adsLoad = ('{0:X8}' -f [uint32]([Convert]::ToUInt32($adsAddr, 16) + 4))
    [uint32]$raw = [Convert]::ToUInt32($Word, 16)
    [uint32]$literalBits = [uint32](([long]$raw -band 0xFFFFL) -shl 16)
    [double]$usedBase = ConvertFrom-BlackF32Bits $literalBits

    $lines = $Text -split "`n"
    $start = -1
    $end = $lines.Length
    for ($i = 0; $i -lt $lines.Length; $i++) {
        if ($lines[$i] -match '^\[(Ultrawide 21:9|21:9 community-style)') {
            $start = $i
            for ($j = $i + 1; $j -lt $lines.Length; $j++) {
                if ($lines[$j] -match '^\[') { $end = $j; break }
            }
            break
        }
    }
    if ($start -lt 0) { return $Text }

    $fovPattern = '^patch=([0-2]),EE,(' + $initAddr + '|' + $initLoad + '|' + $adsAddr + '|' + $adsLoad + '|' + $bridge.LiteralAddr + '),word,([0-9A-Fa-f]{8})(.*)$'
    $commentPattern = '^// (--- vertical FOV:|The original lui/mtc1 pairs now load|patch=0 installs the bridge once|re-applied every vsync and would overwrite|--- vertical FOV base \(code immediates|lui at,0x428C)'
    $out = New-Object System.Collections.Generic.List[string]
    $insertAt = -1
    for ($i = 0; $i -lt $lines.Length; $i++) {
        $line = $lines[$i]
        $managed = ($line -match $fovPattern) -or ($i -gt $start -and $i -lt $end -and $line -match $commentPattern)
        if ($managed) {
            if ($insertAt -lt 0) { $insertAt = $out.Count }
            continue
        }
        $out.Add($line)
    }
    if ($insertAt -lt 0) {
        $insertAt = $out.Count
        for ($i = 0; $i -lt $out.Count; $i++) {
            if ($out[$i] -match '^patch=' -and $i -gt 0) { $insertAt = $i + 1 }
        }
    }
    $ubText = $usedBase.ToString('0.0', $script:BlackInv)
    $block = @(
        '// --- vertical FOV: static bridge + one live-loaded float ---',
        ('// The original lui/mtc1 pairs now load a writable float from 0x{0}.' -f $bridge.LiteralAddr),
        '// patch=0 installs the bridge once; the tool updates only the literal slot at runtime.',
        ('patch=0,EE,{0},word,{1:X8} // spawn/level init: lui at,literal-high' -f $initAddr, $bridge.Lui),
        ('patch=0,EE,{0},word,{1:X8} // spawn/level init: lwc1 f0,literal-low(at)' -f $initLoad, $bridge.LoadF0),
        ('patch=0,EE,{0},word,{1:X8} // ADS/zoom setter: lui at,literal-high' -f $adsAddr, $bridge.Lui),
        ('patch=0,EE,{0},word,{1:X8} // ADS/zoom setter: lwc1 f12,literal-low(at)' -f $adsLoad, $bridge.LoadF12),
        ('patch=0,EE,{0},word,{1:X8} // shared live FOV base {2}  (tool edits only this)' -f $bridge.LiteralAddr, $literalBits, $ubText)
    )
    $out.InsertRange($insertAt, [string[]]$block)
    return ($out -join "`n")
}

function Get-BlackNormCrc {
    param([string]$Value)
    if ([string]::IsNullOrEmpty($Value)) { return '' }
    $s = $Value.Trim() -replace '[\s-]', ''
    if ($s.StartsWith('0x') -or $s.StartsWith('0X')) { $s = $s.Substring(2) }
    return $s.ToUpperInvariant()
}

function Get-BlackNormSerial {
    param([string]$Value)
    if ([string]::IsNullOrEmpty($Value)) { return '' }
    return ($Value.ToUpperInvariant() -replace '[^A-Z0-9]', '')
}

function ConvertTo-BlackF32Bits {
    param([double]$Value)
    [byte[]]$bytes = [System.BitConverter]::GetBytes([single]$Value)
    return [uint32][System.BitConverter]::ToUInt32($bytes, 0)
}

function ConvertFrom-BlackF32Bits {
    param([uint32]$Bits)
    [byte[]]$bytes = [System.BitConverter]::GetBytes([uint32]$Bits)
    return [double][System.BitConverter]::ToSingle($bytes, 0)
}

function Get-BlackRemainingTimeout {
    param([int]$DefaultMs = 1200)
    if ($null -eq $script:BlackDeadlineUtc) { return $DefaultMs }
    $remain = [int](($script:BlackDeadlineUtc - [DateTime]::UtcNow).TotalMilliseconds)
    if ($remain -le 0) {
        throw 'PINE deadline exceeded.'
    }
    if ($remain -lt $DefaultMs) { return $remain }
    return $DefaultMs
}

# ---------------------------------------------------------------------------
# FOV math (nearest-rounding lui snap, matching ARCHITECTURE 1.4)
# ---------------------------------------------------------------------------
function Get-BlackVcoef {
    param([string]$Variant)
    if ($Variant -eq 'community') { return (1.75 / (16.0 / 9.0)) }
    return 0.75
}

function Get-BlackAspectUsed {
    param([int]$Width, [int]$Height, [string]$Variant)
    if ($Variant -eq 'community') { return (16.0 / 9.0) }
    if ($Height -le 0) { return (16.0 / 9.0) }
    return ([double]$Width / [double]$Height)
}

function Get-BlackVfovFromBase {
    param([double]$Base, [double]$Vcoef)
    return 2.0 * [math]::Atan($Vcoef * [math]::Tan(($Base / 2.0) * [math]::PI / 180.0)) * 180.0 / [math]::PI
}

function Get-BlackBaseFromVfov {
    param([double]$Vfov, [double]$Vcoef)
    return 2.0 * [math]::Atan([math]::Tan(($Vfov / 2.0) * [math]::PI / 180.0) / $Vcoef) * 180.0 / [math]::PI
}

function Get-BlackHfov {
    param([double]$Vfov, [double]$Aspect)
    return 2.0 * [math]::Atan([math]::Tan(($Vfov / 2.0) * [math]::PI / 180.0) * $Aspect) * 180.0 / [math]::PI
}

function Get-BlackSnapFromBase {
    param([double]$Base, [double]$Vcoef, [double]$RequestedV = [double]::NaN)
    [uint32]$baseBits = ConvertTo-BlackF32Bits $Base
    [long]$snappedLong = ([long]$baseBits + 0x8000L) -band 0xFFFF0000L
    [uint32]$snapped = [uint32]$snappedLong
    [uint32]$hi16 = [uint32]([long]$snapped -shr 16)
    [uint32]$word = [uint32](0x3C010000L -bor [long]$hi16)
    [double]$usedBase = ConvertFrom-BlackF32Bits $snapped
    [double]$usedV = Get-BlackVfovFromBase $usedBase $Vcoef
    if ([double]::IsNaN($RequestedV)) { $RequestedV = $usedV }
    return [pscustomobject]@{
        RequestedV = [double]$RequestedV
        Base = [double]$Base
        BaseBits = [uint32]$baseBits
        SnappedBits = [uint32]$snapped
        Hi16 = [uint32]$hi16
        Word = [uint32]$word
        UsedBase = [double]$usedBase
        UsedV = [double]$usedV
        ResidualV = [double]($usedV - $RequestedV)
    }
}

function Get-BlackSnap {
    param([double]$Vfov, [double]$Vcoef)
    $base = Get-BlackBaseFromVfov $Vfov $Vcoef
    return Get-BlackSnapFromBase -Base $base -Vcoef $Vcoef -RequestedV $Vfov
}

function Get-BlackResolution {
    param($Profile, [int]$Width, [int]$Height)
    if ($null -eq $Profile) { $Profile = Get-BlackProfile }
    foreach ($r in $Profile.resolutions) {
        if ([int]$r.w -eq $Width -and [int]$r.h -eq $Height) { return $r }
    }
    $a = [double]$Width / [double]$Height
    $aBits = ConvertTo-BlackF32Bits $a
    $pBits = ConvertTo-BlackF32Bits (3.0 * $a / 4.0)
    $k1Bits = ConvertTo-BlackF32Bits ((4.0 / 3.0) / $a)
    $k2Bits = ConvertTo-BlackF32Bits (1.0 / [math]::Sqrt($a))
    return [pscustomobject]@{
        w = $Width
        h = $Height
        a = ('{0:X8}' -f $aBits)
        p = ('{0:X8}' -f $pBits)
        k1 = ('{0:X8}' -f $k1Bits)
        k2 = ('{0:X8}' -f $k2Bits)
    }
}

# ---------------------------------------------------------------------------
# INI / config
# ---------------------------------------------------------------------------
function Read-BlackIni {
    param([string]$Path)
    $result = @{}
    if ([string]::IsNullOrEmpty($Path)) { return $result }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $result }
    $section = ''
    foreach ($raw in [System.IO.File]::ReadAllLines($Path)) {
        $line = $raw.Trim()
        if ($line -eq '') { continue }
        if ($line.StartsWith(';') -or $line.StartsWith('#')) { continue }
        $m = [regex]::Match($line, '^\[(.+)\]$')
        if ($m.Success) {
            $section = $m.Groups[1].Value.Trim()
            if (-not $result.ContainsKey($section)) { $result[$section] = @{} }
            continue
        }
        $eq = $line.IndexOf('=')
        if ($eq -gt 0) {
            $key = $line.Substring(0, $eq).Trim()
            $value = $line.Substring($eq + 1).Trim()
            if ($section -eq '') {
                $section = 'global'
                if (-not $result.ContainsKey($section)) { $result[$section] = @{} }
            }
            if (-not $result.ContainsKey($section)) { $result[$section] = @{} }
            $result[$section][$key] = $value
        }
    }
    return $result
}

function Get-BlackConfig {
    param([string]$Path)
    if ([string]::IsNullOrEmpty($Path)) { $Path = $script:BlackConfigPath }
    $ini = Read-BlackIni $Path
    $inv = $script:BlackInv

    $width = 3440
    $height = 1440
    $fov = 55.41
    $variant = 'A'
    $patchesDir = ''
    $liveEnabled = $true
    $writeAlt = $true
    $socketOverride = ''
    $timeoutMs = 1200

    if ($ini.ContainsKey('settings')) {
        $s = $ini['settings']
        if ($s.ContainsKey('width') -and $s['width'] -ne '') { $width = [int]::Parse($s['width'], $inv) }
        if ($s.ContainsKey('height') -and $s['height'] -ne '') { $height = [int]::Parse($s['height'], $inv) }
        if ($s.ContainsKey('fov') -and $s['fov'] -ne '') { $fov = [double]::Parse($s['fov'], $inv) }
        if ($s.ContainsKey('variant') -and $s['variant'] -ne '') { $variant = $s['variant'].Trim() }
        if ($s.ContainsKey('patches_dir') -and $s['patches_dir'] -ne '') { $patchesDir = $s['patches_dir'].Trim() }
    }
    if ($ini.ContainsKey('live')) {
        $l = $ini['live']
        if ($l.ContainsKey('enabled') -and $l['enabled'] -ne '') { $liveEnabled = ($l['enabled'] -match '^(?i:true|1|yes|on)$') }
        if ($l.ContainsKey('write_alt_when_hip') -and $l['write_alt_when_hip'] -ne '') { $writeAlt = ($l['write_alt_when_hip'] -match '^(?i:true|1|yes|on)$') }
        if ($l.ContainsKey('socket') -and $l['socket'] -ne '') { $socketOverride = $l['socket'].Trim() }
        if ($l.ContainsKey('timeout_ms') -and $l['timeout_ms'] -ne '') { $timeoutMs = [int]::Parse($l['timeout_ms'], $inv) }
    }
    if ($variant -match '^(?i)community$') { $variant = 'community' }
    elseif ($variant -match '^(?i)b$') { $variant = 'B' }
    else { $variant = 'A' }

    return [pscustomobject]@{
        Path = $Path
        Width = $width
        Height = $height
        Fov = $fov
        Variant = $variant
        PatchesDir = $patchesDir
        LiveEnabled = $liveEnabled
        WriteAlt = $writeAlt
        SocketOverride = $socketOverride
        TimeoutMs = $timeoutMs
    }
}

function Get-PineSettings {
    param([string]$IniPath)
    $candidates = New-Object System.Collections.Generic.List[string]
    if ($IniPath) { $candidates.Add($IniPath) }
    if ($env:APPDATA) { $candidates.Add([System.IO.Path]::Combine($env:APPDATA, 'PCSX2', 'inis', 'PCSX2.ini')) }
    if ($env:USERPROFILE) { $candidates.Add([System.IO.Path]::Combine($env:USERPROFILE, 'Documents', 'PCSX2', 'inis', 'PCSX2.ini')) }

    $found = $null
    foreach ($c in $candidates) {
        if ($c -and (Test-Path -LiteralPath $c -PathType Leaf)) { $found = $c; break }
    }

    $enabled = $null
    $slot = 28011
    $source = 'none'
    if ($found) {
        $ini = Read-BlackIni $found
        if ($ini.ContainsKey('EmuCore')) {
            $e = $ini['EmuCore']
            if ($e.ContainsKey('EnablePINE') -and $e['EnablePINE'] -ne '') {
                $enabled = ($e['EnablePINE'] -match '^(?i:true|1|yes|on)$')
            }
            if ($e.ContainsKey('PINESlot') -and $e['PINESlot'] -ne '') {
                try { $slot = [int]::Parse($e['PINESlot'], $script:BlackInv) } catch { $slot = 28011 }
            }
        }
        $source = 'ini'
    }
    return [pscustomobject]@{ Enabled = $enabled; Slot = $slot; IniPath = $found; Source = $source }
}

function Get-BlackPaths {
    param($Profile)
    if ($null -eq $Profile) { $Profile = Get-BlackProfile }

    $patchesCandidates = New-Object System.Collections.Generic.List[string]
    if ($env:USERPROFILE) { $patchesCandidates.Add([System.IO.Path]::Combine($env:USERPROFILE, 'Documents', 'PCSX2', 'patches')) }
    if ($env:APPDATA) { $patchesCandidates.Add([System.IO.Path]::Combine($env:APPDATA, 'PCSX2', 'patches')) }

    $patches = $null
    foreach ($c in $patchesCandidates) {
        if (Test-Path -LiteralPath $c -PathType Container) { $patches = $c; break }
    }

    $iniCandidates = New-Object System.Collections.Generic.List[string]
    if ($env:APPDATA) { $iniCandidates.Add([System.IO.Path]::Combine($env:APPDATA, 'PCSX2', 'inis', 'PCSX2.ini')) }
    if ($env:USERPROFILE) { $iniCandidates.Add([System.IO.Path]::Combine($env:USERPROFILE, 'Documents', 'PCSX2', 'inis', 'PCSX2.ini')) }
    $ini = $null
    foreach ($c in $iniCandidates) {
        if (Test-Path -LiteralPath $c -PathType Leaf) { $ini = $c; break }
    }

    $deployed = $null
    if ($patches) { $deployed = [System.IO.Path]::Combine($patches, $Profile.pnach_name) }

    return [pscustomobject]@{
        ToolsDir = $script:BlackToolsDir
        ProjectDir = $script:BlackProjectDir
        PatchesCandidates = $patchesCandidates
        PatchesDir = $patches
        IniCandidates = $iniCandidates
        IniPath = $ini
        Deployed = $deployed
    }
}

function Get-BlackContext {
    param(
        [string]$ConfigPath,
        [string]$PatchesDir,
        [string]$PineIniPath,
        [int]$PinePort = 0,
        [string]$PineHost = '127.0.0.1',
        [int]$TimeoutMs = 1200
    )
    $profile = Get-BlackProfile
    $cfg = Get-BlackConfig -Path $ConfigPath
    $paths = Get-BlackPaths -Profile $profile

    $resolvedPatches = $PatchesDir
    if (-not $resolvedPatches -and $cfg.PatchesDir) { $resolvedPatches = $cfg.PatchesDir }
    if (-not $resolvedPatches) { $resolvedPatches = $paths.PatchesDir }

    $deployed = $null
    if ($resolvedPatches) { $deployed = [System.IO.Path]::Combine($resolvedPatches, $profile.pnach_name) }

    $iniPath = $PineIniPath
    if (-not $iniPath) { $iniPath = $paths.IniPath }
    $pine = Get-PineSettings -IniPath $iniPath
    if ($PinePort -gt 0) { $pine.Slot = $PinePort }

    return [pscustomobject]@{
        Profile = $profile
        Config = $cfg
        ConfigPath = $ConfigPath
        Paths = $paths
        PatchesDir = $resolvedPatches
        Deployed = $deployed
        Pine = $pine
        PineHost = $PineHost
        TimeoutMs = $TimeoutMs
    }
}

# ---------------------------------------------------------------------------
# pnach text generation (byte-identical to the contract goldens)
# ---------------------------------------------------------------------------
function New-BlackPnachText {
    param(
        $Profile,
        [int]$Width,
        [int]$Height,
        [double]$Vfov = 0,
        [string]$Variant = 'A',
        [bool]$IncludeOptional = $true
    )
    if ($null -eq $Profile) { $Profile = Get-BlackProfile }
    if ($Variant -notin @('A', 'B', 'community')) { $Variant = 'A' }

    $res = Get-BlackResolution -Profile $Profile -Width $Width -Height $Height
    $vcoef = Get-BlackVcoef $Variant
    $aspectUsed = Get-BlackAspectUsed $Width $Height $Variant

    if ($Vfov -le 0) {
        $snap = Get-BlackSnapFromBase -Base ([double]$Profile.fov.default_base) -Vcoef $vcoef
    }
    else {
        $snap = Get-BlackSnap -Vfov $Vfov -Vcoef $vcoef
    }

    $inv = $script:BlackInv
    $uvText = $snap.UsedV.ToString('0.00', $inv)
    $ubText = $snap.UsedBase.ToString('0.0', $inv)
    $hText = (Get-BlackHfov $snap.UsedV $aspectUsed).ToString('0.00', $inv)
    $aText = $aspectUsed.ToString('0.000000', $inv)
    $word = ('{0:X8}' -f $snap.Word)

    $aHex = $res.a.ToUpperInvariant()
    $pHex = $res.p.ToUpperInvariant()
    $k1 = $res.k1.ToUpperInvariant()
    $k2 = $res.k2.ToUpperInvariant()

    if ($Variant -eq 'community') {
        $aHex = ([string]$Profile.aspect.sixteen_nine.a).ToUpperInvariant()
        $pHex = ([string]$Profile.aspect.community_p).ToUpperInvariant()
        $kData = ([string]$Profile.aspect.community_k).ToUpperInvariant()
    }
    elseif ($Variant -eq 'B') {
        $kData = $k2
    }
    else {
        $kData = $k1
    }

    # Addresses come from the profile (single source of truth), not the template.
    $flags = $Profile.aspect.flags
    $flag0 = Get-BlackPnachAddr $flags[0]
    $flag1 = Get-BlackPnachAddr $flags[1]
    $flag2 = Get-BlackPnachAddr $flags[2]
    $cam0Addr = Get-BlackPnachAddr $Profile.aspect.camera0_aspect
    $cam1pAddr = Get-BlackPnachAddr $Profile.aspect.camera1_fov_factor
    $cam1Addr = Get-BlackPnachAddr $Profile.aspect.camera1_aspect
    $cam2Addr = Get-BlackPnachAddr $Profile.aspect.camera2_aspect
    $hudAddr = Get-BlackPnachAddr $Profile.aspect.hud_shrink
    $initAddr = Get-BlackPnachAddr $Profile.fov.init_addr
    $adsAddr = Get-BlackPnachAddr $Profile.fov.ads_addr
    $bridge = Get-BlackFovBridge $Profile
    $bridgeInitLoad = ('{0:X8}' -f [uint32]([Convert]::ToUInt32($initAddr, 16) + 4))
    $bridgeAdsLoad = ('{0:X8}' -f [uint32]([Convert]::ToUInt32($adsAddr, 16) + 4))

    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add(('gametitle=BLACK (Japan) SLPM-66354 B3A9F9ED {0}x{1}' -f $Width, $Height))

    if ($Variant -eq 'community') {
        $header = ('[21:9 community-style {0}x{1}]' -f $Width, $Height)
        $author = 'author=community 16:9 + 1.75 method; JP translation and packaging by this project'
        $description = 'description=Enable EXACTLY ONE ultrawide group. Disable the official "Widescreen 16:9" group. Community-style fallback: keep the official 16:9 aspect words, set the 1.75 FOV factor, and stretch the output to the panel.'
        $lines.Add('comment=21:9 community-style patch: 16:9 projection with a 1.75 FOV factor, stretched to the panel. Enable exactly ONE ultrawide group and disable the official "Widescreen 16:9" group. FOV uses a boot-installed live bridge; every bridge line is patch=0.')
        $lines.Add('comment=Constants: A=W/H=3FE38E39 (16:9 kept), p=3A/4=3FE00000 (1.75), k=3F400000 (0.75). The 16:9 image is stretched to the panel by gsaspectratio.')
    }
    else {
        $header = ('[Ultrawide 21:9 {0}x{1}]' -f $Width, $Height)
        $author = 'author=derived from the official PCSX2 16:9 patch (No.47 / Arapapa); 21:9 derivation and FOV knob by this project'
        if ($Variant -eq 'B') {
            $descTail = 'HUD shrink = 1/sqrt(A) (variant B).'
        }
        else {
            $descTail = 'HUD shrink = linear k (variant A).'
        }
        $description = 'description=Enable EXACTLY ONE ultrawide group. Disable the official "Widescreen 16:9" group. Leave the optional groups off until the aspect pass is clean. ' + $descTail
        $lines.Add('comment=21:9 true-aspect (Hor+) patch, derived from the official PCSX2 16:9 patch. Enable exactly ONE ultrawide group and disable the official "Widescreen 16:9" group. FOV uses a boot-installed live bridge; every bridge line is patch=0.')
        $lines.Add(('comment=Constants: A=W/H={0}, p=3A/4={1}, k=(4/3)/A={2}. At 16:9 these reduce exactly to the official 3FE38E39 / 3FAAAAAB / 3F400000.' -f $aHex, $pHex, $k1))
    }

    $lines.Add('')
    $lines.Add($header)
    $lines.Add($author)
    $lines.Add($description)
    $lines.Add(('gsaspectratio={0}:{1}' -f $Width, $Height))
    $lines.Add(('comment=Vertical FOV {0} (base {1}) ; horizontal ~{2} ; A={3}' -f $uvText, $ubText, $hText, $aText))
    $lines.Add('// --- widescreen enable flags (data words, not code) ---')
    $lines.Add(('patch=1,EE,{0},word,00000001 // 0 -> 1 : global .data widescreen flag' -f $flag0))
    $lines.Add(('patch=1,EE,{0},word,00000001 // 0 -> 1 : secondary manager widescreen flag (heap)' -f $flag1))
    $lines.Add(('patch=1,EE,{0},word,00000001 // 0 -> 1 : render/camera manager +0xC flag' -f $flag2))
    $lines.Add('// --- projection / camera constants (data floats) ---')

    if ($Variant -eq 'community') {
        $lines.Add(('patch=1,EE,{0},word,{1} // camera0 +0x74 aspect 16:9 kept' -f $cam0Addr, $aHex))
        $lines.Add(('patch=1,EE,{0},word,{1} // camera1 +0x70 Hor+ factor 1.75       (16:9 was 3FAAAAAB)' -f $cam1pAddr, $pHex))
        $lines.Add(('patch=1,EE,{0},word,{1} // camera1 +0x74 aspect 16:9 kept' -f $cam1Addr, $aHex))
        $lines.Add(('patch=1,EE,{0},word,{1} // camera2 +0x74 aspect 16:9 kept' -f $cam2Addr, $aHex))
        $lines.Add(('patch=1,EE,{0},word,{1} // HUD x shrink k=0.75 (16:9 kept)' -f $hudAddr, $kData))
    }
    else {
        $lines.Add(('patch=1,EE,{0},word,{1} // camera0 +0x74 aspect A            (16:9 was 3FE38E39)' -f $cam0Addr, $aHex))
        $lines.Add(('patch=1,EE,{0},word,{1} // camera1 +0x70 Hor+ factor p=3A/4   (16:9 was 3FAAAAAB)' -f $cam1pAddr, $pHex))
        $lines.Add(('patch=1,EE,{0},word,{1} // camera1 +0x74 aspect A            (16:9 was 3FE38E39)' -f $cam1Addr, $aHex))
        $lines.Add(('patch=1,EE,{0},word,{1} // camera2 +0x74 aspect A            (16:9 was 3FE38E39)' -f $cam2Addr, $aHex))
        $lines.Add(('patch=1,EE,{0},word,{1} // HUD x shrink k=(4/3)/A             (16:9 was 3F400000)' -f $hudAddr, $kData))
    }

    $lines.Add('// --- vertical FOV: static bridge + one live-loaded float ---')
    $lines.Add(('// The original lui/mtc1 pairs now load a writable float from 0x{0}.' -f $bridge.LiteralAddr))
    $lines.Add('// patch=0 installs the bridge once; the tool updates only the literal slot at runtime.')
    $lines.Add(('patch=0,EE,{0},word,{1:X8} // spawn/level init: lui at,literal-high' -f $initAddr, $bridge.Lui))
    $lines.Add(('patch=0,EE,{0},word,{1:X8} // spawn/level init: lwc1 f0,literal-low(at)' -f $bridgeInitLoad, $bridge.LoadF0))
    $lines.Add(('patch=0,EE,{0},word,{1:X8} // ADS/zoom setter: lui at,literal-high' -f $adsAddr, $bridge.Lui))
    $lines.Add(('patch=0,EE,{0},word,{1:X8} // ADS/zoom setter: lwc1 f12,literal-low(at)' -f $bridgeAdsLoad, $bridge.LoadF12))
    $lines.Add(('patch=0,EE,{0},word,{1:X8} // shared live FOV base {2}  (tool edits only this)' -f $bridge.LiteralAddr, $snap.SnappedBits, $ubText))

    if ($IncludeOptional) {
        $lines.Add('')
        $lines.Add('[60 FPS]')
        $lines.Add('author=Gabominated')
        $lines.Add('description=Optional, leave off for the first pass. Native 60 FPS; may need EE overclock (~180%). Test separately.')
        $lines.Add('patch=1,EE,001C5C38,word,24040001 //24040002')
        $lines.Add('patch=1,EE,001251B4,word,24040001 //24040002')
        $lines.Add('patch=1,EE,00102648,word,2404003C //2404001E')
        $lines.Add('patch=1,EE,001251A0,word,2410003C //2410001E')
        $lines.Add('')
        $lines.Add('[Video Mode]')
        $lines.Add('author=Gabominated')
        $lines.Add('description=Optional. Always show the standard 480p video selector.')
        $lines.Add('patch=1,EE,003BE924,word,00000001')
        $lines.Add('')
        $lines.Add('[No Blur While Reload]')
        $lines.Add('author=Gabominated')
        $lines.Add('description=Optional. Remove the reload blur.')
        $lines.Add('patch=1,EE,005721D4,word,00000000')
    }

    return (($lines -join "`n") + "`n")
}

# ---------------------------------------------------------------------------
# pnach reading / detection
# ---------------------------------------------------------------------------
function Test-BlackProjectFile {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    $text = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
    return ($text -match '(?m)^gametitle=.*BLACK \(Japan\).*SLPM-66354.*B3A9F9ED')
}

function Get-BlackPnachFov {
    param([string]$Path, $Profile)
    if ([string]::IsNullOrEmpty($Path)) { return $null }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
    if ($null -eq $Profile) { $Profile = Get-BlackProfile }

    $hudAddr = Get-BlackPnachAddr $Profile.aspect.hud_shrink
    $cam0Addr = Get-BlackPnachAddr $Profile.aspect.camera0_aspect
    $initAddr = Get-BlackPnachAddr $Profile.fov.init_addr
    $adsAddr = Get-BlackPnachAddr $Profile.fov.ads_addr
    $bridge = Get-BlackFovBridge $Profile

    $text = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
    $text = $text -replace "`r`n", "`n" -replace "`r", "`n"
    $lines = $text -split "`n"

    $start = -1
    $end = $lines.Length
    for ($i = 0; $i -lt $lines.Length; $i++) {
        if ($lines[$i] -match '^\[(Ultrawide 21:9|21:9 community-style)') {
            $start = $i
            for ($j = $i + 1; $j -lt $lines.Length; $j++) {
                if ($lines[$j] -match '^\[') { $end = $j; break }
            }
            break
        }
    }

    $width = $null
    $height = $null
    $group = $null
    $hud = $null
    $camA = $null
    $literalWord = $null
    $hasAspect = $false
    if ($start -ge 0) {
        $group = $lines[$start].Trim()
        for ($i = $start; $i -lt $end; $i++) {
            $ln = $lines[$i]
            $m = [regex]::Match($ln, '^gsaspectratio=(\d+):(\d+)')
            if ($m.Success) { $width = [int]$m.Groups[1].Value; $height = [int]$m.Groups[2].Value; $hasAspect = $true }
            $m = [regex]::Match($ln, ('^patch=1,EE,' + $hudAddr + ',word,([0-9A-Fa-f]{8})'))
            if ($m.Success) { $hud = $m.Groups[1].Value.ToUpperInvariant() }
            $m = [regex]::Match($ln, ('^patch=1,EE,' + $cam0Addr + ',word,([0-9A-Fa-f]{8})'))
            if ($m.Success) { $camA = $m.Groups[1].Value.ToUpperInvariant() }
            $m = [regex]::Match($ln, ('^patch=[0-2],EE,' + $bridge.LiteralAddr + ',word,([0-9A-Fa-f]{8})'))
            if ($m.Success) { $literalWord = $m.Groups[1].Value.ToUpperInvariant() }
        }
    }

    $word = $null
    [uint32]$baseBits = 0
    if (-not [string]::IsNullOrEmpty($literalWord)) {
        $baseBits = [Convert]::ToUInt32($literalWord, 16)
    }
    else {
        foreach ($addr in @($initAddr, $adsAddr)) {
            $m = [regex]::Match($text, ('(?m)^patch=[0-2],EE,' + $addr + ',word,([0-9A-Fa-f]{8})'))
            if ($m.Success) { $word = $m.Groups[1].Value; break }
        }
        if ([string]::IsNullOrEmpty($word)) { return $null }
        [uint32]$raw = [Convert]::ToUInt32($word, 16)
        [uint32]$hi16 = [uint32]($raw -band 0x0000FFFF)
        $baseBits = [uint32]([long]$hi16 -shl 16)
    }
    [double]$base = ConvertFrom-BlackF32Bits $baseBits

    $variant = 'A'
    if ($group -and $group.StartsWith('[21:9 community-style')) {
        $variant = 'community'
    }
    elseif ($camA -eq ([string]$Profile.aspect.sixteen_nine.a).ToUpperInvariant() -and $hud -eq ([string]$Profile.aspect.community_k).ToUpperInvariant()) {
        $variant = 'community'
    }
    elseif ($width -and $height -and $hud) {
        $res = Get-BlackResolution -Profile $Profile -Width $width -Height $height
        if ($hud -eq $res.k2.ToUpperInvariant()) { $variant = 'B' }
        else { $variant = 'A' }
    }

    if (-not $width) { $width = 3440 }
    if (-not $height) { $height = 1440 }
    $vcoef = Get-BlackVcoef $variant
    $aspectUsed = Get-BlackAspectUsed $width $height $variant
    $usedV = Get-BlackVfovFromBase $base $vcoef
    $horizontal = Get-BlackHfov $usedV $aspectUsed

    return [pscustomobject]@{
        Path = $Path
        Base = [double]$base
        BaseBits = [uint32]$baseBits
        Word = [uint32]$raw
        Width = [int]$width
        Height = [int]$height
        Variant = $variant
        Group = $group
        HasAspect = [bool]$hasAspect
        UsedV = [double]$usedV
        Horizontal = [double]$horizontal
    }
}

function Get-BlackInstalledPatch {
    param($Context)
    $empty = [pscustomobject]@{
        Status = 'missing'
        Path = $null
        PatchesDir = $null
        Width = $null
        Height = $null
        Variant = $null
        Group = $null
        HasAspect = $false
    }
    if ($null -eq $Context) { return $empty }
    $profile = $Context.Profile
    if ($null -eq $profile) { $profile = Get-BlackProfile }
    $patchesDir = [string]$Context.PatchesDir
    if ([string]::IsNullOrEmpty($patchesDir) -or
        -not (Test-Path -LiteralPath $patchesDir -PathType Container)) {
        return $empty
    }

    $path = [string]$Context.Deployed
    if ([string]::IsNullOrEmpty($path)) {
        $path = [System.IO.Path]::Combine($patchesDir, [string]$profile.pnach_name)
    }
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        return [pscustomobject]@{
            Status = 'missing'
            Path = $null
            PatchesDir = $patchesDir
            Width = $null
            Height = $null
            Variant = $null
            Group = $null
            HasAspect = $false
        }
    }
    if (-not (Test-BlackProjectFile -Path $path)) {
        return [pscustomobject]@{
            Status = 'foreign'
            Path = $path
            PatchesDir = $patchesDir
            Width = $null
            Height = $null
            Variant = $null
            Group = $null
            HasAspect = $false
        }
    }

    $fov = Get-BlackPnachFov -Path $path -Profile $profile
    if ($null -eq $fov) {
        return [pscustomobject]@{
            Status = 'no_group'
            Path = $path
            PatchesDir = $patchesDir
            Width = $null
            Height = $null
            Variant = $null
            Group = $null
            HasAspect = $false
        }
    }

    $group = [string]$fov.Group
    $knownGroup = ($group -match '^\[(Ultrawide 21:9|21:9 community-style)')
    $knownVariant = ([string]$fov.Variant -in @('A', 'B', 'community'))
    $positiveSize = ([int]$fov.Width -gt 0 -and [int]$fov.Height -gt 0)
    $status = 'ok'
    if (-not $fov.HasAspect -or -not $knownGroup -or -not $knownVariant -or -not $positiveSize) {
        $status = 'no_group'
    }
    return [pscustomobject]@{
        Status = $status
        Path = $path
        PatchesDir = $patchesDir
        Width = [int]$fov.Width
        Height = [int]$fov.Height
        Variant = [string]$fov.Variant
        Group = $group
        HasAspect = [bool]$fov.HasAspect
    }
}

function Test-BlackPnachWritten {
    param(
        $Profile,
        [string]$Path,
        [string]$Word,
        [string]$Variant,
        [int]$Width,
        [int]$Height,
        [string[]]$OptionalHeaders
    )
    if ($null -eq $Profile) { $Profile = Get-BlackProfile }
    $text = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
    $text = $text -replace "`r`n", "`n" -replace "`r", "`n"

    $res = Get-BlackResolution -Profile $Profile -Width $Width -Height $Height
    $aHex = $res.a.ToUpperInvariant()
    $pHex = $res.p.ToUpperInvariant()
    $k1 = $res.k1.ToUpperInvariant()
    $k2 = $res.k2.ToUpperInvariant()
    if ($Variant -eq 'community') {
        $aHex = ([string]$Profile.aspect.sixteen_nine.a).ToUpperInvariant()
        $pHex = ([string]$Profile.aspect.community_p).ToUpperInvariant()
        $kData = ([string]$Profile.aspect.community_k).ToUpperInvariant()
    }
    elseif ($Variant -eq 'B') {
        $kData = $k2
    }
    else {
        $kData = $k1
    }

    $cam0Addr = Get-BlackPnachAddr $Profile.aspect.camera0_aspect
    $cam1pAddr = Get-BlackPnachAddr $Profile.aspect.camera1_fov_factor
    $cam1Addr = Get-BlackPnachAddr $Profile.aspect.camera1_aspect
    $cam2Addr = Get-BlackPnachAddr $Profile.aspect.camera2_aspect
    $hudAddr = Get-BlackPnachAddr $Profile.aspect.hud_shrink
    $initAddr = Get-BlackPnachAddr $Profile.fov.init_addr
    $adsAddr = Get-BlackPnachAddr $Profile.fov.ads_addr
    $bridge = Get-BlackFovBridge $Profile
    [uint32]$wordRaw = [Convert]::ToUInt32($Word, 16)
    [uint32]$literalBits = [uint32](([long]$wordRaw -band 0xFFFFL) -shl 16)
    $bridgePairs = @(
        @($initAddr, ('{0:X8}' -f $bridge.Lui)),
        @(('{0:X8}' -f [uint32]([Convert]::ToUInt32($initAddr, 16) + 4)), ('{0:X8}' -f $bridge.LoadF0)),
        @($adsAddr, ('{0:X8}' -f $bridge.Lui)),
        @(('{0:X8}' -f [uint32]([Convert]::ToUInt32($adsAddr, 16) + 4)), ('{0:X8}' -f $bridge.LoadF12)),
        @($bridge.LiteralAddr, ('{0:X8}' -f $literalBits))
    )
    foreach ($pair in $bridgePairs) {
        $m = [regex]::Match($text, ('(?m)^patch=0,EE,' + $pair[0] + ',word,([0-9A-Fa-f]{8})'))
        if (-not $m.Success) { return [pscustomobject]@{ Ok = $false; Message = ('missing FOV bridge line ' + $pair[0]) } }
        if ($m.Groups[1].Value.ToUpperInvariant() -ne $pair[1].ToUpperInvariant()) {
            return [pscustomobject]@{ Ok = $false; Message = ('FOV bridge ' + $pair[0] + ' = ' + $m.Groups[1].Value + ', expected ' + $pair[1]) }
        }
    }

    $dataPairs = @(
        @($cam0Addr, $aHex),
        @($cam1pAddr, $pHex),
        @($cam1Addr, $aHex),
        @($cam2Addr, $aHex),
        @($hudAddr, $kData)
    )
    foreach ($pair in $dataPairs) {
        $m = [regex]::Match($text, ('(?m)^patch=1,EE,' + $pair[0] + ',word,([0-9A-Fa-f]{8})'))
        if (-not $m.Success) { return [pscustomobject]@{ Ok = $false; Message = ('missing data line ' + $pair[0]) } }
        if ($m.Groups[1].Value.ToUpperInvariant() -ne $pair[1].ToUpperInvariant()) {
            return [pscustomobject]@{ Ok = $false; Message = ('data ' + $pair[0] + ' = ' + $m.Groups[1].Value + ', expected ' + $pair[1]) }
        }
    }

    if ($OptionalHeaders) {
        foreach ($h in $OptionalHeaders) {
            if ($text -notmatch ('(?m)^' + [regex]::Escape($h) + '$')) {
                return [pscustomobject]@{ Ok = $false; Message = ('missing optional group ' + $h) }
            }
        }
    }
    return [pscustomobject]@{ Ok = $true; Message = '' }
}

# ---------------------------------------------------------------------------
# Atomic file write
# ---------------------------------------------------------------------------
function Write-BlackFileAtomic {
    param([string]$Path, [string]$Text, [bool]$MakeBackup = $true)
    $dir = Split-Path -Parent $Path
    if ([string]::IsNullOrEmpty($dir)) { $dir = '.' }
    if (-not (Test-Path -LiteralPath $dir -PathType Container)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }

    $normalized = $Text -replace "`r`n", "`n" -replace "`r", "`n"

    $old = $null
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        $old = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
        $old = $old -replace "`r`n", "`n" -replace "`r", "`n"
        if ($old -eq $normalized) {
            return [pscustomobject]@{ Changed = $false; Backup = $null }
        }
    }

    $backup = $null
    if ($MakeBackup -and $null -ne $old -and $old.Length -gt 0) {
        $backup = $Path + '.bak'
        [System.IO.File]::Copy($Path, $backup, $true)
    }

    $procId = [System.Diagnostics.Process]::GetCurrentProcess().Id
    $tmp = [System.IO.Path]::Combine($dir, ('.' + [System.IO.Path]::GetFileName($Path) + '.tmp.' + $procId))
    $enc = [System.Text.UTF8Encoding]::new($false)
    [System.IO.File]::WriteAllText($tmp, $normalized, $enc)

    try {
        if (Test-Path -LiteralPath $Path -PathType Leaf) {
            [System.IO.File]::Replace($tmp, $Path, $null)
        }
        else {
            [System.IO.File]::Move($tmp, $Path)
        }
    }
    catch {
        try {
            if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
        }
        catch { }
        throw
    }

    return [pscustomobject]@{ Changed = $true; Backup = $backup }
}

# ---------------------------------------------------------------------------
# In-place pnach edit (preserve unknown lines/groups, atomic, idempotent)
# ---------------------------------------------------------------------------
function Update-BlackPnach {
    param(
        $Profile,
        [string]$Path,
        [double]$Vfov = 0,
        [string]$Variant = '',
        [int]$Width = 0,
        [int]$Height = 0,
        [switch]$Rebuild
    )
    if ($null -eq $Profile) { $Profile = Get-BlackProfile }

    $exists = Test-Path -LiteralPath $Path -PathType Leaf
    $existing = $null
    if ($exists) { $existing = Get-BlackPnachFov -Path $Path -Profile $Profile }

    $w = $Width
    $h = $Height
    if ($w -le 0 -and $existing -and $existing.Width) { $w = $existing.Width }
    if ($h -le 0 -and $existing -and $existing.Height) { $h = $existing.Height }
    if ($w -le 0) { $w = 3440 }
    if ($h -le 0) { $h = 1440 }

    $v = $Variant
    if ([string]::IsNullOrEmpty($v)) {
        if ($existing -and $existing.Variant -ne 'unknown') { $v = $existing.Variant }
        else { $v = 'A' }
    }
    if ($v -notin @('A', 'B', 'community')) { $v = 'A' }
    $rewriteVariant = -not [string]::IsNullOrEmpty($Variant)

    $res = Get-BlackResolution -Profile $Profile -Width $w -Height $h
    $vcoef = Get-BlackVcoef $v
    $aspectUsed = Get-BlackAspectUsed $w $h $v
    if ($Vfov -le 0) {
        $snap = Get-BlackSnapFromBase -Base ([double]$Profile.fov.default_base) -Vcoef $vcoef
    }
    else {
        $snap = Get-BlackSnap -Vfov $Vfov -Vcoef $vcoef
    }

    $inv = $script:BlackInv
    $uvText = $snap.UsedV.ToString('0.00', $inv)
    $ubText = $snap.UsedBase.ToString('0.0', $inv)
    $hText = (Get-BlackHfov $snap.UsedV $aspectUsed).ToString('0.00', $inv)
    $aText = $aspectUsed.ToString('0.000000', $inv)
    $word = ('{0:X8}' -f $snap.Word)
    $vcomment = ('comment=Vertical FOV {0} (base {1}) ; horizontal ~{2} ; A={3}' -f $uvText, $ubText, $hText, $aText)

    $aHex = $res.a.ToUpperInvariant()
    $pHex = $res.p.ToUpperInvariant()
    $k1 = $res.k1.ToUpperInvariant()
    $k2 = $res.k2.ToUpperInvariant()
    if ($v -eq 'community') {
        $aHex = ([string]$Profile.aspect.sixteen_nine.a).ToUpperInvariant()
        $pHex = ([string]$Profile.aspect.community_p).ToUpperInvariant()
        $kData = ([string]$Profile.aspect.community_k).ToUpperInvariant()
    }
    elseif ($v -eq 'B') {
        $kData = $k2
    }
    else {
        $kData = $k1
    }

    # Addresses come from the profile (single source of truth).
    $cam0Addr = Get-BlackPnachAddr $Profile.aspect.camera0_aspect
    $cam1pAddr = Get-BlackPnachAddr $Profile.aspect.camera1_fov_factor
    $cam1Addr = Get-BlackPnachAddr $Profile.aspect.camera1_aspect
    $cam2Addr = Get-BlackPnachAddr $Profile.aspect.camera2_aspect
    $hudAddr = Get-BlackPnachAddr $Profile.aspect.hud_shrink
    $initAddr = Get-BlackPnachAddr $Profile.fov.init_addr
    $adsAddr = Get-BlackPnachAddr $Profile.fov.ads_addr
    $fovPattern = '^patch=([0-2]),EE,(' + $initAddr + '|' + $adsAddr + '),word,([0-9A-Fa-f]{8})(.*)$'

    $resultBase = [ordered]@{
        Code = 'OK'
        Changed = $false
        Backup = $null
        Warnings = @()
        UsedV = $snap.UsedV
        UsedBase = $snap.UsedBase
        Horizontal = (Get-BlackHfov $snap.UsedV $aspectUsed)
        Path = $Path
        Message = ''
    }

    # ---- rebuild / create -------------------------------------------------
    if ($Rebuild -or -not $exists) {
        $newText = New-BlackPnachText -Profile $Profile -Width $w -Height $h -Vfov $Vfov -Variant $v
        try {
            $wr = Write-BlackFileAtomic -Path $Path -Text $newText -MakeBackup $true
        }
        catch {
            $resultBase.Code = 'ERR_PNACH_WRITE'
            $resultBase.Message = $_.Exception.Message
            return [pscustomobject]$resultBase
        }
        $opt = @('[60 FPS]', '[Video Mode]', '[No Blur While Reload]')
        $verify = Test-BlackPnachWritten -Profile $Profile -Path $Path -Word $word -Variant $v -Width $w -Height $h -OptionalHeaders $opt
        if (-not $verify.Ok) {
            $resultBase.Code = 'ERR_PNACH_VERIFY'
            $resultBase.Backup = $wr.Backup
            $resultBase.Message = $verify.Message
            return [pscustomobject]$resultBase
        }
        $resultBase.Changed = $wr.Changed
        $resultBase.Backup = $wr.Backup
        return [pscustomobject]$resultBase
    }

    # ---- foreign / no group ----------------------------------------------
    if (-not (Test-BlackProjectFile -Path $Path)) {
        $resultBase.Code = 'ERR_FOREIGN_FILE'
        $resultBase.Message = ('{0} exists but is not one of our patches.' -f $Path)
        return [pscustomobject]$resultBase
    }

    $text = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
    $text = $text -replace "`r`n", "`n" -replace "`r", "`n"
    $lines = $text -split "`n"

    $start = -1
    $end = $lines.Length
    for ($i = 0; $i -lt $lines.Length; $i++) {
        if ($lines[$i] -match '^\[(Ultrawide 21:9|21:9 community-style)') {
            $start = $i
            for ($j = $i + 1; $j -lt $lines.Length; $j++) {
                if ($lines[$j] -match '^\[') { $end = $j; break }
            }
            break
        }
    }
    if ($start -lt 0) {
        $resultBase.Code = 'ERR_NO_GROUP'
        $resultBase.Message = ('{0} has no "Ultrawide 21:9" group to update.' -f $Path)
        return [pscustomobject]$resultBase
    }

    $newHeader = $null
    if ($v -eq 'community') { $newHeader = ('[21:9 community-style {0}x{1}]' -f $w, $h) }
    else { $newHeader = ('[Ultrawide 21:9 {0}x{1}]' -f $w, $h) }

    $warnings = New-Object System.Collections.Generic.List[string]
    $out = New-Object System.Collections.Generic.List[string]
    $sawFov = $false
    $sawVComment = $false
    $lastPatchOut = -1
    $lastMetaOut = -1
    $inGroup = $false

    for ($i = 0; $i -lt $lines.Length; $i++) {
        $line = $lines[$i]
        if ($i -eq $start) { $inGroup = $true }
        elseif ($i -eq $end) { $inGroup = $false }

        # FOV lines are rewritten anywhere in the file (matches fovtool.write_pnach_fov).
        if ($line -match $fovPattern) {
            $flag = $matches[1]
            $addr = $matches[2]
            $rest = $matches[4]
            if ($flag -ne '0') {
                $warnings.Add('converted a patch=1/2 FOV line to patch=0 (it must not run every frame)')
            }
            $out.Add(('patch=0,EE,{0},word,{1}{2}' -f $addr, $word, $rest))
            $sawFov = $true
            if ($inGroup) { $lastPatchOut = $out.Count - 1 }
            continue
        }

        if ($inGroup) {
            if ($i -eq $start -and $rewriteVariant) {
                if ($line.Trim() -ne $newHeader) {
                    $oldName = $line.Trim().TrimStart('[').TrimEnd(']')
                    $newName = $newHeader.TrimStart('[').TrimEnd(']')
                    $warnings.Add(("group_renamed: renamed '{0}' to '{1}'; re-select the group in PCSX2" -f $oldName, $newName))
                }
                $out.Add($newHeader)
                continue
            }

            if ($line -match '^comment=.*Vertical FOV') {
                $out.Add($vcomment)
                $sawVComment = $true
                continue
            }

            if ($rewriteVariant) {
                $newLine = $line
                if ($line -match ('^patch=1,EE,' + $cam0Addr + ',word,([0-9A-Fa-f]{8})(.*)$')) {
                    $newLine = 'patch=1,EE,' + $cam0Addr + ',word,' + $aHex + $matches[2]
                }
                elseif ($line -match ('^patch=1,EE,' + $cam1pAddr + ',word,([0-9A-Fa-f]{8})(.*)$')) {
                    $newLine = 'patch=1,EE,' + $cam1pAddr + ',word,' + $pHex + $matches[2]
                }
                elseif ($line -match ('^patch=1,EE,' + $cam1Addr + ',word,([0-9A-Fa-f]{8})(.*)$')) {
                    $newLine = 'patch=1,EE,' + $cam1Addr + ',word,' + $aHex + $matches[2]
                }
                elseif ($line -match ('^patch=1,EE,' + $cam2Addr + ',word,([0-9A-Fa-f]{8})(.*)$')) {
                    $newLine = 'patch=1,EE,' + $cam2Addr + ',word,' + $aHex + $matches[2]
                }
                elseif ($line -match ('^patch=1,EE,' + $hudAddr + ',word,([0-9A-Fa-f]{8})(.*)$')) {
                    $newLine = 'patch=1,EE,' + $hudAddr + ',word,' + $kData + $matches[2]
                }
                if ($newLine -match '^patch=') { $lastPatchOut = $out.Count }
                if ($newLine -match '^(description|gsaspectratio)=') { $lastMetaOut = $out.Count }
                $out.Add($newLine)
                continue
            }

            if ($line -match '^patch=') { $lastPatchOut = $out.Count }
            if ($line -match '^(description|gsaspectratio)=') { $lastMetaOut = $out.Count }
            $out.Add($line)
            continue
        }

        if ($i -ne $start -and $i -ne $end) {
            $out.Add($line)
        }
        elseif ($i -eq $end) {
            $out.Add($line)
        }
    }

    if (-not $sawFov) {
        $ins = $lastPatchOut
        if ($ins -lt 0) { $ins = $lastMetaOut }
        if ($ins -lt 0) { $ins = $start }
        $block = @(
            '// --- vertical FOV base (code immediates, applied ONCE at boot) ---',
            '// lui at,0x428C == 70.0 deg.  patch=0 is required: a patch=1 line would be',
            '// re-applied every vsync and would overwrite the live FOV data writes.',
            ('patch=0,EE,' + $initAddr + ',word,' + $word + ' // spawn/level init base ' + $ubText + '  (default; the tool edits this)'),
            ('patch=0,EE,' + $adsAddr + ',word,' + $word + ' // ADS/zoom setter base ' + $ubText + '  (default; the tool edits this)')
        )
        $existingGroupText = ($lines[$start..($end - 1)] -join "`n")
        if ($existingGroupText -match 'vertical FOV base \(code immediates') {
            $block = $block[3..($block.Count - 1)]
        }
        $out.InsertRange($ins + 1, [string[]]$block)
    }
    if (-not $sawVComment) {
        $ins2 = $lastMetaOut
        if ($ins2 -lt 0) { $ins2 = $start }
        $out.Insert($ins2 + 1, $vcomment)
    }

    $newText = ($out -join "`n")
    $newText = Update-BlackFovBridgeText -Text $newText -Profile $Profile -Word $word
    if (-not $newText.EndsWith("`n")) { $newText += "`n" }

    $optPresent = @()
    foreach ($hdr in @('[60 FPS]', '[Video Mode]', '[No Blur While Reload]')) {
        if ($text -match ('(?m)^' + [regex]::Escape($hdr) + '$')) { $optPresent += $hdr }
    }

    try {
        $wr = Write-BlackFileAtomic -Path $Path -Text $newText -MakeBackup $true
    }
    catch {
        $resultBase.Code = 'ERR_PNACH_WRITE'
        $resultBase.Message = $_.Exception.Message
        return [pscustomobject]$resultBase
    }

    $verify = Test-BlackPnachWritten -Profile $Profile -Path $Path -Word $word -Variant $v -Width $w -Height $h -OptionalHeaders $optPresent
    if (-not $verify.Ok) {
        $resultBase.Code = 'ERR_PNACH_VERIFY'
        $resultBase.Backup = $wr.Backup
        $resultBase.Message = $verify.Message
        return [pscustomobject]$resultBase
    }

    $resultBase.Changed = $wr.Changed
    $resultBase.Backup = $wr.Backup
    $resultBase.Warnings = $warnings.ToArray()
    return [pscustomobject]$resultBase
}

# ---------------------------------------------------------------------------
# PINE TCP transport (framing matches PCSX2 PINE.cpp)
# ---------------------------------------------------------------------------
function Read-PineExact {
    param([System.IO.Stream]$Stream, [int]$Count)
    if ($Count -le 0) { return ,([byte[]]@()) }
    $buffer = New-Object byte[] $Count
    $offset = 0
    while ($offset -lt $Count) {
        $read = $Stream.Read($buffer, $offset, $Count - $offset)
        if ($read -le 0) { throw 'PINE connection closed while reading a reply.' }
        $offset += $read
    }
    return ,$buffer
}

function Send-PinePacket {
    param([System.IO.Stream]$Stream, [byte[]]$Payload, [int]$TimeoutMs = 0)
    if ($null -eq $Payload -or $Payload.Length -eq 0) { throw 'Empty PINE payload.' }
    if ($TimeoutMs -le 0) { $TimeoutMs = Get-BlackRemainingTimeout 1200 }
    try { $Stream.WriteTimeout = $TimeoutMs; $Stream.ReadTimeout = $TimeoutMs } catch { }
    [uint32]$packetLen = [uint32](4 + $Payload.Length)
    [byte[]]$header = [System.BitConverter]::GetBytes($packetLen)
    $Stream.Write($header, 0, 4)
    $Stream.Write($Payload, 0, $Payload.Length)
    $Stream.Flush()
}

function Receive-PineReply {
    param([System.IO.Stream]$Stream)
    [byte[]]$lenBuf = Read-PineExact -Stream $Stream -Count 4
    [uint32]$replyLen = [System.BitConverter]::ToUInt32($lenBuf, 0)
    if ($replyLen -lt 5 -or $replyLen -gt 650000) {
        throw ('Bad PINE reply length: ' + $replyLen)
    }
    [byte[]]$body = Read-PineExact -Stream $Stream -Count ([int]$replyLen - 4)
    [int]$status = [int]$body[0]
    [byte[]]$data = @()
    if ($body.Length -gt 1) {
        $data = New-Object byte[] ($body.Length - 1)
        [System.Array]::Copy($body, 1, $data, 0, $body.Length - 1)
    }
    return [pscustomobject]@{ Length = [int]$replyLen; Status = $status; Data = $data }
}

function Invoke-PineRequest {
    param([System.IO.Stream]$Stream, [byte[]]$Payload, [int]$TimeoutMs = 0)
    Send-PinePacket -Stream $Stream -Payload $Payload -TimeoutMs $TimeoutMs
    $reply = Receive-PineReply -Stream $Stream
    if ($reply.Status -ne 0) {
        throw ('PINE command failed (status 0x{0:X2}).' -f $reply.Status)
    }
    return $reply
}

function ConvertTo-PineTcpClient {
    param([string]$HostName = '127.0.0.1', [int]$Port = 28011, [int]$TimeoutMs = 0)
    if ($TimeoutMs -le 0) { $TimeoutMs = Get-BlackRemainingTimeout 1200 }
    $client = New-Object System.Net.Sockets.TcpClient
    $iar = $null
    try {
        $iar = $client.BeginConnect($HostName, $Port, $null, $null)
        $wait = $iar.AsyncWaitHandle
        try {
            if (-not $wait.WaitOne($TimeoutMs)) {
                throw ('PINE connect timed out after {0} ms to {1}:{2}.' -f $TimeoutMs, $HostName, $Port)
            }
            $client.EndConnect($iar)
        }
        finally {
            try { $wait.Close() } catch { }
        }
    }
    catch {
        try { $client.Close() } catch { }
        throw
    }
    return $client
}

function Get-PineStatus {
    param([System.IO.Stream]$Stream, [int]$TimeoutMs = 0)
    [byte[]]$payload = @(0x0F)
    $reply = Invoke-PineRequest -Stream $Stream -Payload $payload -TimeoutMs $TimeoutMs
    if ($reply.Data.Length -lt 4) { throw 'Short PINE status reply.' }
    return [uint32][System.BitConverter]::ToUInt32($reply.Data, 0)
}

function Get-PineString {
    param([System.IO.Stream]$Stream, [byte]$Op, [int]$TimeoutMs = 0)
    [byte[]]$payload = @($Op)
    $reply = Invoke-PineRequest -Stream $Stream -Payload $payload -TimeoutMs $TimeoutMs
    if ($reply.Data.Length -lt 4) { throw 'Short PINE string reply.' }
    [uint32]$size = [System.BitConverter]::ToUInt32($reply.Data, 0)
    if ($size -lt 1 -or (4 + [int]$size) -gt $reply.Data.Length) { throw 'Malformed PINE string reply.' }
    $count = [int]$size - 1
    if ($count -le 0) { return '' }
    $bytes = New-Object byte[] $count
    [System.Array]::Copy($reply.Data, 4, $bytes, 0, $count)
    return [System.Text.Encoding]::UTF8.GetString($bytes)
}

function Invoke-PineReadRaw {
    param([System.IO.Stream]$Stream, [byte]$Op, [uint32]$Address, [int]$Size, [int]$TimeoutMs = 0)
    $list = New-Object System.Collections.Generic.List[byte]
    $list.Add($Op)
    [uint32]$norm = ConvertTo-PineAddress $Address
    $list.AddRange([System.BitConverter]::GetBytes($norm))
    [byte[]]$payload = $list.ToArray()
    $reply = Invoke-PineRequest -Stream $Stream -Payload $payload -TimeoutMs $TimeoutMs
    if ($reply.Data.Length -lt $Size) { throw 'Short PINE read reply.' }
    return $reply
}

function Read-PineU8 {
    param([System.IO.Stream]$Stream, [uint32]$Address, [int]$TimeoutMs = 0)
    $reply = Invoke-PineReadRaw -Stream $Stream -Op ([byte]0x00) -Address $Address -Size 1 -TimeoutMs $TimeoutMs
    return [uint32]$reply.Data[0]
}

function Read-PineU32 {
    param([System.IO.Stream]$Stream, [uint32]$Address, [int]$TimeoutMs = 0)
    $reply = Invoke-PineReadRaw -Stream $Stream -Op ([byte]0x02) -Address $Address -Size 4 -TimeoutMs $TimeoutMs
    return [uint32][System.BitConverter]::ToUInt32($reply.Data, 0)
}

function Read-PineF32 {
    param([System.IO.Stream]$Stream, [uint32]$Address, [int]$TimeoutMs = 0)
    return ConvertFrom-BlackF32Bits (Read-PineU32 -Stream $Stream -Address $Address -TimeoutMs $TimeoutMs)
}

function Write-PineU32 {
    param([System.IO.Stream]$Stream, [uint32]$Address, [uint32]$Value, [int]$TimeoutMs = 0)
    $list = New-Object System.Collections.Generic.List[byte]
    $list.Add([byte]0x06)
    [uint32]$norm = ConvertTo-PineAddress $Address
    $list.AddRange([System.BitConverter]::GetBytes($norm))
    $list.AddRange([System.BitConverter]::GetBytes($Value))
    [byte[]]$payload = $list.ToArray()
    $null = Invoke-PineRequest -Stream $Stream -Payload $payload -TimeoutMs $TimeoutMs
}

function Write-PineF32 {
    param([System.IO.Stream]$Stream, [uint32]$Address, [double]$Value, [int]$TimeoutMs = 0)
    Write-PineU32 -Stream $Stream -Address $Address -Value (ConvertTo-BlackF32Bits $Value) -TimeoutMs $TimeoutMs
}

function Write-PineU32Batch {
    param([System.IO.Stream]$Stream, [object[]]$Writes, [int]$TimeoutMs = 0)
    if ($null -eq $Writes -or $Writes.Count -eq 0) { return }
    $list = New-Object System.Collections.Generic.List[byte]
    foreach ($w in $Writes) {
        $list.Add([byte]0x06)
        [uint32]$norm = ConvertTo-PineAddress ([uint32]$w.Address)
        $list.AddRange([System.BitConverter]::GetBytes($norm))
        $list.AddRange([System.BitConverter]::GetBytes([uint32]$w.Value))
    }
    [byte[]]$payload = $list.ToArray()
    $null = Invoke-PineRequest -Stream $Stream -Payload $payload -TimeoutMs $TimeoutMs
}

function Read-PineU32Batch {
    param([System.IO.Stream]$Stream, [uint32[]]$Addresses, [int]$TimeoutMs = 0)
    if ($null -eq $Addresses -or $Addresses.Count -eq 0) { return ,([uint32[]]@()) }
    $list = New-Object System.Collections.Generic.List[byte]
    foreach ($a in $Addresses) {
        $list.Add([byte]0x02)
        [uint32]$norm = ConvertTo-PineAddress $a
        $list.AddRange([System.BitConverter]::GetBytes($norm))
    }
    [byte[]]$payload = $list.ToArray()
    $reply = Invoke-PineRequest -Stream $Stream -Payload $payload -TimeoutMs $TimeoutMs
    $values = New-Object System.Collections.Generic.List[uint32]
    for ($i = 0; $i -lt $Addresses.Count; $i++) {
        $values.Add([uint32][System.BitConverter]::ToUInt32($reply.Data, $i * 4))
    }
    return ,$values.ToArray()
}

# ---------------------------------------------------------------------------
# Live FOV plan (pure reads; no writes)
# ---------------------------------------------------------------------------
function New-BlackSkippedPlan {
    param([string]$Reason)
    return [pscustomobject]@{
        Mode = 'skipped'
        Reason = $Reason
        PlayerPtr = $null
        FovPtr = $null
        CameraBase = $null
        CurrentBase = $null
        Aiming = $false
        Bits = [uint32]0
        UsedBase = $null
        UsedV = $null
        Writes = @()
        Verify = @()
        Notes = @()
    }
}

function Get-BlackLivePlan {
    param(
        [System.IO.Stream]$Stream,
        $Profile,
        [double]$Vfov,
        [string]$Variant = 'A',
        [bool]$WriteAlt = $true,
        [int]$TimeoutMs = 0
    )
    if ($null -eq $Profile) { $Profile = Get-BlackProfile }

    $notes = New-Object System.Collections.Generic.List[string]
    $pMin = ConvertTo-BlackUInt32 $Profile.validation.pointer_range[0]
    $pMax = ConvertTo-BlackUInt32 $Profile.validation.pointer_range[1]

    $playerRaw = Read-PineU32 -Stream $Stream -Address (ConvertTo-BlackUInt32 $Profile.player.global) -TimeoutMs $TimeoutMs
    [uint32]$player = ConvertTo-PineAddress $playerRaw
    if ($player -lt $pMin -or $player -ge $pMax) {
        return New-BlackSkippedPlan 'no_player'
    }

    $aimAddr = [uint32]($player + (ConvertTo-BlackUInt32 $Profile.player.aim_offset))
    $aim = Read-PineU8 -Stream $Stream -Address $aimAddr -TimeoutMs $TimeoutMs
    if ($aim -ne 0 -and $aim -ne 1) { return New-BlackSkippedPlan 'bad_pointer' }
    if ($aim -eq 1) { return New-BlackSkippedPlan 'aiming' }

    $hipOff = ConvertTo-BlackUInt32 $Profile.player.hip_offset
    $altOff = ConvertTo-BlackUInt32 $Profile.player.alt_offset
    $hipAddr = [uint32]($player + $hipOff)
    $hip = Read-PineF32 -Stream $Stream -Address $hipAddr -TimeoutMs $TimeoutMs
    if ($hip -lt 5.0 -or $hip -gt 170.0) { return New-BlackSkippedPlan 'bad_pointer' }

    $ownerOff = ConvertTo-BlackUInt32 $Profile.camera.owner_camera_offset
    $backOff = ConvertTo-BlackUInt32 $Profile.camera.owner_backptr_offset

    [uint32]$fovPtr = 0
    [uint32]$cameraBase = 0
    $found = $false
    foreach ($camHex in $Profile.camera.bases) {
        [uint32]$cam = ConvertTo-PineAddress (ConvertTo-BlackUInt32 $camHex)
        [uint32]$pRaw = Read-PineU32 -Stream $Stream -Address ([uint32]($cam + $ownerOff)) -TimeoutMs $TimeoutMs
        [uint32]$p = ConvertTo-PineAddress $pRaw
        if ($p -lt $pMin -or $p -ge $pMax) { continue }
        [uint32]$back = ConvertTo-PineAddress (Read-PineU32 -Stream $Stream -Address ([uint32]($p + $backOff)) -TimeoutMs $TimeoutMs)
        [uint32]$again = ConvertTo-PineAddress (Read-PineU32 -Stream $Stream -Address ([uint32]($cam + $ownerOff)) -TimeoutMs $TimeoutMs)
        if ($back -eq $cam -and $again -eq $p) {
            $fovPtr = $p
            $cameraBase = $cam
            $found = $true
            break
        }
    }

    [uint32]$p700 = ConvertTo-PineAddress ([uint32]($player + $hipOff))
    [uint32]$p750 = ConvertTo-PineAddress ([uint32]($player + $altOff))
    [uint32]$literalAddr = ConvertTo-PineAddress (ConvertTo-BlackUInt32 ([string]$Profile.fov.literal_addr))

    $mode = 'player'
    $targets = New-Object System.Collections.Generic.List[uint32]
    $targets.Add($literalAddr)
    if ($found -and ($fovPtr -eq $p700 -or $fovPtr -eq $p750)) {
        $mode = 'camera'
        if (-not $targets.Contains($fovPtr)) { $targets.Add($fovPtr) }
    }
    else {
        if ($found) {
            $notes.Add('camera owner is not the player; writing player offsets only')
        }
        else {
            $notes.Add('camera chain not validated; using player global')
        }
    }
    if (-not $targets.Contains($p700)) { $targets.Add($p700) }
    if ($WriteAlt -and -not $targets.Contains($p750)) { $targets.Add($p750) }

    $snap = Get-BlackSnap -Vfov $Vfov -Vcoef (Get-BlackVcoef $Variant)
    $writes = New-Object System.Collections.Generic.List[object]
    $verify = New-Object System.Collections.Generic.List[uint32]
    foreach ($t in $targets) {
        $writes.Add([pscustomobject]@{ Address = [uint32]$t; Value = [uint32]$snap.SnappedBits })
        $verify.Add([uint32]$t)
    }

    return [pscustomobject]@{
        Mode = $mode
        Reason = ''
        PlayerPtr = [uint32]$player
        FovPtr = $(if ($found) { [uint32]$fovPtr } else { $null })
        CameraBase = $(if ($found) { [uint32]$cameraBase } else { $null })
        CurrentBase = [double]$hip
        Aiming = $false
        Bits = [uint32]$snap.SnappedBits
        UsedBase = [double]$snap.UsedBase
        UsedV = [double]$snap.UsedV
        Writes = $writes.ToArray()
        Verify = $verify.ToArray()
        Notes = $notes.ToArray()
    }
}

# ---------------------------------------------------------------------------
# Result objects + formatting (exact catalog in ARCHITECTURE 9)
# ---------------------------------------------------------------------------
function New-BlackApplyResult {
    param(
        [string]$Code,
        [string]$Mode,
        [string]$PnachPath = $null,
        [double]$UsedV = 0,
        [double]$UsedBase = 0,
        [double]$Horizontal = 0,
        [string]$Id = $null,
        [string]$Crc = $null,
        [uint32]$Address = 0,
        [uint32]$Wrote = 0,
        [uint32]$Got = 0,
        [string]$Path = $null,
        [string]$Reason = $null,
        [string]$Backup = $null,
        [double]$Min = 0,
        [double]$Max = 0,
        [string]$State = $null,
        [string]$PineDetail = $null,
        [double]$N = 0,
        [bool]$RequiresRestart = $false,
        [bool]$GroupRenamed = $false
    )
    return [pscustomobject]@{
        Code = $Code
        Mode = $Mode
        PnachPath = $PnachPath
        UsedV = $UsedV
        UsedBase = $UsedBase
        Horizontal = $Horizontal
        Id = $Id
        Crc = $Crc
        Address = $Address
        Wrote = $Wrote
        Got = $Got
        Path = $Path
        Reason = $Reason
        Backup = $Backup
        Min = $Min
        Max = $Max
        State = $State
        PineDetail = $PineDetail
        N = $N
        RequiresRestart = $RequiresRestart
        GroupRenamed = $GroupRenamed
    }
}

function Format-BlackResult {
    param($Result)
    $inv = $script:BlackInv
    $deg = $script:BlackDeg
    $approx = $script:BlackApprox
    $dot = $script:BlackDot
    $arrow = $script:BlackArrow
    $code = $Result.Code

    switch ($code) {
        'OK_LIVE' {
            $usedV = ([double]$Result.UsedV).ToString('0.00', $inv)
            $usedB = ([double]$Result.UsedBase).ToString('0.00', $inv)
            $hVal = ([double]$Result.Horizontal).ToString('0.00', $inv)
            $detail = 'FOV ' + $usedV + $deg + ' vertical (base ' + $usedB + $deg + ') ' + $dot + ' horizontal ' + $approx + ' ' + $hVal + $deg + ' ' + $dot + ' pnach: ' + $Result.PnachPath + ' The same FOV is saved for the next boot.'
            if ($Result.RequiresRestart) {
                $detail = $detail + ' Restart the game once to activate the zero-flicker live FOV bridge.'
            }
            return [pscustomobject]@{ Code = $code; Mode = 'live+pnach'; Title = 'Applied live and updated the patch file.'; Detail = $detail }
        }
        'OK_LIVE_PAUSED' {
            $usedV = ([double]$Result.UsedV).ToString('0.00', $inv)
            $usedB = ([double]$Result.UsedBase).ToString('0.00', $inv)
            $hVal = ([double]$Result.Horizontal).ToString('0.00', $inv)
            $detail = 'FOV ' + $usedV + $deg + ' vertical (base ' + $usedB + $deg + ') ' + $dot + ' horizontal ' + $approx + ' ' + $hVal + $deg + ' ' + $dot + ' pnach: ' + $Result.PnachPath + ' The same FOV is saved for the next boot.'
            $detail = $detail + ' PCSX2 is paused; the change is visible when you resume.'
            if ($Result.RequiresRestart) {
                $detail = $detail + ' Restart the game once to activate the zero-flicker live FOV bridge.'
            }
            return [pscustomobject]@{ Code = $code; Mode = 'live+pnach'; Title = 'Applied live and updated the patch file.'; Detail = $detail }
        }
        'OK_PNACH_NO_PCSX2' {
            return [pscustomobject]@{ Code = $code; Mode = 'pnach-only'; Title = 'Updated the patch file only.'; Detail = 'PCSX2 is not running. The FOV applies the next time the game starts.' }
        }
        'OK_PNACH_PINE_OFF' {
            $detail = 'PINE is disabled, so FOV cannot be changed while playing. Enable it in PCSX2: Settings ' + $arrow + ' Advanced ' + $arrow + ' Enable PINE, then fully restart PCSX2.'
            return [pscustomobject]@{ Code = $code; Mode = 'pnach-only'; Title = 'Updated the patch file only.'; Detail = $detail }
        }
        'OK_PNACH_NOT_LISTENING' {
            return [pscustomobject]@{ Code = $code; Mode = 'pnach-only'; Title = 'Updated the patch file only.'; Detail = 'PINE is enabled in the config but is not listening. PCSX2 must be fully restarted (or the game reloaded) after enabling it.' }
        }
        'OK_PNACH_NO_VM' {
            return [pscustomobject]@{ Code = $code; Mode = 'pnach-only'; Title = 'Updated the patch file only.'; Detail = 'PCSX2 is running but no game is loaded.' }
        }
        'OK_PNACH_WRONG_GAME' {
            $gid = [string]$Result.Id
            if ([string]::IsNullOrEmpty($gid)) { $gid = '?' }
            $crc = [string]$Result.Crc
            if ([string]::IsNullOrEmpty($crc)) { $crc = '?' }
            $detail = ('Running game: {0} / CRC {1}. Expected BLACK (Japan) SLPM-66354 / B3A9F9ED.' -f $gid, $crc)
            return [pscustomobject]@{ Code = $code; Mode = 'pnach-only'; Title = 'Updated the patch file. No game memory was touched.'; Detail = $detail }
        }
        'OK_PNACH_AIMING' {
            return [pscustomobject]@{ Code = $code; Mode = 'pnach-only'; Title = 'Patch file updated. Live FOV was skipped while aiming.'; Detail = 'The game owns the zoom while you aim down sights. Release ADS and press Apply again for a live change.' }
        }
        'OK_PNACH_BAD_POINTER' {
            return [pscustomobject]@{ Code = $code; Mode = 'pnach-only'; Title = 'Patch file updated. Live FOV was skipped.'; Detail = 'The player/camera pointer is not ready (menu, cutscene, or still loading). Try again in gameplay.' }
        }
        'OK_PNACH_UNKNOWN' {
            $detail = [string]$Result.PineDetail
            return [pscustomobject]@{ Code = $code; Mode = 'pnach-only'; Title = 'Patch file updated. Live apply was unavailable.'; Detail = $detail }
        }
        'PARTIAL_LIVE_FAILED' {
            $detail = ('Address 0x{0:X8}: wrote 0x{1:X8}, read back 0x{2:X8}. The new FOV applies after a game restart.' -f $Result.Address, $Result.Wrote, $Result.Got)
            return [pscustomobject]@{ Code = $code; Mode = 'partial'; Title = 'Patch file updated, but the live write could not be verified.'; Detail = $detail }
        }
        'ERR_PNACH_WRITE' {
            $detail = ('Could not write {0}: {1}' -f $Result.Path, $Result.Reason)
            return [pscustomobject]@{ Code = $code; Mode = 'error'; Title = 'Nothing was changed.'; Detail = $detail }
        }
        'ERR_PNACH_VERIFY' {
            $bak = [string]$Result.Backup
            if ([string]::IsNullOrEmpty($bak)) { $bak = '(none)' }
            $detail = ('A backup is at {0}. Rebuild the patch from the tool.' -f $bak)
            return [pscustomobject]@{ Code = $code; Mode = 'error'; Title = 'The patch file was written but failed verification.'; Detail = $detail }
        }
        'ERR_NO_PATCHES_DIR' {
            return [pscustomobject]@{ Code = $code; Mode = 'error'; Title = 'Nothing was changed.'; Detail = "PCSX2's patches folder was not found. Set patches_dir in tools/config.ini." }
        }
        'ERR_NO_PATCH' {
            return [pscustomobject]@{ Code = $code; Mode = 'error'; Title = 'Nothing was changed.'; Detail = "No installed BLACK (Japan) patch was found. Copy the matching pnach into PCSX2's patches folder, then reopen the tool." }
        }
        'ERR_NO_GROUP' {
            $detail = ('{0} has no "Ultrawide 21:9" group to update. Use "Rebuild patch" to create one (a backup will be made).' -f $Result.Path)
            return [pscustomobject]@{ Code = $code; Mode = 'error'; Title = 'Nothing was changed.'; Detail = $detail }
        }
        'ERR_FOREIGN_FILE' {
            $detail = ('{0} exists but is not one of our patches. Back it up or rename it, then use "Rebuild patch".' -f $Result.Path)
            return [pscustomobject]@{ Code = $code; Mode = 'error'; Title = 'Nothing was changed.'; Detail = $detail }
        }
        'ERR_BAD_FOV' {
            $minText = ([double]$Result.Min).ToString('0.#', $inv)
            $maxText = ([double]$Result.Max).ToString('0.#', $inv)
            $detail = ('Enter a vertical FOV between {0} and {1} degrees.' -f $minText, $maxText)
            return [pscustomobject]@{ Code = $code; Mode = 'error'; Title = 'Invalid FOV.'; Detail = $detail }
        }
        'ERR_TIMEOUT' {
            $nText = ([double]$Result.N).ToString('0.0', $inv)
            $detail = ('PINE did not respond within {0}s. The patch file was {1}. Close other PINE tools and retry.' -f $nText, $Result.State)
            return [pscustomobject]@{ Code = $code; Mode = 'error'; Title = 'The emulator did not answer in time.'; Detail = $detail }
        }
        default {
            return [pscustomobject]@{ Code = $code; Mode = 'error'; Title = 'Nothing was changed.'; Detail = ('An unexpected condition occurred: {0}' -f $code) }
        }
    }
}

function Format-BlackBadge {
    param($Detect)
    $deg = $script:BlackDeg
    $dot = $script:BlackDot
    $emdash = $script:BlackEmDash
    $inv = $script:BlackInv
    $state = [string]$Detect.PineState

    # DetectInfo marks live-capable games as RUNNING/PAUSED (and may refine to
    # AIMING/POINTER). Mirror appcore.badge_text exactly.
    if ($state -in @('RUNNING', 'PAUSED', 'AIMING', 'POINTER')) {
        if ($Detect.Aiming -eq $true -or $state -eq 'AIMING') {
            return ('Live: aiming {0} live apply paused' -f $emdash)
        }
        if ($null -ne $Detect.LiveBase) {
            $bText = ([double]$Detect.LiveBase).ToString('0.0', $inv)
            $vText = ([double]$Detect.LiveV).ToString('0.00', $inv)
            $suffix = ''
            if ($state -eq 'PAUSED') { $suffix = ' (paused)' }
            return ('Live: ready {0} BLACK JP {1} base {2} ({3}{4}){5}' -f $emdash, $dot, $bText, $vText, $deg, $suffix)
        }
        return ('Live: pointer not ready {0} start gameplay' -f $emdash)
    }

    switch ($state) {
        'NO_PCSX2' { return ('Live: PCSX2 not running {0} patch-only mode' -f $emdash) }
        'PINE_OFF' { return ('Live: PINE is off {0} patch-only mode (enable + restart)' -f $emdash) }
        'NOT_LISTENING' { return ('Live: PINE enabled, not listening {0} restart PCSX2' -f $emdash) }
        'SHUTDOWN' { return ('Live: no game loaded {0} patch-only mode' -f $emdash) }
        'WRONG_GAME' {
            $gid = [string]$Detect.GameId
            if ([string]::IsNullOrEmpty($gid)) { $gid = '?' }
            $crc = [string]$Detect.Crc
            if ([string]::IsNullOrEmpty($crc)) { $crc = '?' }
            return ('Live: wrong game ({0} / {1}) {2} patch-only mode' -f $gid, $crc, $emdash)
        }
        'PERMISSION' { return ('Live: cannot reach the PCSX2 sandbox {0} patch-only mode' -f $emdash) }
        'PROTOCOL' { return ('Live: PINE error {0} patch-only mode' -f $emdash) }
        'MULTI' { return ('Live: multiple PCSX2 instances {0} patch-only mode' -f $emdash) }
        default { return ('Live: unknown {0} patch-only mode' -f $emdash) }
    }
}

# ---------------------------------------------------------------------------
# Detection (never writes, never raises for unreachable PINE)
# ---------------------------------------------------------------------------
function Get-BlackPnachOnlyCode {
    param([string]$State)
    switch ($State) {
        'NO_PCSX2' { return 'OK_PNACH_NO_PCSX2' }
        'PINE_OFF' { return 'OK_PNACH_PINE_OFF' }
        'NOT_LISTENING' { return 'OK_PNACH_NOT_LISTENING' }
        'SHUTDOWN' { return 'OK_PNACH_NO_VM' }
        'WRONG_GAME' { return 'OK_PNACH_WRONG_GAME' }
        default { return 'OK_PNACH_UNKNOWN' }
    }
}

function Get-BlackDetect {
    param($Context, [int]$TimeoutMs = 0)
    if ($TimeoutMs -le 0) { $TimeoutMs = [int]$Context.TimeoutMs }
    $profile = $Context.Profile
    $pine = $Context.Pine
    $notes = New-Object System.Collections.Generic.List[string]

    $depVariant = $null
    $depW = $null
    $depH = $null
    if ($Context.Deployed -and (Test-Path -LiteralPath $Context.Deployed -PathType Leaf)) {
        $dep = Get-BlackPnachFov -Path $Context.Deployed -Profile $profile
        if ($dep) { $depVariant = $dep.Variant; $depW = $dep.Width; $depH = $dep.Height }
    }

    $state = [ordered]@{
        Platform = 'windows'
        PineState = ''
        PineDetail = ''
        Status = $null
        GameId = $null
        Crc = $null
        Title = $null
        LiveBase = $null
        LiveV = $null
        Aiming = $null
        PatchesDir = $Context.PatchesDir
        DeployedPnach = $Context.Deployed
        DeployedVariant = $depVariant
        DeployedWidth = $depW
        DeployedHeight = $depH
        LiveCapable = $false
        Notes = $notes.ToArray()
    }

    $client = $null
    $stream = $null
    $connected = $false
    try {
        $client = ConvertTo-PineTcpClient -HostName $Context.PineHost -Port ([int]$pine.Slot) -TimeoutMs $TimeoutMs
        $connected = $true
        $stream = $client.GetStream()
        $status = Get-PineStatus -Stream $stream -TimeoutMs $TimeoutMs
        $state.Status = [int]$status

        if ($status -eq 2) {
            $state.PineState = 'SHUTDOWN'
            $state.PineDetail = 'PCSX2 is running but no game is loaded.'
        }
        else {
            $uuid = ''
            $gid = ''
            try { $uuid = Get-PineString -Stream $stream -Op ([byte]0x0D) -TimeoutMs $TimeoutMs } catch { $notes.Add('UUID read failed: ' + $_.Exception.Message) }
            try { $gid = Get-PineString -Stream $stream -Op ([byte]0x0C) -TimeoutMs $TimeoutMs } catch { $notes.Add('ID read failed: ' + $_.Exception.Message) }
            try { $state.Title = Get-PineString -Stream $stream -Op ([byte]0x0B) -TimeoutMs $TimeoutMs } catch { }
            $state.Crc = $uuid
            $state.GameId = $gid

            if ((Get-BlackNormCrc $uuid) -ne (Get-BlackNormCrc $profile.crc) -or
                (Get-BlackNormSerial $gid) -ne (Get-BlackNormSerial $profile.serial)) {
                $state.PineState = 'WRONG_GAME'
                $state.PineDetail = ('Running game: {0} / CRC {1}.' -f $gid, $uuid)
            }
            else {
                $state.LiveCapable = $true
                if ($status -eq 1) { $state.PineState = 'PAUSED' } else { $state.PineState = 'RUNNING' }

                $pMin = ConvertTo-BlackUInt32 $profile.validation.pointer_range[0]
                $pMax = ConvertTo-BlackUInt32 $profile.validation.pointer_range[1]
                try {
                    $playerRaw = Read-PineU32 -Stream $stream -Address (ConvertTo-BlackUInt32 $profile.player.global) -TimeoutMs $TimeoutMs
                    [uint32]$player = ConvertTo-PineAddress $playerRaw
                    if ($player -ge $pMin -and $player -lt $pMax) {
                        $aim = Read-PineU8 -Stream $stream -Address ([uint32]($player + (ConvertTo-BlackUInt32 $profile.player.aim_offset))) -TimeoutMs $TimeoutMs
                        $state.Aiming = ($aim -eq 1)
                        if ($aim -eq 1) {
                            $state.PineState = 'AIMING'
                        }
                        elseif ($aim -eq 0) {
                            $hip = Read-PineF32 -Stream $stream -Address ([uint32]($player + (ConvertTo-BlackUInt32 $profile.player.hip_offset))) -TimeoutMs $TimeoutMs
                            if ($hip -ge 5.0 -and $hip -le 170.0) {
                                $state.LiveBase = [double]$hip
                                $variantForMath = $depVariant
                                if ([string]::IsNullOrEmpty($variantForMath)) { $variantForMath = 'A' }
                                $state.LiveV = [double](Get-BlackVfovFromBase $hip (Get-BlackVcoef $variantForMath))
                            }
                            else {
                                $state.PineState = 'POINTER'
                            }
                        }
                        else {
                            $state.PineState = 'POINTER'
                        }
                    }
                    else {
                        $notes.Add('player pointer not ready')
                        $state.PineState = 'POINTER'
                    }
                }
                catch {
                    $notes.Add('live pointer read failed: ' + $_.Exception.Message)
                    $state.PineState = 'POINTER'
                }
            }
        }
    }
    catch {
        $msg = $_.Exception.Message
        $notes.Add('PINE: ' + $msg)
        if ($connected) {
            $state.PineState = 'PROTOCOL'
            $state.PineDetail = ('PINE protocol error: {0}' -f $msg)
        }
        elseif ($pine.Source -ne 'none') {
            if ($pine.Enabled -eq $false) {
                $state.PineState = 'PINE_OFF'
                $state.PineDetail = 'PINE is disabled in PCSX2.ini.'
            }
            elseif ($pine.Enabled -eq $true) {
                $state.PineState = 'NOT_LISTENING'
                $state.PineDetail = 'PINE is enabled but is not listening.'
            }
            else {
                $state.PineState = 'NO_PCSX2'
                $state.PineDetail = 'PCSX2 is not running.'
            }
        }
        else {
            $state.PineState = 'NO_PCSX2'
            $state.PineDetail = 'PCSX2 is not running.'
        }
    }
    finally {
        if ($stream) { try { $stream.Dispose() } catch { } }
        if ($client) { try { $client.Close() } catch { } }
    }

    $state.Notes = $notes.ToArray()
    $obj = [pscustomobject]$state
    $obj | Add-Member -NotePropertyName Badge -NotePropertyValue (Format-BlackBadge -Detect $obj)
    return $obj
}

# ---------------------------------------------------------------------------
# Apply (pnach first, then live)
# ---------------------------------------------------------------------------
function Invoke-BlackApply {
    param(
        $Context,
        [double]$Vfov,
        [string]$Variant = '',
        [int]$Width = 0,
        [int]$Height = 0,
        [switch]$Rebuild,
        [switch]$FovOnly,
        [switch]$NoLive,
        [double]$DeadlineSeconds = 5
    )
    $profile = $Context.Profile
    $cfg = $Context.Config

    if (-not $Context.PatchesDir) {
        return New-BlackApplyResult -Code 'ERR_NO_PATCHES_DIR' -Mode 'error'
    }

    $fovOnly = [bool]$FovOnly
    if ($fovOnly) {
        $installed = Get-BlackInstalledPatch -Context $Context
        if ($installed.Status -eq 'missing') {
            return New-BlackApplyResult -Code 'ERR_NO_PATCH' -Mode 'error'
        }
        if ($installed.Status -eq 'foreign') {
            return New-BlackApplyResult -Code 'ERR_FOREIGN_FILE' -Mode 'error' -Path $installed.Path
        }
        if ($installed.Status -eq 'no_group') {
            return New-BlackApplyResult -Code 'ERR_NO_GROUP' -Mode 'error' -Path $installed.Path
        }
        $resW = [int]$installed.Width
        $resH = [int]$installed.Height
        $resVariant = [string]$installed.Variant
    }
    else {
        # Resolve the target resolution/variant from the request first, then the
        # deployed file, then config.
        $depW = 0; $depH = 0; $depVariant = ''
        if ($Context.Deployed -and (Test-Path -LiteralPath $Context.Deployed -PathType Leaf)) {
            $dep = Get-BlackPnachFov -Path $Context.Deployed -Profile $profile
            if ($dep) { $depW = $dep.Width; $depH = $dep.Height; $depVariant = $dep.Variant }
        }

        $resW = $Width
        $resH = $Height
        if ($resW -le 0) { if ($depW -gt 0) { $resW = $depW } else { $resW = $cfg.Width } }
        if ($resH -le 0) { if ($depH -gt 0) { $resH = $depH } else { $resH = $cfg.Height } }

        $resVariant = $Variant
        if ([string]::IsNullOrEmpty($resVariant)) {
            if ($depVariant -and $depVariant -ne 'unknown') { $resVariant = $depVariant }
            else { $resVariant = $cfg.Variant }
        }
        if ($resVariant -notin @('A', 'B', 'community')) { $resVariant = 'A' }
    }

    # Validate FOV (UI 30..100; hard 5..170).
    $uiMin = [double]$profile.fov.ui_min_v
    $uiMax = [double]$profile.fov.ui_max_v
    $hardMin = [double]$profile.validation.fov_degrees_range[0]
    $hardMax = [double]$profile.validation.fov_degrees_range[1]
    if ($Vfov -lt $uiMin -or $Vfov -gt $uiMax -or $Vfov -lt $hardMin -or $Vfov -gt $hardMax) {
        return New-BlackApplyResult -Code 'ERR_BAD_FOV' -Mode 'error' -Min $uiMin -Max $uiMax
    }

    $vcoef = Get-BlackVcoef $resVariant
    $aspectUsed = Get-BlackAspectUsed $resW $resH $resVariant
    $snap = Get-BlackSnap -Vfov $Vfov -Vcoef $vcoef
    $horizontal = Get-BlackHfov $snap.UsedV $aspectUsed

    # 1) Write the pnach and read it back BEFORE any memory access.
    if ($fovOnly) {
        # In-place edit only: no variant/size/rebuild, so data words and the
        # group header stay byte-identical.
        $upd = Update-BlackPnach -Profile $profile -Path $Context.Deployed -Vfov $Vfov
    }
    else {
        $upd = Update-BlackPnach -Profile $profile -Path $Context.Deployed -Vfov $Vfov -Variant $resVariant -Width $resW -Height $resH -Rebuild:$Rebuild
    }
    if ($upd.Code -ne 'OK') {
        return New-BlackApplyResult -Code $upd.Code -Mode 'error' -Path $Context.Deployed -Reason $upd.Message -Backup $upd.Backup
    }

    $groupRenamed = $false
    foreach ($warningText in @($upd.Warnings)) {
        if ([string]$warningText -match 'group_renamed') { $groupRenamed = $true; break }
    }

    $baseResult = @{
        PnachPath = $Context.Deployed
        UsedV = [double]$snap.UsedV
        UsedBase = [double]$snap.UsedBase
        Horizontal = [double]$horizontal
        RequiresRestart = $true
        GroupRenamed = [bool]$groupRenamed
    }

    if ($NoLive -or (-not $cfg.LiveEnabled)) {
        # Mirror appcore.apply: probe read-only, then report whether live was
        # disabled (game ready) or the actual pnach-only reason.
        $noLiveTimeout = [int][math]::Min(1200, ($DeadlineSeconds * 1000))
        if ($noLiveTimeout -lt 200) { $noLiveTimeout = 200 }
        $det = Get-BlackDetect -Context $Context -TimeoutMs $noLiveTimeout
        if ($det.PineState -in @('RUNNING', 'PAUSED', 'AIMING', 'POINTER')) {
            return New-BlackApplyResult -Code 'OK_PNACH_UNKNOWN' -Mode 'pnach-only' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -PineDetail 'Live FOV is disabled.' -RequiresRestart $baseResult.RequiresRestart -GroupRenamed $baseResult.GroupRenamed
        }
        $noLiveCode = Get-BlackPnachOnlyCode $det.PineState
        return New-BlackApplyResult -Code $noLiveCode -Mode 'pnach-only' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -Id $det.GameId -Crc $det.Crc -PineDetail $det.PineDetail -RequiresRestart $baseResult.RequiresRestart -GroupRenamed $baseResult.GroupRenamed
    }

    $deadlineMs = [int]($DeadlineSeconds * 1000)
    $script:BlackDeadlineUtc = [DateTime]::UtcNow.AddSeconds($DeadlineSeconds)
    $client = $null
    $stream = $null
    try {
        try {
            $client = ConvertTo-PineTcpClient -HostName $Context.PineHost -Port ([int]$Context.Pine.Slot) -TimeoutMs ([math]::Min($deadlineMs, 1200))
        }
        catch {
            if ($Context.Pine.Source -ne 'none') {
                if ($Context.Pine.Enabled -eq $false) {
                    return New-BlackApplyResult -Code 'OK_PNACH_PINE_OFF' -Mode 'pnach-only' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -RequiresRestart $baseResult.RequiresRestart -GroupRenamed $baseResult.GroupRenamed
                }
                if ($Context.Pine.Enabled -eq $true) {
                    return New-BlackApplyResult -Code 'OK_PNACH_NOT_LISTENING' -Mode 'pnach-only' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -RequiresRestart $baseResult.RequiresRestart -GroupRenamed $baseResult.GroupRenamed
                }
            }
            return New-BlackApplyResult -Code 'OK_PNACH_NO_PCSX2' -Mode 'pnach-only' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -RequiresRestart $baseResult.RequiresRestart -GroupRenamed $baseResult.GroupRenamed
        }

        $stream = $client.GetStream()
        $status = Get-PineStatus -Stream $stream
        if ($status -eq 2) {
            return New-BlackApplyResult -Code 'OK_PNACH_NO_VM' -Mode 'pnach-only' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -RequiresRestart $baseResult.RequiresRestart -GroupRenamed $baseResult.GroupRenamed
        }

        $uuid = ''
        $gid = ''
        try { $uuid = Get-PineString -Stream $stream -Op ([byte]0x0D) } catch { }
        try { $gid = Get-PineString -Stream $stream -Op ([byte]0x0C) } catch { }

        if ((Get-BlackNormCrc $uuid) -ne (Get-BlackNormCrc $profile.crc) -or
            (Get-BlackNormSerial $gid) -ne (Get-BlackNormSerial $profile.serial)) {
            return New-BlackApplyResult -Code 'OK_PNACH_WRONG_GAME' -Mode 'pnach-only' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -Id $gid -Crc $uuid -RequiresRestart $baseResult.RequiresRestart -GroupRenamed $baseResult.GroupRenamed
        }

        $plan = Get-BlackLivePlan -Stream $stream -Profile $profile -Vfov $Vfov -Variant $resVariant -WriteAlt $cfg.WriteAlt
        if ($plan.Mode -eq 'skipped') {
            $code = 'OK_PNACH_BAD_POINTER'
            if ($plan.Reason -eq 'aiming') { $code = 'OK_PNACH_AIMING' }
            return New-BlackApplyResult -Code $code -Mode 'pnach-only' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -RequiresRestart $baseResult.RequiresRestart -GroupRenamed $baseResult.GroupRenamed
        }

        $bridgeActive = Test-BlackFovBridgeActive -Stream $stream -Profile $profile
        $writeFailed = $false
        try {
            Write-PineU32Batch -Stream $stream -Writes $plan.Writes
        }
        catch {
            $writeFailed = $true
        }

        [uint32[]]$readBack = Read-PineU32Batch -Stream $stream -Addresses $plan.Verify
        $mismatch = $false
        $badAddr = [uint32]0
        $badGot = [uint32]0
        for ($i = 0; $i -lt $plan.Verify.Count; $i++) {
            if ($readBack[$i] -ne $plan.Bits) {
                $mismatch = $true
                $badAddr = $plan.Verify[$i]
                $badGot = $readBack[$i]
                break
            }
        }

        if ($mismatch -or $writeFailed) {
            return New-BlackApplyResult -Code 'PARTIAL_LIVE_FAILED' -Mode 'partial' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -Address $badAddr -Wrote $plan.Bits -Got $badGot -RequiresRestart $baseResult.RequiresRestart -GroupRenamed $baseResult.GroupRenamed
        }

        $liveCode = 'OK_LIVE'
        if ($status -eq 1) { $liveCode = 'OK_LIVE_PAUSED' }
        return New-BlackApplyResult -Code $liveCode -Mode 'live+pnach' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -RequiresRestart (-not $bridgeActive) -GroupRenamed $baseResult.GroupRenamed
    }
    catch {
        $msg = $_.Exception.Message
        if ($msg -match '(?i)timed out|timeout|deadline|connection closed') {
            return New-BlackApplyResult -Code 'ERR_TIMEOUT' -Mode 'error' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -State 'updated' -N $DeadlineSeconds -RequiresRestart $baseResult.RequiresRestart -GroupRenamed $baseResult.GroupRenamed
        }
        return New-BlackApplyResult -Code 'OK_PNACH_UNKNOWN' -Mode 'pnach-only' -PnachPath $baseResult.PnachPath -UsedV $baseResult.UsedV -UsedBase $baseResult.UsedBase -Horizontal $baseResult.Horizontal -PineDetail ('Live apply failed after the patch file was updated: ' + $msg) -RequiresRestart $baseResult.RequiresRestart -GroupRenamed $baseResult.GroupRenamed
    }
    finally {
        $script:BlackDeadlineUtc = $null
        if ($stream) { try { $stream.Dispose() } catch { } }
        if ($client) { try { $client.Close() } catch { } }
    }
}
