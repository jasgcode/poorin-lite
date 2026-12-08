import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _tach_check(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "tach", "check"], cwd=root, capture_output=True, text=True, check=False)


def test_the_repository_respects_its_import_boundaries():
    result = _tach_check(REPO)
    assert result.returncode == 0, result.stdout + result.stderr


def test_tach_rejects_repro_importing_project_code(tmp_path):
    shutil.copy(REPO / "tach.toml", tmp_path)
    (tmp_path / "repro").mkdir()
    (tmp_path / "repro" / "__init__.py").write_text("import project.toy\n")
    (tmp_path / "src" / "project").mkdir(parents=True)
    (tmp_path / "src" / "project" / "__init__.py").write_text("")
    (tmp_path / "src" / "project" / "toy.py").write_text("")
    (tmp_path / "experiments").mkdir()
    (tmp_path / "experiments" / "__init__.py").write_text("")

    result = _tach_check(tmp_path)

    assert result.returncode != 0
    assert "Module 'repro' cannot depend on 'project'" in result.stdout + result.stderr
