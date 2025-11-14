import subprocess
import tempfile
import shutil
import os
from pathlib import Path


def run_linter_on_file(repo_root: str, file_path: str):
    try:
        pth = Path(file_path)
        if pth.is_absolute() and str(pth).startswith(str(repo_root)):
            rel = str(pth.relative_to(repo_root))
        else:
            rel = str(pth)
    except Exception:
        rel = str(file_path)

    cmd = ["ruff", rel, "--output-format", "json"]
    try:
        p = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True, timeout=30)
    except Exception as e:
        return {"error": str(e)}
    return {"returncode": p.returncode, "stdout": p.stdout, "stderr": p.stderr}


def run_pytest(repo_root: str, test_pattern: str = None):
    cmd = ["pytest", "-q"]
    if test_pattern:
        cmd += ["-k", test_pattern]
    try:
        p = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True, timeout=120)
    except Exception as e:
        return {"error": str(e)}
    return {"returncode": p.returncode, "stdout": p.stdout, "stderr": p.stderr}


def apply_patch_and_run_tests(patch_text: str, repo_path: str):
    tmpdir = tempfile.mkdtemp(prefix="sc_repair_")
    repo_copy = os.path.join(tmpdir, "repo")
    try:
        shutil.copytree(repo_path, repo_copy)
    except Exception as e:
        shutil.rmtree(tmpdir, ignore_errors=True)
        return {"applied": False, "error": f"copy_error: {e}"}

    try:
        subprocess.run(["git", "init"], cwd=repo_copy, capture_output=True, text=True)
        patch_file = os.path.join(tmpdir, "patch.diff")
        with open(patch_file, "w", encoding="utf-8") as f:
            f.write(patch_text)
        r = subprocess.run(["git", "apply", patch_file], cwd=repo_copy, capture_output=True, text=True)
        if r.returncode != 0:
            err = r.stderr or r.stdout
            shutil.rmtree(tmpdir, ignore_errors=True)
            return {"applied": False, "error": err}
    except Exception as e:
        shutil.rmtree(tmpdir, ignore_errors=True)
        return {"applied": False, "error": str(e)}

    test_res = run_pytest(repo_copy)
    shutil.rmtree(tmpdir, ignore_errors=True)
    return {"applied": True, "test_res": test_res}