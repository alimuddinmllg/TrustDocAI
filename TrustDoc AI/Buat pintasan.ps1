$ErrorActionPreference = 'Stop'
$folder = $PSScriptRoot
$target = Join-Path $folder 'TrustDoc AI.cmd'
$icon = Join-Path $folder 'TrustDoc AI.ico'
if (!(Test-Path -LiteralPath $target) -or !(Test-Path -LiteralPath $icon)) {
    throw 'Launcher atau ikon TrustDoc AI tidak ditemukan.'
}
$shortcutPath = Join-Path $folder 'TrustDoc AI.lnk'
if (Test-Path -LiteralPath $shortcutPath) {
    throw 'Pintasan sudah ada. Hapus atau pindahkan pintasan lama jika ingin membuat ulang.'
}
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $target
$shortcut.WorkingDirectory = $folder
$shortcut.IconLocation = "$icon,0"
$shortcut.Description = 'Buka TrustDoc AI'
$shortcut.Save()
Write-Output "Pintasan dibuat di $shortcutPath"
