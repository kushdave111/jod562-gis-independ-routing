$l = Get-Content -Raw 'src/jod562_gis_backend/static/default_styles/light.json' | ConvertFrom-Json
$bg = ($l.layers | Where-Object { $_.id -eq 'background' }).paint.'background-color'
$localCasing = ($l.layers | Where-Object { $_.id -eq 'roads-local-casing' }).paint.'line-color'
$expCore = ($l.layers | Where-Object { $_.id -eq 'roads-expressway-core' }).paint.'line-color'
$expCasing = ($l.layers | Where-Object { $_.id -eq 'roads-expressway-casing' }).paint.'line-color'
$expSpacing = ($l.layers | Where-Object { $_.id -eq 'roads-label-expressway' }).layout.'symbol-spacing'

Write-Host "LIGHT STYLE VERIFICATION:"
Write-Host "  Background:          $bg (Expected: #FAF8F5)"
Write-Host "  Local Road Casing:   $localCasing (Expected: #787C82)"
Write-Host "  Expressway Core:     $expCore (Expected: #E6DEC9)"
Write-Host "  Expressway Casing:   $expCasing (Expected: #B8AC94)"
Write-Host "  Expressway Spacing:  $expSpacing (Expected: 300)"

$d = Get-Content -Raw 'src/jod562_gis_backend/static/default_styles/dark.json' | ConvertFrom-Json
$dExpCore = ($d.layers | Where-Object { $_.id -eq 'roads-expressway-core' }).paint.'line-color'
$dExpCasing = ($d.layers | Where-Object { $_.id -eq 'roads-expressway-casing' }).paint.'line-color'
$dExpSpacing = ($d.layers | Where-Object { $_.id -eq 'roads-label-expressway' }).layout.'symbol-spacing'

Write-Host "`nDARK STYLE VERIFICATION:"
Write-Host "  Expressway Core:     $dExpCore (Expected: #9C927F)"
Write-Host "  Expressway Casing:   $dExpCasing (Expected: #544D42)"
Write-Host "  Expressway Spacing:  $dExpSpacing (Expected: 300)"
