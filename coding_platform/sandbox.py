"""
Isolated Python Sandbox Runner for the Standalone Coding Platform.
Enforces each question's time_limit_seconds and memory_limit_mb.
"""

import ast
import json
import os
import shutil
import subprocess
import tempfile
import time
from typing import Any, Dict, List, Optional

BLOCKED_IMPORTS = {
    "os", "sys", "subprocess", "socket", "shutil", "ctypes", "importlib",
    "pathlib", "multiprocessing", "threading", "http", "urllib", "requests",
    "pty", "fcntl", "resource", "signal", "pickle", "marshal",
}
BLOCKED_CALLS = {"eval", "exec", "compile", "__import__", "open", "input", "breakpoint"}


def validate_code_ast(code: str) -> Optional[str]:
    """Static AST check rejecting dangerous imports and builtins before execution."""
    if not code or not code.strip():
        return "Code submission is empty."
    if len(code) > 25000:
        return "Code exceeds maximum allowed length (25,000 characters)."
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"SyntaxError at line {exc.lineno}: {exc.msg}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_pkg = alias.name.split(".")[0]
                if root_pkg in BLOCKED_IMPORTS:
                    return f"Security policy: import '{root_pkg}' is not permitted in the sandbox."
        elif isinstance(node, ast.ImportFrom):
            root_pkg = (node.module or "").split(".")[0]
            if root_pkg in BLOCKED_IMPORTS:
                return f"Security policy: import from '{root_pkg}' is not permitted in the sandbox."
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BLOCKED_CALLS:
                return f"Security policy: call to '{node.func.id}()' is not permitted in the sandbox."
    return None


def _build_harness(code: str, function_name: str, test_cases: List[Dict[str, Any]]) -> str:
    cases_json = json.dumps(test_cases)
    return (
        "import json\n"
        f"{code}\n\n"
        f"_fn = globals().get({json.dumps(function_name)})\n"
        "if not callable(_fn):\n"
        f"    print(json.dumps({{'error': 'Function {function_name} is not defined'}}))\n"
        "    raise SystemExit(0)\n"
        f"_cases = json.loads({json.dumps(cases_json)})\n"
        "_results = []\n"
        "for _i, _tc in enumerate(_cases):\n"
        "    _args = _tc.get('args', [])\n"
        "    _exp = _tc.get('expected')\n"
        "    try:\n"
        "        _out = _fn(*_args)\n"
        "        _ok = (_out == _exp)\n"
        "        _results.append({'case': _i + 1, 'passed': bool(_ok), 'output': repr(_out), 'expected': repr(_exp), 'error': None})\n"
        "    except Exception as _e:\n"
        "        _results.append({'case': _i + 1, 'passed': False, 'output': None, 'expected': repr(_exp), 'error': f'{type(_e).__name__}: {_e}'})\n"
        "print(json.dumps({'results': _results}))\n"
    )


def _docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        res = subprocess.run(["docker", "info"], capture_output=True, timeout=1.5)
        return res.returncode == 0
    except Exception:
        return False


def run_python_tests(
    code: str,
    function_name: str,
    test_cases: List[Dict[str, Any]],
    timeout_seconds: float = 5.0,
    memory_limit_mb: int = 128,
) -> Dict[str, Any]:
    """Executes candidate Python code against test cases in an isolated sandbox."""
    ast_err = validate_code_ast(code)
    if ast_err:
        return {
            "passed": 0,
            "total": len(test_cases),
            "all_passed": False,
            "results": [],
            "runtime_ms": 0.0,
            "memory_limit_mb": memory_limit_mb,
            "time_limit_seconds": timeout_seconds,
            "sandbox_mode": "ast_rejected",
            "error": ast_err,
        }

    harness = _build_harness(code, function_name, test_cases)
    started = time.perf_counter()
    use_docker = _docker_available()
    sandbox_mode = "docker" if use_docker else "isolated_subprocess"

    try:
        with tempfile.TemporaryDirectory(prefix="vani_cp_sandbox_") as tmpdir:
            if use_docker:
                cmd = [
                    "docker", "run", "--rm", "-i",
                    "--network=none",
                    f"--memory={int(memory_limit_mb)}m",
                    "--cpus=0.5",
                    "--pids-limit=64",
                    "--read-only",
                    "python:3.12-slim",
                    "python", "-I", "-",
                ]
            else:
                import sys
                cmd = [sys.executable, "-I", "-"]

            proc = subprocess.run(
                cmd,
                input=harness,
                text=True,
                capture_output=True,
                cwd=tmpdir,
                timeout=timeout_seconds,
            )
    except subprocess.TimeoutExpired:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "passed": 0,
            "total": len(test_cases),
            "all_passed": False,
            "results": [],
            "runtime_ms": elapsed_ms,
            "memory_limit_mb": memory_limit_mb,
            "time_limit_seconds": timeout_seconds,
            "sandbox_mode": sandbox_mode,
            "error": f"Time Limit Exceeded ({timeout_seconds}s).",
        }
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "passed": 0,
            "total": len(test_cases),
            "all_passed": False,
            "results": [],
            "runtime_ms": elapsed_ms,
            "memory_limit_mb": memory_limit_mb,
            "time_limit_seconds": timeout_seconds,
            "sandbox_mode": sandbox_mode,
            "error": f"Sandbox execution error: {exc}",
        }

    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()

    if proc.returncode != 0 and not stdout:
        return {
            "passed": 0,
            "total": len(test_cases),
            "all_passed": False,
            "results": [],
            "runtime_ms": elapsed_ms,
            "memory_limit_mb": memory_limit_mb,
            "time_limit_seconds": timeout_seconds,
            "sandbox_mode": sandbox_mode,
            "error": stderr or f"Exited with status {proc.returncode}",
        }

    try:
        last_line = stdout.splitlines()[-1] if stdout else "{}"
        parsed = json.loads(last_line)
    except Exception:
        return {
            "passed": 0,
            "total": len(test_cases),
            "all_passed": False,
            "results": [],
            "runtime_ms": elapsed_ms,
            "memory_limit_mb": memory_limit_mb,
            "time_limit_seconds": timeout_seconds,
            "sandbox_mode": sandbox_mode,
            "error": stderr or f"Invalid sandbox output: {stdout[:300]}",
        }

    if "error" in parsed:
        return {
            "passed": 0,
            "total": len(test_cases),
            "all_passed": False,
            "results": [],
            "runtime_ms": elapsed_ms,
            "memory_limit_mb": memory_limit_mb,
            "time_limit_seconds": timeout_seconds,
            "sandbox_mode": sandbox_mode,
            "error": parsed["error"],
        }

    results = parsed.get("results", [])
    passed_count = sum(1 for r in results if r.get("passed"))
    total_count = len(test_cases)
    return {
        "passed": passed_count,
        "total": total_count,
        "all_passed": passed_count == total_count and total_count > 0,
        "results": results,
        "runtime_ms": elapsed_ms,
        "memory_limit_mb": memory_limit_mb,
        "time_limit_seconds": timeout_seconds,
        "sandbox_mode": sandbox_mode,
        "error": None,
    }
