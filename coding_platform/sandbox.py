"""
Multi-Language Isolated Sandbox Runner for the Standalone Coding Platform.
Supports Python, JavaScript (Node), C++, C, and Java.
Enforces each question's time_limit_seconds and memory_limit_mb.
"""

import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple

SUPPORTED_LANGUAGES = ["python", "javascript", "cpp", "c", "java"]

BLOCKED_PYTHON_IMPORTS = {
    "os", "sys", "subprocess", "socket", "shutil", "ctypes", "importlib",
    "pathlib", "multiprocessing", "threading", "http", "urllib", "requests",
    "pty", "fcntl", "resource", "signal", "pickle", "marshal",
}
BLOCKED_PYTHON_CALLS = {"eval", "exec", "compile", "__import__", "open", "input", "breakpoint"}

BLOCKED_JS_PATTERNS = [
    r"\brequire\s*\(\s*['\"](child_process|fs|net|http|https|os|dgram|cluster)['\"]\s*\)",
    r"\bprocess\.exit\b",
    r"\bimport\s+.*from\s+['\"](child_process|fs|net|http|https|os)['\"]",
]


def normalize_language(language: Optional[str]) -> str:
    lang = (language or "python").strip().lower()
    aliases = {"py": "python", "js": "javascript", "node": "javascript", "c++": "cpp"}
    lang = aliases.get(lang, lang)
    return lang if lang in SUPPORTED_LANGUAGES else "python"


def validate_python_ast(code: str) -> Optional[str]:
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
                if root_pkg in BLOCKED_PYTHON_IMPORTS:
                    return f"Security policy: import '{root_pkg}' is not permitted in the sandbox."
        elif isinstance(node, ast.ImportFrom):
            root_pkg = (node.module or "").split(".")[0]
            if root_pkg in BLOCKED_PYTHON_IMPORTS:
                return f"Security policy: import from '{root_pkg}' is not permitted in the sandbox."
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BLOCKED_PYTHON_CALLS:
                return f"Security policy: call to '{node.func.id}()' is not permitted in the sandbox."
    return None


def validate_code_ast(code: str, language: str = "python") -> Optional[str]:
    """Static security validation across supported languages."""
    lang = normalize_language(language)
    if not code or not code.strip():
        return "Code submission is empty."
    if len(code) > 25000:
        return "Code exceeds maximum allowed length (25,000 characters)."
    if lang == "python":
        return validate_python_ast(code)
    if lang == "javascript":
        for pat in BLOCKED_JS_PATTERNS:
            if re.search(pat, code):
                return "Security policy: restricted Node.js module or process call is not permitted."
    return None


def _infer_type_tag(val: Any) -> str:
    if isinstance(val, bool):
        return "bool"
    if isinstance(val, int):
        return "int"
    if isinstance(val, float):
        return "double"
    if isinstance(val, str):
        return "string"
    if isinstance(val, list):
        if not val:
            return "vec_int"
        inner = _infer_type_tag(val[0])
        if inner == "vec_int":
            return "vec_vec_int"
        if inner == "string":
            return "vec_string"
        return "vec_int"
    return "int"


def _cpp_type(tag: str) -> str:
    return {
        "bool": "bool",
        "int": "int",
        "double": "double",
        "string": "std::string",
        "vec_int": "std::vector<int>",
        "vec_string": "std::vector<std::string>",
        "vec_vec_int": "std::vector<std::vector<int>>",
    }.get(tag, "int")


def _cpp_literal(val: Any, tag: str) -> str:
    if tag == "bool":
        return "true" if val else "false"
    if tag == "int":
        return str(int(val))
    if tag == "double":
        return str(float(val))
    if tag == "string":
        return json.dumps(str(val))
    if tag == "vec_int":
        return "std::vector<int>{" + ", ".join(str(int(x)) for x in val) + "}"
    if tag == "vec_string":
        return "std::vector<std::string>{" + ", ".join(json.dumps(str(x)) for x in val) + "}"
    if tag == "vec_vec_int":
        rows = ["std::vector<int>{" + ", ".join(str(int(x)) for x in row) + "}" for row in val]
        return "std::vector<std::vector<int>>{" + ", ".join(rows) + "}"
    return str(val)


def _java_type(tag: str) -> str:
    return {
        "bool": "boolean",
        "int": "int",
        "double": "double",
        "string": "String",
        "vec_int": "int[]",
        "vec_string": "String[]",
        "vec_vec_int": "int[][]",
    }.get(tag, "int")


