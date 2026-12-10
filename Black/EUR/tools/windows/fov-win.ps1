# tools/windows/fov-win.ps1 - BLACK (Europe) 21:9 + live FOV (PowerShell 5.1 + WinForms)
#
# Zero install: Windows PowerShell 5.1 and .NET Framework 4.x only.
#
#   fov-win.bat                     -> one-shot dialog (auto-detect live vs pnach)
#   powershell -File fov-win.ps1 -Diagnose
#   powershell -File fov-win.ps1 -NoLive -ApplyFromConfig
#
# The public dialog is FOV-only: it detects the installed pnach, shows its
# resolution/method, and edits only the live FOV and the pnach FOV. Changing the
# resolution or method means replacing the pnach.
#
# All pnach/PINE logic lives in common.ps1; this file is UI + CLI only.

param(
    [switch]$Diagnose,
    [switch]$NoLive,
    [switch]$ApplyFromConfig,
    [double]$Apply = -1,
    [string]$Config = ''
)

$script:BlackDotSourced = ($MyInvocation.InvocationName -eq '.')

. ([System.IO.Path]::Combine($PSScriptRoot, 'common.ps1'))

$script:BlackActiveForm = $null
$script:BlackUi = $null

# ---------------------------------------------------------------------------
# Diagnostics (console)
# ---------------------------------------------------------------------------
function Show-BlackDiagnose {
    param($Context, $Detect)
    Write-Host 'BLACK (Europe) 21:9 + live FOV - diagnose'
    Write-Host ('  platform      : ' + $Detect.Platform)
    Write-Host ('  profile       : ' + $Context.Profile.game + ' ' + $Context.Profile.serial + ' / ' + $Context.Profile.crc)
    if ($Context.Pine) {
        Write-Host ('  PINE slot     : ' + $Context.Pine.Slot + '  source: ' + $Context.Pine.Source)
        Write-Host ('  PINE ini      : ' + $Context.Pine.IniPath)
    }
    Write-Host ('  PINE state    : ' + $Detect.PineState)
    Write-Host ('  PINE detail   : ' + $Detect.PineDetail)
    Write-Host ('  status        : ' + $Detect.Status)
    Write-Host ('  game id / crc : ' + $Detect.GameId + ' / ' + $Detect.Crc)
    Write-Host ('  title         : ' + $Detect.Title)
    Write-Host ('  live base / V : ' + $Detect.LiveBase + ' / ' + $Detect.LiveV)
    Write-Host ('  patches dir   : ' + $Detect.PatchesDir)
    Write-Host ('  deployed      : ' + $Detect.DeployedPnach)
    Write-Host ('  variant / res : ' + $Detect.DeployedVariant + ' / ' + $Detect.DeployedWidth + 'x' + $Detect.DeployedHeight)
    Write-Host ('  badge         : ' + $Detect.Badge)
    foreach ($n in $Detect.Notes) { Write-Host ('  note          : ' + $n) }
}

# ---------------------------------------------------------------------------
# Headless apply (console)
# ---------------------------------------------------------------------------
function Invoke-BlackHeadlessApply {
    param([double]$Vfov, [switch]$NoLive, [string]$ConfigPath)
    $ctx = Get-BlackContext -ConfigPath $ConfigPath
    $res = Invoke-BlackApply -Context $ctx -Vfov $Vfov -NoLive:$NoLive -DeadlineSeconds 5
    $fmt = Format-BlackResult -Result $res
    Write-Host $fmt.Title
    Write-Host $fmt.Detail
    Write-Host ('[' + $fmt.Code + ' / ' + $fmt.Mode + ']')
    if ($fmt.Mode -eq 'error') { return 1 }
    return 0
}

