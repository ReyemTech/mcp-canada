"""Checks for source-derived documentation drift."""

import importlib.util
from pathlib import Path
import sys


def test_catalog_check_detects_readme_and_website_drift(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[1] / "scripts/generate_catalog.py"
    spec = importlib.util.spec_from_file_location("generate_catalog", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    infos = module._build_module_infos()
    readme = tmp_path / "README.md"
    original_readme = module.README_MD.read_text(encoding="utf-8")
    readme.write_text(original_readme, encoding="utf-8")
    monkeypatch.setattr(module, "README_MD", readme)
    site = tmp_path / "site/src/data/tool-catalog.json"
    site.parent.mkdir(parents=True)
    site.write_text((module.REPO_ROOT / "site/src/data/tool-catalog.json").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(module, "REPO_ROOT", tmp_path)
    assert module.check_mode(infos) == 0
    readme.write_text(readme.read_text(encoding="utf-8").replace("| Federal | 11 |", "| Federal | 10 |", 1), encoding="utf-8")
    assert module.check_mode(infos) == 1
    readme.write_text(original_readme.replace("| — | 3 |", "| — | 5 |", 1), encoding="utf-8")
    assert module.check_mode(infos) == 1
    total = sum(len(info.tools) for info in infos)
    readme.write_text(original_readme.replace(f"| **Total** | | **{total}**", f"| **Total** | | **{total + 2}**", 1), encoding="utf-8")
    assert module.check_mode(infos) == 1
    readme.write_text(original_readme, encoding="utf-8")
    site.write_text("[]\n", encoding="utf-8")
    assert module.check_mode(infos) == 1