def _java_literal(val: Any, tag: str) -> str:
    if tag == "bool":
        return "true" if val else "false"
    if tag == "int":
        return str(int(val))
    if tag == "double":
        return str(float(val))
    if tag == "string":
        return json.dumps(str(val))
    if tag == "vec_int":
        return "new int[]{" + ", ".join(str(int(x)) for x in val) + "}"
    if tag == "vec_string":
        return "new String[]{" + ", ".join(json.dumps(str(x)) for x in val) + "}"
    if tag == "vec_vec_int":
        rows = ["new int[]{" + ", ".join(str(int(x)) for x in row) + "}" for row in val]
        return "new int[][]{" + ", ".join(rows) + "}"
    return str(val)


def generate_starter_code(
    language: str,
    function_name: str,
    sample_tests: List[Dict[str, Any]],
    python_starter: Optional[str] = None,
) -> str:
    """Generates clean, idiomatic starter code for Python, JavaScript, C++, C, or Java."""
    lang = normalize_language(language)
    if lang == "python":
        if python_starter:
            return python_starter
        argc = len(sample_tests[0].get("args", [])) if sample_tests else 1
        params = ", ".join(f"arg{i+1}" for i in range(argc))
        return f"def {function_name}({params}):\n    # Write your solution here\n    pass\n"

    sample_args = sample_tests[0].get("args", []) if sample_tests else [0]
    sample_exp = sample_tests[0].get("expected", 0) if sample_tests else 0
    arg_tags = [_infer_type_tag(a) for a in sample_args]
    ret_tag = _infer_type_tag(sample_exp)

    if lang == "javascript":
        params = ", ".join(f"arg{i+1}" for i in range(len(arg_tags)))
        return f"function {function_name}({params}) {{\n  // Write your solution here\n}}\n"

    if lang == "cpp":
        params = ", ".join(f"{_cpp_type(t)} arg{i+1}" for i, t in enumerate(arg_tags))
        return (
            "#include <vector>\n#include <string>\n#include <unordered_map>\n#include <algorithm>\n\n"
            f"{_cpp_type(ret_tag)} {function_name}({params}) {{\n"
            "    // Write your solution here\n"
            "}\n"
        )

    if lang == "java":
        params = ", ".join(f"{_java_type(t)} arg{i+1}" for i, t in enumerate(arg_tags))
        return (
            "import java.util.*;\n\n"
            "class Solution {\n"
            f"    public static {_java_type(ret_tag)} {function_name}({params}) {{\n"
            "        // Write your solution here\n"
            "    }\n"
            "}\n"
        )

    # C: scalar & string friendly signature
    c_params = ", ".join(
        ("const char* " if t == "string" else "int ") + f"arg{i+1}"
        for i, t in enumerate(arg_tags)
    )
    c_ret = "int" if ret_tag in ("int", "bool") else "double"
    return (
        "#include <stdio.h>\n#include <stdbool.h>\n#include <string.h>\n\n"
        f"{c_ret} {function_name}({c_params}) {{\n"
        "    // Write your solution here\n"
        "    return 0;\n"
        "}\n"
    )


def _docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        res = subprocess.run(["docker", "info"], capture_output=True, timeout=1.5)
        return res.returncode == 0
    except Exception:
        return False


def _error_result(
    total: int,
    error: str,
    runtime_ms: float = 0.0,
    sandbox_mode: str = "error",
    memory_limit_mb: int = 128,
    timeout_seconds: float = 5.0,
) -> Dict[str, Any]:
    return {
        "passed": 0,
        "total": total,
        "all_passed": False,
        "results": [],
        "runtime_ms": runtime_ms,
        "memory_limit_mb": memory_limit_mb,
        "time_limit_seconds": timeout_seconds,
        "sandbox_mode": sandbox_mode,
        "error": error,
    }