# ---------------------------------------------------------------------------
# UI helpers (all state kept in $script:BlackUi so event handlers are robust)
# ---------------------------------------------------------------------------
function Update-BlackFovLabels {
    $ui = $script:BlackUi
    if ($null -eq $ui) { return }
    $text = $ui.FovBox.Text.Trim()
    $value = 0.0
    $parsed = [double]::TryParse($text, [System.Globalization.NumberStyles]::Float, $script:BlackInv, [ref]$value)
    if (-not $parsed) {
        $ui.HorizontalLabel.Text = 'Enter a number (30-100).'
        $ui.BaseLabel.Text = ''
        $ui.UsedLabel.Text = ''
        $ui.ApplyButton.Enabled = $false
        return
    }
    $minV = [double]$ui.Profile.fov.ui_min_v
    $maxV = [double]$ui.Profile.fov.ui_max_v
    if ($value -lt $minV -or $value -gt $maxV) {
        $ui.HorizontalLabel.Text = ('Out of range (' + $minV.ToString('0.#', $script:BlackInv) + '-' + $maxV.ToString('0.#', $script:BlackInv) + ').')
        $ui.BaseLabel.Text = ''
        $ui.UsedLabel.Text = ''
        $ui.ApplyButton.Enabled = $false
        return
    }

    $variant = [string]$ui.PatchVariant
    if ($ui.PatchStatus -ne 'ok' -or [string]::IsNullOrEmpty($variant)) {
        $variant = [string]$ui.InitialVariant
    }
    if ($variant -notin @('A', 'B', 'community')) { $variant = 'A' }

    $w = [int]$ui.PatchWidth
    $h = [int]$ui.PatchHeight
    if ($ui.PatchStatus -ne 'ok' -or $w -le 0 -or $h -le 0) {
        $w = [int]$ui.InitialWidth
        $h = [int]$ui.InitialHeight
    }
    if ($w -le 0) { $w = 3440 }
    if ($h -le 0) { $h = 1440 }

    $vcoef = Get-BlackVcoef $variant
    $aspect = Get-BlackAspectUsed $w $h $variant
    $snap = Get-BlackSnap -Vfov $value -Vcoef $vcoef
    $hval = Get-BlackHfov $snap.UsedV $aspect
    $deg = $script:BlackDeg
    $ui.HorizontalLabel.Text = ('Horizontal ' + $script:BlackApprox + ' ' + $hval.ToString('0.00', $script:BlackInv) + $deg)
    $ui.BaseLabel.Text = ('Base ' + $snap.UsedBase.ToString('0.00', $script:BlackInv) + $deg + '  (requested ' + $value.ToString('0.00', $script:BlackInv) + $deg + ')')
    $ui.UsedLabel.Text = ('Used vertical ' + $snap.UsedV.ToString('0.00', $script:BlackInv) + $deg + '  (lui snap)')
    $ui.ApplyButton.Enabled = ($ui.PatchStatus -eq 'ok' -and -not $ui.Applying)
}

function Update-BlackPatchUi {
    $ui = $script:BlackUi
    if ($null -eq $ui) { return }
    $info = Get-BlackInstalledPatch -Context $ui.Context
    $ui.PatchStatus = [string]$info.Status
    $ui.PatchDir = [string]$info.PatchesDir
    $line = ''
    $hint = ''
    if ($info.Status -eq 'ok') {
        $line = ('Patch: ' + [int]$info.Width + 'x' + [int]$info.Height + ' ' + $script:BlackDot + ' method ' + [string]$info.Variant)
        $ui.PatchWidth = [int]$info.Width
        $ui.PatchHeight = [int]$info.Height
        $ui.PatchVariant = [string]$info.Variant
    }
    elseif ($info.Status -eq 'foreign') {
        $line = 'Patch: not a BLACK (Europe) patch'
        $hint = 'Replace it with the matching project pnach; nothing was changed.'
        $ui.PatchWidth = 0; $ui.PatchHeight = 0; $ui.PatchVariant = ''
    }
    elseif ($info.Status -eq 'no_group') {
        $line = 'Patch: patch is incomplete'
        $hint = 'Reinstall the matching pnach (it must contain an Ultrawide 21:9 group and gsaspectratio).'
        $ui.PatchWidth = 0; $ui.PatchHeight = 0; $ui.PatchVariant = ''
    }
    else {
        $line = 'Patch: not installed'
        if ([string]::IsNullOrEmpty([string]$info.PatchesDir)) {
            $hint = "PCSX2's patches folder was not found. See README for its location."
        }
        else {
            $hint = "Copy the matching pnach into PCSX2's patches folder, then reopen the tool."
        }
        $ui.PatchWidth = 0; $ui.PatchHeight = 0; $ui.PatchVariant = ''
    }
    $ui.PatchLine.Text = $line
    $ui.PatchHint.Text = $hint
    $ui.PatchHint.Visible = (-not [string]::IsNullOrEmpty($hint))
    Update-BlackFovLabels
    Set-BlackFormSize
}

