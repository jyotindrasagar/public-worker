# Sets up the audio engine's own Python environment (librosa). Run once from the module folder.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
python -m venv "$here\.venv"
& "$here\.venv\Scripts\python.exe" -m pip install --disable-pip-version-check numpy scipy librosa soundfile pyyaml  # also used by sfx.py and color/grade.py