def _run_python(
    code: str,
    function_name: str,
    test_cases: List[Dict[str, Any]],
    timeout_seconds: float,
    memory_limit_mb: int,
) -> Dict[str, Any]:
    cases_json = json.dumps(test_cases)
    harness = (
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
    use_docker = _docker_available()
    mode = "docker" if use_docker else "isolated_subprocess"
    cmd = (
        [
            "docker", "run", "--rm", "-i", "--network=none",
            f"--memory={int(memory_limit_mb)}m", "--cpus=0.5", "--pids-limit=64",
            "--read-only", "python:3.12-slim", "python", "-I", "-",
        ]
        if use_docker
        else [sys.executable, "-I", "-"]
    )
    return _exec_json_process(cmd, harness, None, len(test_cases), timeout_seconds, memory_limit_mb, mode)


def _run_javascript(
    code: str,
    function_name: str,
    test_cases: List[Dict[str, Any]],
    timeout_seconds: float,
    memory_limit_mb: int,
) -> Dict[str, Any]:
    node_bin = shutil.which("node")
    if not node_bin:
        return _error_result(len(test_cases), "Node.js runtime is not installed in this environment.", 0.0, "unavailable", memory_limit_mb, timeout_seconds)

    cases_json = json.dumps(test_cases)
    harness = (
        f"{code}\n\n"
        f"const _fn = (typeof {function_name} === 'function') ? {function_name} : null;\n"
        "if (!_fn) {\n"
        f"  console.log(JSON.stringify({{ error: 'Function {function_name} is not defined' }}));\n"
        "  process.exit(0);\n"
        "}\n"
        f"const _cases = {cases_json};\n"
        "const _results = _cases.map((tc, i) => {\n"
        "  try {\n"
        "    const out = _fn(...(tc.args || []));\n"
        "    const ok = JSON.stringify(out) === JSON.stringify(tc.expected);\n"
        "    return { case: i + 1, passed: Boolean(ok), output: JSON.stringify(out), expected: JSON.stringify(tc.expected), error: null };\n"
        "  } catch (e) {\n"
        "    return { case: i + 1, passed: false, output: null, expected: JSON.stringify(tc.expected), error: String(e) };\n"
        "  }\n"
        "});\n"
        "console.log(JSON.stringify({ results: _results }));\n"
    )
    return _exec_json_process([node_bin, "-"], harness, None, len(test_cases), timeout_seconds, memory_limit_mb, "isolated_node")


def _run_cpp(
    code: str,
    function_name: str,
    test_cases: List[Dict[str, Any]],
    timeout_seconds: float,
    memory_limit_mb: int,
) -> Dict[str, Any]:
    gpp = shutil.which("g++")
    if not gpp:
        return _error_result(len(test_cases), "C++ compiler (g++) is not installed in this environment.", 0.0, "unavailable", memory_limit_mb, timeout_seconds)

    ret_tag = _infer_type_tag(test_cases[0].get("expected")) if test_cases else "int"
    checks = []
    for i, tc in enumerate(test_cases):
        args = tc.get("args", [])
        arg_exprs = ", ".join(_cpp_literal(a, _infer_type_tag(a)) for a in args)
        exp_expr = _cpp_literal(tc.get("expected"), ret_tag)
        checks.append(
            f"  {{\n"
            f"    auto out = {function_name}({arg_exprs});\n"
            f"    auto exp = {exp_expr};\n"
            f"    bool ok = (out == exp);\n"
            f"    if ({i} > 0) std::cout << \",\";\n"
            f"    std::cout << \"{{\\\"case\\\":\" << {i+1} << \",\\\"passed\\\":\" << (ok ? \"true\" : \"false\") << \",\\\"error\\\":null}}\";\n"
            f"  }}"
        )
    driver = (
        "#include <iostream>\n#include <vector>\n#include <string>\n\n"
        f"{code}\n\n"
        "int main() {\n"
        '  std::cout << "{\\"results\\":[";\n'
        + "\n".join(checks) + "\n"
        '  std::cout << "]}" << std::endl;\n'
        "  return 0;\n"
        "}\n"
    )
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="vani_cpp_") as tmpdir:
        src = f"{tmpdir}/solution.cpp"
        exe = f"{tmpdir}/solution.exe" if sys.platform == "win32" else f"{tmpdir}/solution"
        with open(src, "w", encoding="utf-8") as f:
            f.write(driver)
        comp = subprocess.run([gpp, "-std=c++17", "-O2", src, "-o", exe], capture_output=True, text=True, timeout=15.0)
        if comp.returncode != 0:
            return _error_result(len(test_cases), f"Compilation Error:\n{comp.stderr.strip()}", round((time.perf_counter() - started) * 1000, 2), "isolated_g++", memory_limit_mb, timeout_seconds)
        return _exec_json_process([exe], None, tmpdir, len(test_cases), timeout_seconds, memory_limit_mb, "isolated_g++", started)


