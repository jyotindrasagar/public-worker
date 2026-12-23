# Registers the worker module with Claude Code for every project (user scope).
# Safe to run again: it replaces the previous registration.
$ErrorActionPreference = "Stop"
$root   = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $root ".venv\Scripts\python.exe"
$server = Join-Path $root "run_server.py"

if (-not (Test-Path $python)) {
    Write-Host "Creating Python environment..."
    python -m venv (Join-Path $root ".venv")
    & $python -m pip install -q --disable-pip-version-check "mcp>=2.3,<3" httpx pyyaml
}

# 1. MCP server, available in every project
$ErrorActionPreference = "Continue"
cmd /c "claude mcp remove --scope user worker >nul 2>&1"   # fine if it wasn't registered yet
$ErrorActionPreference = "Stop"
claude mcp add --scope user worker -- $python $server
if ($LASTEXITCODE -ne 0) { throw "claude mcp add failed" }
Write-Host "MCP server 'worker' registered (user scope)."
$ErrorActionPreference = "Continue"
cmd /c "claude mcp remove --scope user studio >nul 2>&1"
$ErrorActionPreference = "Stop"
claude mcp add --scope user studio -- $python (Join-Path $root "run_connector.py")   # one connector for every creative app
if ($LASTEXITCODE -ne 0) { throw "claude mcp add studio failed" }
Write-Host "MCP server 'studio' registered (user scope)."

# Skills name this folder, so they work wherever the module was put
Push-Location $root; $learned = & $python -m worker_module.workspace learned; Pop-Location   # what the user teaches: never inside the module
function Copy-Skill($from, $to) { [IO.File]::WriteAllText($to, [IO.File]::ReadAllText($from).Replace("{{ROOT}}", $root).Replace("{{LEARNED}}", $learned)) }

# 2. Global skill (a pointer to PLAYBOOK.md, so the playbook stays the single source)
$skillDir = Join-Path $env:USERPROFILE ".claude\skills\worker-module"
New-Item -ItemType Directory -Force $skillDir | Out-Null
Copy-Skill (Join-Path $root "skill\SKILL.md") (Join-Path $skillDir "SKILL.md")
Write-Host "Skill 'worker-module' installed to $skillDir"
foreach ($s in @("effect-library", "working-notes")) {  # notes vault and effects library
    $d = Join-Path $env:USERPROFILE ".claude\skills\$s"
    New-Item -ItemType Directory -Force $d | Out-Null
    Copy-Skill (Join-Path $root "skill\$s\SKILL.md") (Join-Path $d "SKILL.md")
    Write-Host "Skill '$s' installed to $d"
}

# Your own notes, effects, styles and skill files. If your repository has a branch "learned", it is checked out there; else it starts from the
# templates. Never overwrites anything.
if ((Test-Path (Join-Path $root ".git")) -and -not (Test-Path $learned)) {
    if (git -C $root ls-remote --heads origin learned) { git -C $root fetch -q origin learned; git -C $root worktree add $learned learned }
}
$starter = Join-Path $root "templates\notes"; $vault = $learned
Get-ChildItem $starter -Recurse -File | ForEach-Object {
    $to = Join-Path $vault $_.FullName.Substring($starter.Length + 1)
    if (-not (Test-Path -LiteralPath $to)) { New-Item -ItemType Directory -Force (Split-Path $to) | Out-Null; Copy-Item -LiteralPath $_.FullName $to }
}

# 3. Key-leak protection for this repository's commits
if (Test-Path (Join-Path $root ".git")) {
    git -C $root config core.hooksPath ((Join-Path $root "githooks") -replace "\\", "/")   # full path, so plugin branches are checked too
    Write-Host "Pre-commit key scanner enabled."
}

# 4. App plugins, each from its own branch; heavy folders and your skill files linked to where they live
$ErrorActionPreference = "Continue"
Push-Location $root; & $python -m worker_module.plugins update; & $python -m worker_module.workspace link; Pop-Location

Write-Host "Done. Start a new Claude Code session to load the tools."