function Set-BlackFormSize {
    $ui = $script:BlackUi
    if ($null -eq $ui) { return }
    $form = $ui.Form
    if ($null -eq $form) { return }
    try { $form.PerformLayout() } catch { }
    try { [System.Windows.Forms.Application]::DoEvents() } catch { }
    if ($null -eq $ui.RootTable) { return }

    $screen = [System.Windows.Forms.Screen]::FromControl($form)
    $work = $screen.WorkingArea
    $marginX = 32
    $marginY = 40
    $maxW = [Math]::Max(320, $work.Width - (2 * $marginX))
    $maxH = [Math]::Max(240, $work.Height - (2 * $marginY))

    $pref = $ui.RootTable.GetPreferredSize((New-Object System.Drawing.Size(0, 0)))
    if ([int]$pref.Height -gt $maxH) {
        $excess = [int]$pref.Height - $maxH
        foreach ($box in @($ui.DetailsBox, $ui.ResultDetail)) {
            if ($excess -le 0) { break }
            if ($null -ne $box -and $box.Visible -and $box.Height -gt 80) {
                $cut = [Math]::Min($excess, $box.Height - 80)
                if ($cut -gt 0) {
                    $box.Height = $box.Height - $cut
                    $excess = $excess - $cut
                    try { $form.PerformLayout() } catch { }
                }
            }
        }
        $pref = $ui.RootTable.GetPreferredSize((New-Object System.Drawing.Size(0, 0)))
    }

    $w = [Math]::Min([Math]::Max([int]$pref.Width, 420), $maxW)
    $h = [Math]::Min([Math]::Max([int]$pref.Height, 260), $maxH)
    $form.ClientSize = New-Object System.Drawing.Size($w, $h)
    $x = [Math]::Max(0, $work.X + [int](($work.Width - $w) / 2))
    $y = [Math]::Max(0, $work.Y + [int](($work.Height - $h) / 2))
    $form.Location = New-Object System.Drawing.Point($x, $y)
}