def _run_c(
    code: str,
    function_name: str,
    test_cases: List[Dict[str, Any]],
    timeout_seconds: float,
    memory_limit_mb: int,
) -> Dict[str, Any]:
    gcc = shutil.which("gcc")
    if not gcc:
        return _error_result(len(test_cases), "C compiler (gcc) is not installed in this environment.", 0.0, "unavailable", memory_limit_mb, timeout_seconds)

    ret_tag = _infer_type_tag(test_cases[0].get("expected")) if test_cases else "int"
    if ret_tag in ("vec_int", "vec_vec_int", "vec_string"):
        return _error_result(len(test_cases), "C runner supports scalar/string return types; please use C++, Python, JavaScript, or Java for vector/array returns.", 0.0, "unsupported_signature", memory_limit_mb, timeout_seconds)

    checks = []
    for i, tc in enumerate(test_cases):
        args = tc.get("args", [])
        arg_exprs = ", ".join(
            json.dumps(str(a)) if isinstance(a, str) else ("1" if a is True else ("0" if a is False else str(a)))
            for a in args
        )
        exp = tc.get("expected")
        exp_lit = "1" if exp is True else ("0" if exp is False else str(exp))
        checks.append(
            f"  {{\n"
            f"    int ok = ({function_name}({arg_exprs}) == {exp_lit}) ? 1 : 0;\n"
            f"    if ({i} > 0) printf(\",\");\n"
            f"    printf(\"{{\\\"case\\\":%d,\\\"passed\\\":%s,\\\"error\\\":null}}\", {i+1}, ok ? \"true\" : \"false\");\n"
            f"  }}"
        )
    driver = (
        "#include <stdio.h>\n#include <stdbool.h>\n#include <string.h>\n\n"
        f"{code}\n\n"
        "int main(void) {\n"
        "  printf(\"{\\\"results\\\":[\");\n"
        + "\n".join(checks) + "\n"
        "  printf(\"]}\\n\");\n"
        "  return 0;\n"
        "}\n"
    )
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="vani_c_") as tmpdir:
        src = f"{tmpdir}/solution.c"
        exe = f"{tmpdir}/solution.exe" if sys.platform == "win32" else f"{tmpdir}/solution"
        with open(src, "w", encoding="utf-8") as f:
            f.write(driver)
        comp = subprocess.run([gcc, "-std=c11", "-O2", src, "-o", exe], capture_output=True, text=True, timeout=15.0)
        if comp.returncode != 0:
            return _error_result(len(test_cases), f"Compilation Error:\n{comp.stderr.strip()}", round((time.perf_counter() - started) * 1000, 2), "isolated_gcc", memory_limit_mb, timeout_seconds)
        return _exec_json_process([exe], None, tmpdir, len(test_cases), timeout_seconds, memory_limit_mb, "isolated_gcc", started)


def _run_java(
    code: str,
    function_name: str,
    test_cases: List[Dict[str, Any]],
    timeout_seconds: float,
    memory_limit_mb: int,
) -> Dict[str, Any]:
    javac = shutil.which("javac")
    java_bin = shutil.which("java")
    if not javac or not java_bin:
        return _error_result(len(test_cases), "Java JDK (javac/java) is not installed in this environment.", 0.0, "unavailable", memory_limit_mb, timeout_seconds)

    ret_tag = _infer_type_tag(test_cases[0].get("expected")) if test_cases else "int"
    checks = []
    for i, tc in enumerate(test_cases):
        args = tc.get("args", [])
        arg_exprs = ", ".join(_java_literal(a, _infer_type_tag(a)) for a in args)
        exp_expr = _java_literal(tc.get("expected"), ret_tag)
        cmp_expr = (
            "Arrays.equals(out, exp)" if ret_tag in ("vec_int", "vec_string")
            else "Arrays.deepEquals(out, exp)" if ret_tag == "vec_vec_int"
            else "Objects.equals(out, exp)" if ret_tag == "string"
            else "(out == exp)"
        )
        checks.append(
            f"        {{\n"
            f"            {_java_type(ret_tag)} out = Solution.{function_name}({arg_exprs});\n"
            f"            {_java_type(ret_tag)} exp = {exp_expr};\n"
            f"            boolean ok = {cmp_expr};\n"
            f"            if ({i} > 0) sb.append(\",\");\n"
            f"            sb.append(\"{{\\\"case\\\":{i+1},\\\"passed\\\":\").append(ok).append(\",\\\"error\\\":null}}\");\n"
            f"        }}"
        )
    main_java = (
        "import java.util.*;\n\n"
        "public class Main {\n"
        "    public static void main(String[] args) {\n"
        "        StringBuilder sb = new StringBuilder(\"{\\\"results\\\":[\");\n"
        + "\n".join(checks) + "\n"
        "        sb.append(\"]}\");\n"
        "        System.out.println(sb.toString());\n"
        "    }\n"
        "}\n"
    )
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="vani_java_") as tmpdir:
        with open(f"{tmpdir}/Solution.java", "w", encoding="utf-8") as f:
            f.write(code)
        with open(f"{tmpdir}/Main.java", "w", encoding="utf-8") as f:
            f.write(main_java)
        comp = subprocess.run([javac, "Solution.java", "Main.java"], cwd=tmpdir, capture_output=True, text=True, timeout=20.0)
        if comp.returncode != 0:
            return _error_result(len(test_cases), f"Compilation Error:\n{comp.stderr.strip()}", round((time.perf_counter() - started) * 1000, 2), "isolated_java", memory_limit_mb, timeout_seconds)
        return _exec_json_process([java_bin, f"-Xmx{int(memory_limit_mb)}m", "Main"], None, tmpdir, len(test_cases), timeout_seconds, memory_limit_mb, "isolated_java", started)


