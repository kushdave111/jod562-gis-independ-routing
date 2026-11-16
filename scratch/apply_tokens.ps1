$lightPath = "src/jod562_gis_backend/static/default_styles/light.json"
$lightJson = Get-Content -Raw -Encoding utf8 $lightPath | ConvertFrom-Json -Depth 100

function Set-Or-AddProperty($obj, [string]$name, $val) {
    if ($null -ne $obj.PSObject.Properties[$name]) {
        $obj.$name = $val
    } else {
        $obj | Add-Member -NotePropertyName $name -NotePropertyValue $val -Force
    }
}

foreach ($layer in $lightJson.layers) {
    if ($layer.id -eq "background") {
        Set-Or-AddProperty $layer.paint 'background-color' '#FAF8F5'
    }
    elseif ($layer.id -eq "roads-local-casing") {
        Set-Or-AddProperty $layer.paint 'line-color' '#787C82'
    }
    elseif ($layer.id -eq "roads-secondary-casing") {
        Set-Or-AddProperty $layer.paint 'line-color' '#6B7280'
    }
    elseif ($layer.id -eq "roads-expressway-casing") {
        Set-Or-AddProperty $layer.paint 'line-color' '#B8AC94'
    }
    elseif ($layer.id -eq "roads-expressway-core") {
        Set-Or-AddProperty $layer.paint 'line-color' '#E6DEC9'
    }
    elseif ($layer.id -eq "roads-label-expressway") {
        Set-Or-AddProperty $layer.layout 'symbol-spacing' 300
        Set-Or-AddProperty $layer.paint 'text-color' '#4A4237'
        Set-Or-AddProperty $layer.paint 'text-halo-color' '#FFFFFF'
        Set-Or-AddProperty $layer.paint 'text-halo-width' 2.0
        Set-Or-AddProperty $layer.paint 'text-halo-blur' 0.5
    }

    if ($layer.type -eq "symbol" -and $layer.paint) {
        if ($null -eq $layer.paint.PSObject.Properties['text-halo-color']) {
            Set-Or-AddProperty $layer.paint 'text-halo-color' '#FFFFFF'
        }
        if ($null -eq $layer.paint.PSObject.Properties['text-halo-width']) {
            Set-Or-AddProperty $layer.paint 'text-halo-width' 1.8
        }
        if ($null -eq $layer.paint.PSObject.Properties['text-halo-blur']) {
            Set-Or-AddProperty $layer.paint 'text-halo-blur' 0.5
        }
    }
}

$lightJson | ConvertTo-Json -Depth 100 | Set-Content -Encoding utf8 $lightPath
Write-Host "Updated light.json cleanly"

$darkPath = "src/jod562_gis_backend/static/default_styles/dark.json"
$darkJson = Get-Content -Raw -Encoding utf8 $darkPath | ConvertFrom-Json -Depth 100

foreach ($layer in $darkJson.layers) {
    if ($layer.id -eq "roads-expressway-casing") {
        Set-Or-AddProperty $layer.paint 'line-color' '#544D42'
    }
    elseif ($layer.id -eq "roads-expressway-core") {
        Set-Or-AddProperty $layer.paint 'line-color' '#9C927F'
    }
    elseif ($layer.id -eq "roads-label-expressway") {
        Set-Or-AddProperty $layer.layout 'symbol-spacing' 300
        Set-Or-AddProperty $layer.paint 'text-color' '#E2E8F0'
        Set-Or-AddProperty $layer.paint 'text-halo-color' '#1E293B'
        Set-Or-AddProperty $layer.paint 'text-halo-width' 2.0
        Set-Or-AddProperty $layer.paint 'text-halo-blur' 0.5
    }

    if ($layer.type -eq "symbol" -and $layer.paint) {
        if ($null -eq $layer.paint.PSObject.Properties['text-halo-color']) {
            Set-Or-AddProperty $layer.paint 'text-halo-color' '#0F172A'
        }
        if ($null -eq $layer.paint.PSObject.Properties['text-halo-width']) {
            Set-Or-AddProperty $layer.paint 'text-halo-width' 1.8
        }
        if ($null -eq $layer.paint.PSObject.Properties['text-halo-blur']) {
            Set-Or-AddProperty $layer.paint 'text-halo-blur' 0.5
        }
    }
}

$darkJson | ConvertTo-Json -Depth 100 | Set-Content -Encoding utf8 $darkPath
Write-Host "Updated dark.json cleanly"
