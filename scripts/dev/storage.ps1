# Points this PowerShell process (and its children) at the development storage root. Dot-source it:
#     . .\scripts\dev\storage.ps1
# Only this process's variables change (they last until the shell closes): Windows TEMP/TMP, the user profile and OneDrive settings are not changed.
# Root: $env:IOAI_DEV_ROOT, else D:\InnovativeOfficeAI_Data if it was initialised, else nothing changes.
# Create a root once with:  .\.venv\Scripts\python.exe -I scripts\dev\dev_storage.py init <root>
$devRoot = $env:IOAI_DEV_ROOT
if (-not $devRoot) { $devRoot = 'D:\InnovativeOfficeAI_Data' }
if (-not [IO.Path]::IsPathRooted($devRoot)) { throw 'The development storage root must be an absolute path.' }
if (-not (Test-Path -LiteralPath (Join-Path $devRoot '.ioai-dev-root'))) {
    if ($env:IOAI_DEV_ROOT) { throw "IOAI_DEV_ROOT is not an initialised development storage root: $devRoot" }
    Write-Output 'development storage: not initialised, using system defaults'
    return
}
# A marker file alone proves nothing: any local account can create folders on a data drive. The root must also
# be owned by this user and private before temporary files, caches and build tools are pointed into it.
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
& (Join-Path $repo '.venv\Scripts\python.exe') -I (Join-Path $PSScriptRoot 'dev_storage.py') check $devRoot
if ($LASTEXITCODE -ne 0) { throw "Development storage root is not private to this user: $devRoot" }
$env:TEMP = Join-Path $devRoot 'temp'
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = Join-Path $devRoot 'cache\pip'
$env:UV_CACHE_DIR = Join-Path $devRoot 'cache\uv'
$env:npm_config_cache = Join-Path $devRoot 'cache\npm'
$env:PYINSTALLER_CONFIG_DIR = Join-Path $devRoot 'cache\pyinstaller'
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $devRoot 'cache\playwright'
$env:IOAI_DATA_DIR = Join-Path $devRoot 'runtime'
# One copy of the assistant model, shared by source runs and tests (scripts\dev\fetch_assistant.py).
$env:IOAI_ASSISTANT_DIR = Join-Path $devRoot 'models\assistant'
Write-Output "development storage: $devRoot"