function Show-BlackUiResult {
    param($Formatted, $Result)
    $ui = $script:BlackUi
    if ($null -eq $ui) { return }
    $ui.InputPanel.Visible = $false
    $ui.ApplyingLabel.Visible = $false
    $ui.ResultPanel.Visible = $true
    $ui.ResultPanel.BringToFront()

    $title = [string]$Formatted.Title
    $detail = [string]$Formatted.Detail
    switch ([string]$Formatted.Code) {
        'ERR_NO_PATCH' { $detail = "Copy the matching pnach into PCSX2's patches folder, then reopen the tool." }
        'ERR_NO_PATCHES_DIR' { $detail = "PCSX2's patches folder was not found. See README for its location." }
        'ERR_FOREIGN_FILE' { $detail = 'Replace it with the matching project pnach; nothing was changed.' }
        'ERR_NO_GROUP' { $detail = 'Reinstall the matching pnach (it must contain an Ultrawide 21:9 group and gsaspectratio).' }
    }
    $ui.ResultTitle.Text = $title
    $ui.ResultDetail.Text = $detail

    $icon = [System.Windows.Forms.MessageBoxIcon]::Information
    if ($Formatted.Mode -eq 'error') { $icon = [System.Windows.Forms.MessageBoxIcon]::Error }
    elseif ($Formatted.Mode -eq 'partial') { $icon = [System.Windows.Forms.MessageBoxIcon]::Warning }
    try {
        if ($Formatted.Mode -eq 'error') { $ui.ResultTitle.ForeColor = [System.Drawing.Color]::FromArgb(176, 0, 32) }
        elseif ($Formatted.Mode -eq 'partial') { $ui.ResultTitle.ForeColor = [System.Drawing.Color]::FromArgb(150, 100, 0) }
        else { $ui.ResultTitle.ForeColor = [System.Drawing.Color]::FromArgb(0, 110, 40) }
    }
    catch { }

    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add('code        : ' + $Formatted.Code)
    $lines.Add('mode        : ' + $Formatted.Mode)
    if ($null -ne $Result.PnachPath) { $lines.Add('pnach       : ' + $Result.PnachPath) }
    if ($Result.UsedV) { $lines.Add('used V/base : ' + ([double]$Result.UsedV).ToString('0.00', $script:BlackInv) + ' / ' + ([double]$Result.UsedBase).ToString('0.00', $script:BlackInv)) }
    if ($null -ne $Result.Address -and $Result.Address -ne 0) {
        $lines.Add(('live write  : 0x{0:X8} <- 0x{1:X8} (read 0x{2:X8})' -f $Result.Address, $Result.Wrote, $Result.Got))
    }
    $lines.Add('restart     : ' + $Result.RequiresRestart)
    $lines.Add('group rename: ' + $Result.GroupRenamed)
    if ($Result.Backup) { $lines.Add('backup      : ' + $Result.Backup) }
    if ($Formatted.Code -eq 'PARTIAL_LIVE_FAILED') {
        $lines.Add('The new FOV will apply after a game restart (the pnach was already written).')
    }
    if ($Result.GroupRenamed) {
        $lines.Add('Restart the game; re-enable the new group name in the patch list.')
    }
    $ui.DetailsText = ($lines -join "`r`n")
    $ui.DetailsBox.Text = $ui.DetailsText
    $ui.DetailsBox.Visible = $false
    $ui.DetailsVisible = $false
    $ui.DetailsButton.Text = 'Details'
    $ui.Applying = $false
    $ui.Form.AcceptButton = $ui.OkButton
    Set-BlackFormSize
    $ui.OkButton.Focus() | Out-Null
}

function Start-BlackUiApply {
    $ui = $script:BlackUi
    if ($null -eq $ui) { return }

    $text = $ui.FovBox.Text.Trim()
    $value = 0.0
    $parsed = [double]::TryParse($text, [System.Globalization.NumberStyles]::Float, $script:BlackInv, [ref]$value)
    $minV = [double]$ui.Profile.fov.ui_min_v
    $maxV = [double]$ui.Profile.fov.ui_max_v
    if (-not $parsed -or $value -lt $minV -or $value -gt $maxV) {
        [System.Windows.Forms.MessageBox]::Show(
            ('Enter a vertical FOV between ' + $minV.ToString('0.#', $script:BlackInv) + ' and ' + $maxV.ToString('0.#', $script:BlackInv) + ' degrees.'),
            'Invalid FOV',
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Error) | Out-Null
        return
    }

    # Re-check the installed patch immediately before calling the core.
    Update-BlackPatchUi
    if ($ui.PatchStatus -ne 'ok') {
        $code = 'ERR_NO_PATCH'
        if ($ui.PatchStatus -eq 'foreign') { $code = 'ERR_FOREIGN_FILE' }
        elseif ($ui.PatchStatus -eq 'no_group') { $code = 'ERR_NO_GROUP' }
        elseif ([string]::IsNullOrEmpty([string]$ui.PatchDir)) { $code = 'ERR_NO_PATCHES_DIR' }
        $res = New-BlackApplyResult -Code $code -Mode 'error' -Path $ui.PatchLine.Text
        $fmt = Format-BlackResult -Result $res
        Show-BlackUiResult -Formatted $fmt -Result $res
        return
    }

    $ui.Applying = $true
    $ui.InputPanel.Enabled = $false
    $ui.ApplyButton.Enabled = $false
    $ui.CancelButton.Enabled = $false
    $ui.ApplyingLabel.Visible = $true
    $ui.ApplyingLabel.BringToFront()
    $ui.Form.Refresh()
    [System.Windows.Forms.Application]::DoEvents()

    try {
        $res = Invoke-BlackApply -Context $ui.Context -Vfov $value -FovOnly -NoLive:$ui.NoLive -DeadlineSeconds 5
    }
    catch {
        $res = New-BlackApplyResult -Code 'ERR_TIMEOUT' -Mode 'error' -State 'not written' -N 5 -Reason $_.Exception.Message
    }
    $fmt = Format-BlackResult -Result $res
    Show-BlackUiResult -Formatted $fmt -Result $res
    $ui.InputPanel.Enabled = $true
    $ui.CancelButton.Enabled = $true
}