def _exec_json_process(
    cmd: List[str],
    stdin_text: Optional[str],
    cwd: Optional[str],
    total_count: int,
    timeout_seconds: float,
    memory_limit_mb: int,
    sandbox_mode: str,
    started_at: Optional[float] = None,
) -> Dict[str, Any]:
    started = started_at or time.perf_counter()
    try:
        if cwd is None:
            with tempfile.TemporaryDirectory(prefix="vani_cp_sandbox_") as tmpdir:
                proc = subprocess.run(cmd, input=stdin_text, text=True, capture_output=True, cwd=tmpdir, timeout=timeout_seconds)
        else:
            proc = subprocess.run(cmd, input=stdin_text, text=True, capture_output=True, cwd=cwd, timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        return _error_result(total_count, f"Time Limit Exceeded ({timeout_seconds}s).", round((time.perf_counter() - started) * 1000, 2), sandbox_mode, memory_limit_mb, timeout_seconds)
    except Exception as exc:
        return _error_result(total_count, f"Sandbox execution error: {exc}", round((time.perf_counter() - started) * 1000, 2), sandbox_mode, memory_limit_mb, timeout_seconds)

    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()

    if proc.returncode != 0 and not stdout:
        return _error_result(total_count, stderr or f"Exited with status {proc.returncode}", elapsed_ms, sandbox_mode, memory_limit_mb, timeout_seconds)

    try:
        parsed = json.loads(stdout.splitlines()[-1] if stdout else "{}")
    except Exception:
        return _error_result(total_count, stderr or f"Invalid sandbox output: {stdout[:300]}", elapsed_ms, sandbox_mode, memory_limit_mb, timeout_seconds)

    if "error" in parsed:
        return _error_result(total_count, parsed["error"], elapsed_ms, sandbox_mode, memory_limit_mb, timeout_seconds)

    results = parsed.get("results", [])
    passed_count = sum(1 for r in results if r.get("passed"))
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


def run_code_tests(
    code: str,
    language: str,
    function_name: str,
    test_cases: List[Dict[str, Any]],
    timeout_seconds: float = 5.0,
    memory_limit_mb: int = 128,
) -> Dict[str, Any]:
    """Executes candidate code in Python, JavaScript, C++, C, or Java against test cases."""
    lang = normalize_language(language)
    ast_err = validate_code_ast(code, lang)
    if ast_err:
        return _error_result(len(test_cases), ast_err, 0.0, "ast_rejected", memory_limit_mb, timeout_seconds)

    runners = {
        "python": _run_python,
        "javascript": _run_javascript,
        "cpp": _run_cpp,
        "c": _run_c,
        "java": _run_java,
    }
    return runners[lang](code, function_name, test_cases, timeout_seconds, memory_limit_mb)


def run_python_tests(
    code: str,
    function_name: str,
    test_cases: List[Dict[str, Any]],
    timeout_seconds: float = 5.0,
    memory_limit_mb: int = 128,
) -> Dict[str, Any]:
    """Backward-compatible wrapper for Python test execution."""
    return run_code_tests(code, "python", function_name, test_cases, timeout_seconds, memory_limit_mb)
