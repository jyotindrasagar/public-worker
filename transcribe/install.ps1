# Local transcriber: environments, models, and the 'transcribe' MCP server. Safe to run again.
#   .venv        transcribe.cpp 0.6.0 (CUDA 12) + MCP server        quick + accurate text
#   .venv-align  WhisperX + PyTorch (CUDA)                           word timing, own process
# Models go to the Hugging Face cache (~/.cache/huggingface), never into this repo.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$ver  = "0.6.0"
$py   = Join-Path $here ".venv\Scripts\python.exe"
$pyA  = Join-Path $here ".venv-align\Scripts\python.exe"
$mcpV = & (Join-Path $here "..\.venv\Scripts\python.exe") -c "from importlib.metadata import version as v; print(v('mcp'))"

# With a work folder set (config/workspace.local.yaml), models and the timing engine live there; these places are only links to it.
Push-Location (Split-Path $here); & (Join-Path $here "..\.venv\Scripts\python.exe") -m worker_module.workspace link; Pop-Location
if (-not (Test-Path $py)) { python -m venv (Join-Path $here ".venv") }
$wheels = Join-Path $env:TEMP "transcribe-cpp-wheels"; New-Item -ItemType Directory -Force $wheels | Out-Null
$base = "https://github.com/handy-computer/transcribe.cpp/releases/download/v$ver"
foreach ($w in "transcribe_cpp-$ver-py3-none-any.whl", "transcribe_cpp_native_cu12-$ver-py3-none-win_amd64.whl") {
    if (-not (Test-Path "$wheels\$w")) { curl.exe -sSL -o "$wheels\$w" "$base/$w" }
}
& $py -m pip install -q --disable-pip-version-check "$wheels\transcribe_cpp-$ver-py3-none-any.whl" `
    "$wheels\transcribe_cpp_native_cu12-$ver-py3-none-win_amd64.whl" numpy pyyaml huggingface_hub indic-transliteration pillow httpx "mcp==$mcpV"

if (-not (Test-Path $pyA)) { python -m venv (Join-Path $here ".venv-align") }
& $pyA -m pip install -q --disable-pip-version-check whisperx
# PyPI's Windows torch is CPU-only: swap in the CUDA build so alignment uses the GPU.
& $pyA -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)"
if ($LASTEXITCODE -ne 0) {
    $tv = & $pyA -c "import torch; print(torch.__version__.split('+')[0])"
    & $pyA -m pip install -q --disable-pip-version-check --force-reinstall --no-deps `
        "torch==$tv" "torchaudio" --index-url https://download.pytorch.org/whl/cu128
}

# WhisperX timing models for English and Hindi (downloaded once, loaded only when used)
& $pyA -c "import whisperx; [whisperx.load_align_model(language_code=l, device='cuda') for l in ('en','hi')]"

# Models (Parakeet is reused from Handy's download if present)
& $py -c "import yaml; from huggingface_hub import hf_hub_download as d; [d(m['repo'], m['file']) for m in yaml.safe_load(open(r'$here\models.yaml'))['models'].values()]"

$ErrorActionPreference = "Continue"
cmd /c "claude mcp remove --scope user transcribe >nul 2>&1"
$ErrorActionPreference = "Stop"
claude mcp add --scope user transcribe -e TRANSCRIBE_NATIVE_PROVIDER=cu12 -e "PYTHONPATH=$(Split-Path $here)" -- $py (Join-Path $here "server.py")
if ($LASTEXITCODE -ne 0) { throw "claude mcp add transcribe failed" }
Write-Host "Transcriber ready: 'transcribe' MCP server registered. New Claude Code sessions get its tools."
