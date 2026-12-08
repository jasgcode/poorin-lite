"""Keeping the dashboard running as a user service (python -m repro.dashboard install-service)."""

import shlex
from pathlib import Path

from click.testing import CliRunner

from repro.dashboard.__main__ import main, service_unit


def test_the_unit_runs_serve_with_absolute_prefixes_and_port(tmp_path):
    unit = service_unit("/usr/bin/python3", tmp_path / "project", ["/data/a", "/mnt/b"], 8800, [])
    (exec_start,) = [line for line in unit.splitlines() if line.startswith("ExecStart=")]
    assert exec_start == (
        "ExecStart=/usr/bin/python3 -m repro.dashboard serve --prefix /data/a --prefix /mnt/b --port 8800"
    )
    assert f"WorkingDirectory={tmp_path / 'project'}" in unit.splitlines()


def test_the_unit_quotes_paths_with_spaces_and_passes_allowed_hosts():
    unit = service_unit(
        "/opt/my env/bin/python", Path("/home/ana/my project"), ["/data/run store"], 8765, ["box.ts.net"]
    )
    (exec_start,) = [line for line in unit.splitlines() if line.startswith("ExecStart=")]
    assert shlex.split(exec_start.removeprefix("ExecStart=")) == [
        "/opt/my env/bin/python",
        *("-m", "repro.dashboard", "serve"),
        *("--prefix", "/data/run store"),
        *("--port", "8765"),
        *("--allowed-host", "box.ts.net"),
    ]
    assert "WorkingDirectory=/home/ana/my project" in unit.splitlines()


def test_install_service_writes_the_unit_and_prints_both_commands(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(main, ["install-service", "--unit-dir", str(tmp_path / "units"), "--prefix", "store"])
    assert result.exit_code == 0, result.output
    unit = (tmp_path / "units" / "repro-dashboard.service").read_text()
    assert f"--prefix {Path(tmp_path / 'store')}" in unit
    assert "systemctl --user enable --now repro-dashboard" in result.output
    assert "tailscale serve --bg 8765" in result.output
    assert "funnel" not in result.output


def test_install_service_passes_the_allowed_hosts_to_serve(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    units = tmp_path / "units"
    args = ["install-service", "--unit-dir", str(units), "--prefix", "store", "--allowed-host", "box.ts.net"]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 0, result.output
    assert "--allowed-host box.ts.net" in (units / "repro-dashboard.service").read_text()
