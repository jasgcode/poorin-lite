import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _tach_check(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "tach", "check"], cwd=root, capture_output=True, text=True, check=False)


def _write_tree(root: Path, files: dict[str, str]) -> None:
    """Copies the repository's tach.toml into `root` and writes `files` (path -> source) beside it."""
    shutil.copy(REPO / "tach.toml", root)
    for package in ("repro", "project", "experiments"):
        (root / package).mkdir(parents=True, exist_ok=True)
        (root / package / "__init__.py").write_text("")
    for path, source in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(source)


def test_the_repository_respects_its_import_boundaries():
    result = _tach_check(REPO)
    assert result.returncode == 0, result.stdout + result.stderr


def test_tach_rejects_repro_importing_project_code(tmp_path):
    _write_tree(tmp_path, {"repro/__init__.py": "import project.toy\n", "project/toy.py": ""})

    result = _tach_check(tmp_path)

    assert result.returncode != 0
    assert "Module 'repro' cannot depend on 'project'" in result.stdout + result.stderr


def test_tach_rejects_project_code_importing_repro_internals(tmp_path):
    _write_tree(
        tmp_path,
        {
            "repro/execution/__init__.py": "",
            "repro/execution/artifact.py": "class Artifact: ...\nclass ArtifactRecord: ...\n",
            "project/toy.py": "from repro.execution.artifact import Artifact, ArtifactRecord\n",
        },
    )

    result = _tach_check(tmp_path)

    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "'repro.execution.artifact.ArtifactRecord' is not part of the public interface" in output
    assert "'repro.execution.artifact.Artifact' is not" not in output
