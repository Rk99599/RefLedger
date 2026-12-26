"""Small project-specific regressions; not a substitute for independent SAST."""
import ast
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
errors = []
for path in sorted((ROOT / "src").rglob("*.py")):
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""])
            if any(name.split(".")[0] in {"socket", "urllib", "requests", "http", "pickle", "ctypes"}
                   for name in names):
                errors.append(f"{path.name}:{node.lineno}: unexpected network or unsafe import")
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec"}:
                errors.append(f"{path.name}:{node.lineno}: dynamic execution")
            if isinstance(node.func, ast.Attribute) and node.func.attr in {"system", "popen"}:
                errors.append(f"{path.name}:{node.lineno}: shell invocation")
            for keyword in node.keywords:
                if keyword.arg == "shell" and not (
                    isinstance(keyword.value, ast.Constant) and keyword.value.value is False
                ):
                    errors.append(f"{path.name}:{node.lineno}: shell=True or dynamic shell")
workflows = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
if {p.name for p in workflows} != {"ci.yml", "release.yml", "pypi.yml"}:
    errors.append("Expected CI, release and manual PyPI workflows are missing or changed; review policy.")
for path in workflows:
    workflow = path.read_text(encoding="utf-8")
    for use in re.findall(r"(?m)^\s*-?\s*uses:\s*([^\s#]+)", workflow):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+@[a-f0-9]{40}", use):
            errors.append(f"{path.name}: unpinned action")
    # Only the separately isolated, manually dispatched PyPI job may request OIDC.
    # This is a narrow text regression guard, not a general YAML security parser.
    if path.name == "pypi.yml":
        build, sep, publish = workflow.partition("\n  publish:\n")
        expected_publish = (
            "    if: github.event_name == 'workflow_dispatch' && "
            "github.repository == 'Rk99599/RefLedger' && "
            "github.ref == 'refs/heads/main' && inputs.publish == true\n"
            "    needs: build\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 10\n"
            "    environment: pypi\n"
            "    permissions:\n"
            "      id-token: write\n"
            "    steps:\n"
            "      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2\n"
            "        with:\n"
            "          name: refledger-pypi-candidate\n"
            "          path: dist\n"
            "      - uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086 # v1.14.3\n"
        )
        if (not sep or publish != expected_publish
                or "on:\n  workflow_dispatch:" not in build
                or re.search(r"(?m)^  (push|pull_request|pull_request_target|schedule|release|workflow_run):", build)
                or re.search(r"(?m)^\s*[\w-]+:\s*write\s*$", build)
                or "default: false" not in build):
            errors.append("pypi.yml: publishing boundary changed; explicit security review required")
    elif "pull_request_target:" in workflow or re.search(r"(?m)^\s*[\w-]+:\s*write\s*$", workflow):
        errors.append(f"{path.name}: unsafe trigger or write permission")
    if "persist-credentials: false" not in workflow:
        errors.append(f"{path.name}: checkout credentials not disabled")
if errors:
    print("\n".join(errors), file=sys.stderr)
    raise SystemExit(1)
print("Security regression checks passed (runtime AST and CI policy).")
