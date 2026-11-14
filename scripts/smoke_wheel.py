import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    wheels = list((root / "dist").glob("trymoe_llm_audit-*.whl"))
    if len(wheels) != 1:
        raise ValueError("build exactly one wheel in dist before running this check")
    environment = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTHONHOME"}}
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        venv = work / "environment"
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, env=environment)
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        subprocess.run([str(python), "-m", "pip", "install", str(wheels[0])], check=True, cwd=work, env=environment, stdout=subprocess.DEVNULL)
        subprocess.run([str(python), "-c", "import fidelity_audit; assert 'site-packages' in fidelity_audit.__file__"], check=True, cwd=work, env=environment)
        version = subprocess.run([str(python), "-m", "fidelity_audit", "--version"], check=True, cwd=work, env=environment, capture_output=True, text=True)
        result = subprocess.run([str(python), "-m", "fidelity_audit", "verify-benchmark", str(root / "data/study-2026-11-14")], check=True, cwd=work, env=environment, capture_output=True, text=True)
        replay = json.loads(result.stdout)
        if not replay["verified"] or replay["observations_rescored"] != 1840:
            raise ValueError("installed-wheel benchmark replay failed")
        print(json.dumps({"wheel_version": version.stdout.strip(), "isolated_install_verified": True, "observations_rescored": replay["observations_rescored"]}))


if __name__ == "__main__":
    main()
