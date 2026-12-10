"""The dashboard's commands.

    pixi run python -m repro.dashboard serve [--prefix P ...] [--port 8765]
    pixi run python -m repro.dashboard install-service [--prefix P ...] [--port 8765] [--unit-dir DIR]

``serve`` runs the read-only dashboard server on this machine (``127.0.0.1``); ``tailscale serve
--bg 8765`` shares it on the tailnet. ``install-service`` writes a systemd user unit that keeps
``serve`` running. Never use ``tailscale funnel``: it would put the dashboard on the public internet.
"""

import sys
from collections.abc import Sequence
from pathlib import Path

import click

from repro import settings
from repro.dashboard.server import DEFAULT_PORT, HOST, Sources, make_server
from repro.git import main_checkout


def sources_for(prefixes: Sequence[str], cwd: Path) -> Sources:
    """The stores to read (``prefixes`` made absolute, default the configured prefix) and ``cwd``'s main checkout."""
    stores = tuple(str(Path(prefix).absolute()) for prefix in prefixes) or (settings.prefix(),)
    return Sources(prefixes=stores, checkout=main_checkout(cwd))


UNIT_NAME = "repro-dashboard"
DEFAULT_UNIT_DIR = Path.home() / ".config" / "systemd" / "user"
PREFIX_HELP = "An artifact store to read; repeat it for stores from other machines. Default: the configured prefix."
ALLOWED_HOST_HELP = (
    "A host name requests may use besides 127.0.0.1 and localhost, such as the tailnet name "
    "(MACHINE.TAILNET.ts.net) when you share it with tailscale serve; repeatable."
)
# Characters that make systemd split or reinterpret an ExecStart word unless it is quoted.
SYSTEMD_SPECIAL = frozenset(" \t\n\"'\\")


def systemd_specifiers_escaped(value: str) -> str:
    """``value`` with systemd's ``%`` specifiers and ``$`` variables written literally."""
    return value.replace("%", "%%").replace("$", "$$")


def systemd_word(arg: str) -> str:
    """``arg`` as one ExecStart word, double-quoted when it holds a space, quote or backslash."""
    escaped = systemd_specifiers_escaped(arg)
    if not arg or SYSTEMD_SPECIAL & set(arg):
        return '"' + escaped.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return escaped


def service_unit(
    python: str, project_dir: Path, prefixes: Sequence[str], port: int, allowed_hosts: Sequence[str]
) -> str:
    """A systemd user unit that runs ``serve`` from ``project_dir`` and restarts it if it fails."""
    args = [python, "-m", "repro.dashboard", "serve"]
    args += [word for prefix in prefixes for word in ("--prefix", prefix)]
    args += ["--port", str(port)]
    args += [word for host in allowed_hosts for word in ("--allowed-host", host)]
    return f"""[Unit]
Description=repro dashboard (read-only, 127.0.0.1:{port})

[Service]
WorkingDirectory={systemd_specifiers_escaped(str(project_dir))}
ExecStart={" ".join(systemd_word(arg) for arg in args)}
Restart=on-failure

[Install]
WantedBy=default.target
"""


@click.group()
def main() -> None:
    """The live dashboard."""


@main.command()
@click.option(
    "--prefix",
    "prefixes",
    multiple=True,
    help=PREFIX_HELP,
)
@click.option("--port", type=click.IntRange(min=1, max=65535), default=DEFAULT_PORT, show_default=True)
@click.option("--allowed-host", "allowed_hosts", multiple=True, help=ALLOWED_HOST_HELP)
def serve(prefixes: tuple[str, ...], port: int, allowed_hosts: tuple[str, ...]) -> None:
    """Serve the dashboard on this machine until stopped."""
    sources = sources_for(prefixes, Path.cwd())
    server = make_server(sources, port, frozenset(allowed_hosts))
    click.echo(f"Dashboard: http://{HOST}:{port}/ reading {', '.join(sources.prefixes)}")
    click.echo(f"Share it on your tailnet with: tailscale serve --bg {port}")
    if not allowed_hosts:
        click.echo("and restart this with --allowed-host MACHINE.TAILNET.ts.net, the name you open it by.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        click.echo("Stopped.")
    finally:
        server.server_close()


@main.command("install-service")
@click.option("--prefix", "prefixes", multiple=True, help=PREFIX_HELP)
@click.option("--port", type=click.IntRange(min=1, max=65535), default=DEFAULT_PORT, show_default=True)
@click.option(
    "--unit-dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=DEFAULT_UNIT_DIR,
    show_default=True,
    help="Where systemd looks for user units.",
)
@click.option("--allowed-host", "allowed_hosts", multiple=True, help=ALLOWED_HOST_HELP)
def install_service(prefixes: tuple[str, ...], port: int, unit_dir: Path, allowed_hosts: tuple[str, ...]) -> None:
    """Write a systemd user unit that keeps the dashboard running; print how to start and share it."""
    sources = sources_for(prefixes, Path.cwd())
    unit_dir.mkdir(parents=True, exist_ok=True)
    path = unit_dir / f"{UNIT_NAME}.service"
    path.write_text(service_unit(sys.executable, Path.cwd(), sources.prefixes, port, allowed_hosts))
    click.echo(f"Wrote {path}. Start it now and at every login with:")
    click.echo(f"  systemctl --user enable --now {UNIT_NAME}")
    click.echo("Share it on your tailnet (only devices you have let in can reach it) with:")
    click.echo(f"  tailscale serve --bg {port}")
    if not allowed_hosts:
        click.echo("and install again with --allowed-host MACHINE.TAILNET.ts.net, the name you open it by.")


if __name__ == "__main__":
    main()