# ---------------------------------------------------------------------------
# The dialog
# ---------------------------------------------------------------------------
function Show-BlackFovDialog {
    param([string]$ConfigPath = '', [switch]$NoLiveDialog)

    if ($null -ne $script:BlackActiveForm) {
        try {
            $script:BlackActiveForm.TopMost = $true
            $script:BlackActiveForm.Activate()
            $script:BlackActiveForm.BringToFront()
        }
        catch { }
        return
    }

    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing

    $ctx = Get-BlackContext -ConfigPath $ConfigPath
    $profile = $ctx.Profile
    $inv = $script:BlackInv

    # Prefill: deployed pnach -> config -> default.
    $deployedFov = $null
    if ($ctx.Deployed -and (Test-Path -LiteralPath $ctx.Deployed -PathType Leaf)) {
        $deployedFov = Get-BlackPnachFov -Path $ctx.Deployed -Profile $profile
    }
    $startV = [double]$ctx.Config.Fov
    $startW = [int]$ctx.Config.Width
    $startH = [int]$ctx.Config.Height
    $startVariant = [string]$ctx.Config.Variant
    if ($deployedFov) {
        $startV = [double]$deployedFov.UsedV
        $startW = [int]$deployedFov.Width
        $startH = [int]$deployedFov.Height
        $startVariant = [string]$deployedFov.Variant
        if ($startVariant -eq 'unknown') { $startVariant = 'A' }
    }
    if ($startV -lt [double]$profile.fov.ui_min_v -or $startV -gt [double]$profile.fov.ui_max_v) {
        $startV = 55.41
    }

    $form = New-Object System.Windows.Forms.Form
    $form.Text = 'BLACK (Europe) ' + $script:BlackEmDash + ' FOV'
    $form.FormBorderStyle = [System.Windows.Forms.FormBorderStyle]::FixedDialog
    $form.StartPosition = [System.Windows.Forms.FormStartPosition]::CenterScreen
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $form.MinimumSize = New-Object System.Drawing.Size(480, 320)
    $form.TopMost = $true
    $form.ShowInTaskbar = $true
    $form.AutoScaleMode = [System.Windows.Forms.AutoScaleMode]::Dpi

    $root = New-Object System.Windows.Forms.TableLayoutPanel
    $root.Dock = [System.Windows.Forms.DockStyle]::Fill
    $root.AutoSize = $true
    $root.AutoSizeMode = [System.Windows.Forms.AutoSizeMode]::GrowAndShrink
    $root.ColumnCount = 1
    $root.RowCount = 1
    $root.Padding = New-Object System.Windows.Forms.Padding(14)
    $form.Controls.Add($root)

    # --- input panel ---
    $inputPanel = New-Object System.Windows.Forms.TableLayoutPanel
    $inputPanel.Dock = [System.Windows.Forms.DockStyle]::Fill
    $inputPanel.AutoSize = $true
    $inputPanel.AutoSizeMode = [System.Windows.Forms.AutoSizeMode]::GrowAndShrink
    $inputPanel.ColumnCount = 2
    $inputPanel.RowCount = 9
    $inputPanel.ColumnStyles.Add((New-Object System.Windows.Forms.ColumnStyle -ArgumentList @([System.Windows.Forms.SizeType]::AutoSize)))
    $inputPanel.ColumnStyles.Add((New-Object System.Windows.Forms.ColumnStyle -ArgumentList @([System.Windows.Forms.SizeType]::Percent, 100)))
    $root.Controls.Add($inputPanel, 0, 0)

    $header = New-Object System.Windows.Forms.Label
    $header.Text = 'BLACK (Europe) 21:9 + live FOV'
    $header.Font = New-Object System.Drawing.Font('Segoe UI', 11, [System.Drawing.FontStyle]::Bold)
    $header.AutoSize = $true
    $inputPanel.Controls.Add($header, 0, 0)
    $inputPanel.SetColumnSpan($header, 2)

    $fovLabel = New-Object System.Windows.Forms.Label
    $fovLabel.Text = 'Vertical FOV (30-100):'
    $fovLabel.AutoSize = $true
    $inputPanel.Controls.Add($fovLabel, 0, 1)

    $fovBox = New-Object System.Windows.Forms.TextBox
    $fovBox.Text = $startV.ToString('0.##', $inv)
    $fovBox.Width = 100
    $fovBox.Anchor = [System.Windows.Forms.AnchorStyles]::Left
    $inputPanel.Controls.Add($fovBox, 1, 1)

    $horizontalLabel = New-Object System.Windows.Forms.Label
    $horizontalLabel.AutoSize = $true
    $inputPanel.Controls.Add($horizontalLabel, 0, 2)
    $inputPanel.SetColumnSpan($horizontalLabel, 2)

    $baseLabel = New-Object System.Windows.Forms.Label
    $baseLabel.AutoSize = $true
    $inputPanel.Controls.Add($baseLabel, 0, 3)
    $inputPanel.SetColumnSpan($baseLabel, 2)

    $usedLabel = New-Object System.Windows.Forms.Label
    $usedLabel.AutoSize = $true
    $inputPanel.Controls.Add($usedLabel, 0, 4)
    $inputPanel.SetColumnSpan($usedLabel, 2)

    $badge = New-Object System.Windows.Forms.Label
    $badge.Text = 'Checking PCSX2...'
    $badge.AutoSize = $false
    $badge.BorderStyle = [System.Windows.Forms.BorderStyle]::FixedSingle
    $badge.TextAlign = [System.Drawing.ContentAlignment]::MiddleLeft
    $badge.Height = 26
    $badge.Dock = [System.Windows.Forms.DockStyle]::Fill
    $inputPanel.Controls.Add($badge, 0, 5)
    $inputPanel.SetColumnSpan($badge, 2)

    $patchLine = New-Object System.Windows.Forms.Label
    $patchLine.AutoSize = $true
    $patchLine.Font = New-Object System.Drawing.Font('Segoe UI', 9, [System.Drawing.FontStyle]::Bold)
    $inputPanel.Controls.Add($patchLine, 0, 6)
    $inputPanel.SetColumnSpan($patchLine, 2)

    $patchHint = New-Object System.Windows.Forms.Label
    $patchHint.AutoSize = $true
    $patchHint.MaximumSize = New-Object System.Drawing.Size(480, 0)
    $patchHint.ForeColor = [System.Drawing.Color]::FromArgb(176, 0, 32)
    $patchHint.Visible = $false
    $inputPanel.Controls.Add($patchHint, 0, 7)
    $inputPanel.SetColumnSpan($patchHint, 2)

    $inputButtons = New-Object System.Windows.Forms.FlowLayoutPanel
    $inputButtons.FlowDirection = [System.Windows.Forms.FlowDirection]::RightToLeft
    $inputButtons.AutoSize = $true
    $inputButtons.WrapContents = $false
    $inputButtons.Dock = [System.Windows.Forms.DockStyle]::Fill
    $inputPanel.Controls.Add($inputButtons, 0, 8)
    $inputPanel.SetColumnSpan($inputButtons, 2)

    $applyButton = New-Object System.Windows.Forms.Button
    $applyButton.Text = 'Apply'
    $applyButton.Width = 88
    $inputButtons.Controls.Add($applyButton)

    $cancelButton = New-Object System.Windows.Forms.Button
    $cancelButton.Text = 'Cancel'
    $cancelButton.Width = 88
    $cancelButton.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
    $inputButtons.Controls.Add($cancelButton)

    # --- result panel ---
    $resultPanel = New-Object System.Windows.Forms.TableLayoutPanel
    $resultPanel.Dock = [System.Windows.Forms.DockStyle]::Fill
    $resultPanel.AutoSize = $true
    $resultPanel.AutoSizeMode = [System.Windows.Forms.AutoSizeMode]::GrowAndShrink
    $resultPanel.ColumnCount = 1
    $resultPanel.RowCount = 5
    $resultPanel.Visible = $false
    $root.Controls.Add($resultPanel, 0, 0)

    $resultTitle = New-Object System.Windows.Forms.Label
    $resultTitle.Font = New-Object System.Drawing.Font('Segoe UI', 10, [System.Drawing.FontStyle]::Bold)
    $resultTitle.AutoSize = $true
    $resultTitle.MaximumSize = New-Object System.Drawing.Size(500, 0)
    $resultPanel.Controls.Add($resultTitle, 0, 0)

    $resultDetail = New-Object System.Windows.Forms.TextBox
    $resultDetail.Multiline = $true
    $resultDetail.ReadOnly = $true
    $resultDetail.ScrollBars = [System.Windows.Forms.ScrollBars]::Vertical
    $resultDetail.Width = 480
    $resultDetail.Height = 120
    $resultDetail.Anchor = [System.Windows.Forms.AnchorStyles]::Left -bor [System.Windows.Forms.AnchorStyles]::Right
    $resultPanel.Controls.Add($resultDetail, 0, 1)

    $detailsButtons = New-Object System.Windows.Forms.FlowLayoutPanel
    $detailsButtons.FlowDirection = [System.Windows.Forms.FlowDirection]::LeftToRight
    $detailsButtons.AutoSize = $true
    $detailsButtons.WrapContents = $false
    $detailsButtons.Dock = [System.Windows.Forms.DockStyle]::Fill
    $resultPanel.Controls.Add($detailsButtons, 0, 2)

    $detailsButton = New-Object System.Windows.Forms.Button
    $detailsButton.Text = 'Details'
    $detailsButton.Width = 88
    $detailsButtons.Controls.Add($detailsButton)

    $detailsBox = New-Object System.Windows.Forms.TextBox
    $detailsBox.Multiline = $true
    $detailsBox.ReadOnly = $true
    $detailsBox.ScrollBars = [System.Windows.Forms.ScrollBars]::Vertical
    $detailsBox.Width = 480
    $detailsBox.Height = 140
    $detailsBox.Anchor = [System.Windows.Forms.AnchorStyles]::Left -bor [System.Windows.Forms.AnchorStyles]::Right
    $detailsBox.Visible = $false
    $resultPanel.Controls.Add($detailsBox, 0, 3)

    $okButtons = New-Object System.Windows.Forms.FlowLayoutPanel
    $okButtons.FlowDirection = [System.Windows.Forms.FlowDirection]::RightToLeft
    $okButtons.AutoSize = $true
    $okButtons.WrapContents = $false
    $okButtons.Dock = [System.Windows.Forms.DockStyle]::Fill
    $resultPanel.Controls.Add($okButtons, 0, 4)

    $okButton = New-Object System.Windows.Forms.Button
    $okButton.Text = 'OK'
    $okButton.Width = 88
    $okButtons.Controls.Add($okButton)

    # --- applying overlay (does not participate in preferred size) ---
    $applyingLabel = New-Object System.Windows.Forms.Label
    $applyingLabel.Text = 'Applying...'
    $applyingLabel.Dock = [System.Windows.Forms.DockStyle]::Fill
    $applyingLabel.TextAlign = [System.Drawing.ContentAlignment]::MiddleCenter
    $applyingLabel.Font = New-Object System.Drawing.Font('Segoe UI', 14, [System.Drawing.FontStyle]::Bold)
    $applyingLabel.Visible = $false
    $form.Controls.Add($applyingLabel)
    $applyingLabel.BringToFront()

    # --- UI state bag ---
    $ui = [pscustomobject]@{
        Form = $form
        RootTable = $root
        Context = $ctx
        Profile = $profile
        NoLive = [bool]$NoLiveDialog
        InputPanel = $inputPanel
        ApplyingLabel = $applyingLabel
        ResultPanel = $resultPanel
        ResultTitle = $resultTitle
        ResultDetail = $resultDetail
        DetailsBox = $detailsBox
        DetailsButton = $detailsButton
        DetailsText = ''
        DetailsVisible = $false
        FovBox = $fovBox
        HorizontalLabel = $horizontalLabel
        BaseLabel = $baseLabel
        UsedLabel = $usedLabel
        ApplyButton = $applyButton
        CancelButton = $cancelButton
        OkButton = $okButton
        Badge = $badge
        PatchLine = $patchLine
        PatchHint = $patchHint
        PatchStatus = ''
        PatchDir = ''
        PatchWidth = [int]$startW
        PatchHeight = [int]$startH
        PatchVariant = [string]$startVariant
        InitialWidth = [int]$startW
        InitialHeight = [int]$startH
        InitialVariant = [string]$startVariant
        Applying = $false
    }
    $script:BlackUi = $ui
    $script:BlackActiveForm = $form

    # --- wire events (all state via $script:BlackUi so handlers stay valid) ---
    $fovBox.Add_TextChanged({ Update-BlackFovLabels })
    $applyButton.Add_Click({ Start-BlackUiApply })
    $cancelButton.Add_Click({ $script:BlackUi.Form.Close() })
    $okButton.Add_Click({ $script:BlackUi.Form.Close() })
    $detailsButton.Add_Click({
            $script:BlackUi.DetailsBox.Visible = -not $script:BlackUi.DetailsBox.Visible
            if ($script:BlackUi.DetailsBox.Visible) {
                $script:BlackUi.DetailsBox.Text = $script:BlackUi.DetailsText
                $script:BlackUi.DetailsButton.Text = 'Details <<'
            }
            else {
                $script:BlackUi.DetailsButton.Text = 'Details'
            }
            Set-BlackFormSize
        })

    $form.Add_Shown({
            Update-BlackPatchUi
            $script:BlackUi.Form.Refresh()
            [System.Windows.Forms.Application]::DoEvents()
            try {
                $d = Get-BlackDetect -Context $script:BlackUi.Context -TimeoutMs 1500
                $script:BlackUi.Badge.Text = $d.Badge
            }
            catch {
                $script:BlackUi.Badge.Text = 'Live: detection failed - patch-only mode'
            }
            # Catch a file replaced while the dialog was opening.
            Update-BlackPatchUi
            $script:BlackUi.Form.Refresh()
            [System.Windows.Forms.Application]::DoEvents()
        })

    $form.Add_FormClosed({
            $script:BlackActiveForm = $null
            $script:BlackUi = $null
        })

    $form.AcceptButton = $applyButton
    $form.CancelButton = $cancelButton

    Update-BlackPatchUi
    Update-BlackFovLabels
    Set-BlackFormSize
    $form.TopMost = $true
    $form.Activate() | Out-Null
    $form.BringToFront()

    $null = $form.ShowDialog()
    $form.Dispose()
    $script:BlackActiveForm = $null
    $script:BlackUi = $null
}

# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------
if ($Diagnose) {
    $ctx = Get-BlackContext -ConfigPath $Config
    $detect = Get-BlackDetect -Context $ctx -TimeoutMs 1500
    Show-BlackDiagnose -Context $ctx -Detect $detect
    if ($script:BlackDotSourced) { return }
    exit 0
}

if ($ApplyFromConfig -or $Apply -ge 0) {
    $vfov = $Apply
    if ($vfov -lt 0) {
        $cfg = Get-BlackConfig -Path $Config
        $vfov = [double]$cfg.Fov
    }
    $code = Invoke-BlackHeadlessApply -Vfov $vfov -NoLive:$NoLive -ConfigPath $Config
    if ($script:BlackDotSourced) { return }
    exit $code
}

Show-BlackFovDialog -ConfigPath $Config -NoLiveDialog:$NoLive
if ($script:BlackDotSourced) { return }
exit 0
