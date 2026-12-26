"""Run each unittest module in a fresh process, using isolated in-repo scratch data."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
scratch = ROOT / ".test-tmp"
scratch.mkdir(exist_ok=True)
# Room tests stub the AI callers but discovery still checks for both executables.
# Never run a developer's logged-in harness during the suite.
fixtures = tempfile.TemporaryDirectory(dir=scratch, ignore_cleanup_errors=True)
for name in ("claude", "codex"):
    command = Path(fixtures.name) / (name + ".cmd" if os.name == "nt" else name)
    command.write_text("@exit /b 1\n" if os.name == "nt" else "#!/bin/sh\nexit 1\n")
    command.chmod(0o755)
env = dict(os.environ, PATH=fixtures.name + os.pathsep + os.environ.get("PATH", ""),
           TMPDIR=str(scratch), TEMP=str(scratch), TMP=str(scratch), PYTHONWARNINGS="default::ResourceWarning",
           GIT_CEILING_DIRECTORIES=str(scratch))
env.setdefault("ANY_LANG", "zh-CN")
failed = []
total = 0
skipped = 0
for file in sorted((ROOT / "tests").glob("test_*.py")):
    env["ROUNDTABLE_LOG_DIR"] = str(Path(fixtures.name) / file.stem)
    # The 22 CLI scenarios spawn multiple Python processes and Textual pilots.
    # Hosted Windows runners can exceed two minutes for this module alone.
    deadline = 240 if os.name == "nt" and file.name == "test_cli.py" else 120
    try:
        result = subprocess.run([sys.executable, str(file)], cwd=ROOT, env=env, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=deadline)
        output = result.stdout + result.stderr
        match = re.search(r"Ran (\d+) tests?", output)
        total += int(match[1]) if match else 0
        skips = re.search(r"skipped=(\d+)", output)
        count = int(skips[1]) if skips else 0
        skipped += count
        status = "PASS" if result.returncode == 0 else "FAIL"
        print(file.name, status + (f" ({count} skipped)" if count else ""), flush=True)
        if not result.returncode and "ResourceWarning:" in output:
            print("\n".join(line for line in output.splitlines() if "ResourceWarning:" in line), flush=True)
        if result.returncode:
            failed.append(file.name)
            print(output, flush=True)
    except subprocess.TimeoutExpired:
        failed.append(file.name)
        print(file.name, "TIMEOUT", flush=True)
print("%d tests, %d skipped, %d failing modules" % (total, skipped, len(failed)), flush=True)
sys.exit(bool(failed))
