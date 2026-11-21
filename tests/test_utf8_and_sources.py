"""Source encoding rules: every text file is UTF-8 and text-mode file access declares its encoding."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT_SUFFIXES = {".py", ".json", ".md", ".sh", ".command", ".bat", ".toml", ".txt", ".spec"}


def project_files():
    for p in ROOT.rglob("*"):
        if p.is_file() and p.suffix in TEXT_SUFFIXES and not any(
                part in {".git", ".venv", "build", "dist", "dist-release", "__pycache__", ".pytest_cache"}
                for part in p.relative_to(ROOT).parts):
            yield p


def test_all_text_files_are_utf8():
    for path in project_files():
        path.read_bytes().decode("utf-8")


def _text_mode(call: ast.Call) -> bool:
    mode = None
    if len(call.args) >= 2 and isinstance(call.args[1], ast.Constant):
        mode = call.args[1].value
    for kw in call.keywords:
        if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
            mode = kw.value.value
    return mode is None or "b" not in str(mode)


def test_text_file_access_declares_encoding():
    offenders = []
    for path in list((ROOT / "audio_mastering").rglob("*.py")) + list((ROOT / "scripts").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            kws = {k.arg for k in node.keywords}
            if name in ("read_text", "write_text") and "encoding" not in kws:
                offenders.append(f"{path.name}:{node.lineno} {name}")
            if name == "open" and isinstance(func, ast.Name) and _text_mode(node) and "encoding" not in kws:
                offenders.append(f"{path.name}:{node.lineno} open")
    assert not offenders, offenders


def test_subprocess_text_output_uses_utf8():
    offenders = []
    for path in (ROOT / "audio_mastering").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run":
                kws = {k.arg: k.value for k in node.keywords}
                if "text" in kws and "encoding" not in kws:
                    offenders.append(f"{path.name}:{node.lineno}")
    assert not offenders, offenders


def test_no_branding_or_network_in_engine():
    for name in ("engine.py", "analysis.py", "limiting.py", "equalization.py", "compression.py"):
        text = (ROOT / "audio_mastering" / name).read_text(encoding="utf-8")
        assert "urllib" not in text and "http" not in text.lower().replace("https://", "")
