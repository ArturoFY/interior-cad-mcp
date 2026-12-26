<#
.SYNOPSIS
    Installs Interior CAD MCP on Windows 11:
      1. Creates .venv and installs Python dependencies (mcp, google-genai, ezdxf, pywin32)
      2. Copies the Ruby bridge plugin into SketchUp 2025 Plugins folder
      3. Registers `interior-cad-mcp` inside %USERPROFILE%\.gemini\config\mcp_config.json

.EXAMPLE
    .\scripts\install-windows.ps1 -GeminiApiKey "TU_API_KEY"
    .\scripts\install-windows.ps1 -GeminiApiKey "TU_API_KEY" -LibraryDir "D:\Libreria_SKP" -OutputDir "D:\InteriorCAD_Outputs"
#>
[CmdletBinding()]
param(
    [string]$SketchUpVersion = "2025",
    [string]$GeminiApiKey = "",
    [string]$GeminiModel = "gemini-nano-banana-3",
    [string]$LibraryDir = "",
    [string]$OutputDir = "",
    [string]$CadTemplatePath = "",
    [string]$PortalUrl = "",
    [string]$PortalPublishToken = ""
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$PluginSrcFile = Join-Path $RepoRoot "sketchup_plugin\su_mcp_bridge.rb"
$PluginSrcDir = Join-Path $RepoRoot "sketchup_plugin\su_mcp_bridge"
$SketchUpPlugins = Join-Path $env:APPDATA "SketchUp\SketchUp $SketchUpVersion\SketchUp\Plugins"
$DefaultLibDir = Join-Path $RepoRoot "assets\skp_library"
$FinalLibDir = if (-not [string]::IsNullOrWhiteSpace($LibraryDir)) { $LibraryDir } else { $DefaultLibDir }
$FinalOutputDir = if (-not [string]::IsNullOrWhiteSpace($OutputDir)) { $OutputDir } else { Join-Path $RepoRoot "outputs" }
$McpConfigDir = Join-Path $HOME ".gemini\config"
$McpConfigPath = Join-Path $McpConfigDir "mcp_config.json"

Write-Host "=== 1/3 Installing Python environment (.venv) ===" -ForegroundColor Cyan
if (-not (Test-Path $VenvPython)) {
    python -m venv $VenvDir
}
& $VenvPython -m pip install --upgrade pip | Out-Null
& $VenvPython -m pip install -e $RepoRoot

Write-Host "`n=== 2/3 Installing SketchUp $SketchUpVersion Ruby Bridge ===" -ForegroundColor Cyan
if (-not (Test-Path $SketchUpPlugins)) {
    New-Item -ItemType Directory -Path $SketchUpPlugins -Force | Out-Null
    Write-Host "  Created SketchUp Plugins folder: $SketchUpPlugins"
}
Copy-Item -Path $PluginSrcFile -Destination (Join-Path $SketchUpPlugins "su_mcp_bridge.rb") -Force
$DestPluginDir = Join-Path $SketchUpPlugins "su_mcp_bridge"
if (Test-Path $DestPluginDir) {
    Remove-Item -Path $DestPluginDir -Recurse -Force
}
Copy-Item -Path $PluginSrcDir -Destination $DestPluginDir -Recurse -Force
Write-Host "  Installed Ruby plugin to $SketchUpPlugins"

# Ensure SKP library category folders and output folder exist
$categories = @("banos", "camas", "cocina", "decoracion", "iluminacion", "mesas", "puertas_ventanas", "sillas", "sofas")
foreach ($cat in $categories) {
    $catPath = Join-Path $FinalLibDir $cat
    if (-not (Test-Path $catPath)) {
        New-Item -ItemType Directory -Path $catPath -Force | Out-Null
    }
}
if (-not (Test-Path $FinalOutputDir)) {
    New-Item -ItemType Directory -Path $FinalOutputDir -Force | Out-Null
}

Write-Host "`n=== 3/3 Registering MCP server in Antigravity ===" -ForegroundColor Cyan
if (-not (Test-Path $McpConfigDir)) {
    New-Item -ItemType Directory -Path $McpConfigDir -Force | Out-Null
}

$cfg = $null
if (Test-Path $McpConfigPath) {
    $raw = Get-Content -Path $McpConfigPath -Raw -ErrorAction SilentlyContinue
    if (-not [string]::IsNullOrWhiteSpace($raw)) {
        $cfg = $raw | ConvertFrom-Json
    }
}
if ($null -eq $cfg) {
    $cfg = [PSCustomObject]@{}
}

$hasServersProp = $cfg.PSObject.Properties.Name -contains "mcpServers"
if (-not $hasServersProp) {
    $cfg | Add-Member -NotePropertyName "mcpServers" -NotePropertyValue ([PSCustomObject]@{})
} elseif ($null -eq $cfg.mcpServers) {
    $cfg.mcpServers = [PSCustomObject]@{}
}

$envObj = [ordered]@{
    SKETCHUP_HOST      = "127.0.0.1"
    SKETCHUP_PORT      = "9876"
    SKP_LIBRARY_DIR    = $FinalLibDir
    OUTPUT_DIR         = $FinalOutputDir
    GEMINI_IMAGE_MODEL = $GeminiModel
}
if (-not [string]::IsNullOrWhiteSpace($GeminiApiKey)) {
    $envObj["GEMINI_API_KEY"] = $GeminiApiKey
} else {
    $envObj["GEMINI_API_KEY"] = "<PEGA_TU_GEMINI_API_KEY_AQUI>"
}
if (-not [string]::IsNullOrWhiteSpace($CadTemplatePath)) {
    $envObj["CAD_TEMPLATE_PATH"] = $CadTemplatePath
}
if (-not [string]::IsNullOrWhiteSpace($PortalUrl)) {
    $envObj["PORTAL_URL"] = $PortalUrl.TrimEnd("/")
}
if (-not [string]::IsNullOrWhiteSpace($PortalPublishToken)) {
    $envObj["PORTAL_PUBLISH_TOKEN"] = $PortalPublishToken
}

$serverEntry = [ordered]@{
    command = $VenvPython
    args    = @("-m", "interior_cad_mcp.server")
    env     = $envObj
}

if ($cfg.mcpServers.PSObject.Properties.Name -contains "interior-cad-mcp") {
    $cfg.mcpServers."interior-cad-mcp" = $serverEntry
} else {
    $cfg.mcpServers | Add-Member -NotePropertyName "interior-cad-mcp" -NotePropertyValue $serverEntry
}

$jsonText = $cfg | ConvertTo-Json -Depth 10
$utf8NoBom = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($McpConfigPath, $jsonText + "`n", $utf8NoBom)
Write-Host "  Updated MCP config: $McpConfigPath"

Write-Host "`nDONE!" -ForegroundColor Green
Write-Host "  1. Open SketchUp $SketchUpVersion (the MCP Bridge auto-starts on 127.0.0.1:9876)."
Write-Host "     Verify via: Extensions > Interior CAD MCP Bridge > Status."
Write-Host "  2. SKP library folder ready at: $FinalLibDir"
Write-Host "  3. Outputs (renders & DXF) folder: $FinalOutputDir"
if ([string]::IsNullOrWhiteSpace($GeminiApiKey)) {
    Write-Host "  4. Add your Google AI Studio key in: $McpConfigPath" -ForegroundColor Yellow
}
Write-Host "  5. Restart Antigravity on your PC and ask it to run 'su_ping'!"
