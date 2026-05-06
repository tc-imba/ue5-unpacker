"""ue5-unpacker pipeline CLI.

A click group with one command per pipeline step plus an `all` command that
chains them. Vendored Rust tools are built locally with `cargo install` (see
the `install-tools` command); they live under `vendor/<tool>/bin/`.

Run with: `uv run scripts/pipeline.py <command> [options]`
"""

from __future__ import annotations

import os
import pathlib
import subprocess

import click

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
VENDOR = PROJECT_ROOT / "vendor"
PROCDUMP = VENDOR / "procdump" / "procdump64.exe"
MINIDUMP_EXTRACTOR = VENDOR / "minidump-extractor" / "bin" / "minidump-extractor.exe"
BINFOLD = VENDOR / "binfold" / "bin" / "binfold.exe"
PATTERNSLEUTH = VENDOR / "patternsleuth" / "bin" / "patternsleuth.exe"
JMAP_DUMPER = VENDOR / "jmap" / "bin" / "jmap_dumper.exe"
DEFAULT_DATABASE = PROJECT_ROOT / "data" / "unreal.fold"

# (git_url, package_or_None, install_dir_name)
RUST_TOOLS: list[tuple[str, str | None, str]] = [
    ("https://github.com/trumank/jmap", "jmap_dumper", "jmap"),
    ("https://github.com/trumank/minidump-extractor", None, "minidump-extractor"),
    ("https://github.com/trumank/binfold", None, "binfold"),
    ("https://github.com/trumank/patternsleuth", "patternsleuth_cli", "patternsleuth"),
]


def run(cmd: list[str | pathlib.Path], **kwargs) -> None:
    str_cmd = [str(c) for c in cmd]
    click.echo(f"[run] {' '.join(str_cmd)}")
    result = subprocess.run(str_cmd, **kwargs)
    if result.returncode != 0:
        raise click.ClickException(
            f"`{pathlib.Path(str_cmd[0]).name}` exited with code {result.returncode}"
        )


def require(path: pathlib.Path) -> None:
    if not path.is_file():
        raise click.ClickException(
            f"missing tool: {path} — run `pipeline.py install-tools` first"
        )


def parse_env_file(path: pathlib.Path) -> dict[str, str]:
    """Parse a simple .env file (KEY=VALUE lines, # comments, optional quotes)."""
    env: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        env[key.strip()] = val
    return env


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
def cli() -> None:
    """Build and run the ue5-unpacker pipeline tools."""


@cli.command("install-tools")
@click.option(
    "--force",
    is_flag=True,
    help="Reinstall even if the tool already exists.",
)
def install_tools(force: bool) -> None:
    """Install vendored Rust tools via `cargo install` into vendor/<tool>/."""
    for git_url, package, dir_name in RUST_TOOLS:
        target_dir = VENDOR / dir_name
        cmd = ["cargo", "install", "--git", git_url]
        if package is not None:
            cmd.append(package)
        cmd += ["--root", str(target_dir)]
        if force:
            cmd.append("--force")
        run(cmd, cwd=PROJECT_ROOT)


@cli.command()
@click.argument("process")
@click.argument(
    "output",
    type=click.Path(dir_okay=False, path_type=pathlib.Path),
)
def dump(process: str, output: pathlib.Path) -> None:
    """Dump PROCESS (name or PID) to OUTPUT using ProcDump -r (clone mode)."""
    if not PROCDUMP.is_file():
        raise click.ClickException(f"missing: {PROCDUMP}")
    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(PROCDUMP), "-accepteula", "-ma", "-r", process, str(output)]
    click.echo(f"[run] {' '.join(cmd)}")
    subprocess.run(cmd, check=False)
    if not output.is_file():
        raise click.ClickException(f"procdump did not produce {output}")
    click.echo(f"[ok] dump written to {output}")


@cli.command()
@click.argument(
    "dump_path",
    type=click.Path(exists=True, dir_okay=False, path_type=pathlib.Path),
)
@click.argument(
    "output_exe",
    type=click.Path(dir_okay=False, path_type=pathlib.Path),
)
def extract(dump_path: pathlib.Path, output_exe: pathlib.Path) -> None:
    """Extract a module (matched by OUTPUT_EXE filename) from DUMP_PATH."""
    require(MINIDUMP_EXTRACTOR)
    output_exe.parent.mkdir(parents=True, exist_ok=True)
    run([MINIDUMP_EXTRACTOR, dump_path, output_exe])


@cli.command()
@click.argument(
    "exe",
    type=click.Path(exists=True, dir_okay=False, path_type=pathlib.Path),
)
@click.option(
    "--database",
    "-d",
    type=click.Path(exists=True, dir_okay=False, path_type=pathlib.Path),
    default=DEFAULT_DATABASE,
    show_default=True,
    help="Path to unreal.fold database.",
)
def analyze(exe: pathlib.Path, database: pathlib.Path) -> None:
    """Analyze EXE with binfold and generate a PDB next to it."""
    require(BINFOLD)
    run([BINFOLD, "analyze", "--exe", exe, "--database", database, "--generate-pdb"])


@cli.command()
@click.argument(
    "dump_path",
    type=click.Path(exists=True, dir_okay=False, path_type=pathlib.Path),
)
@click.argument(
    "output",
    type=click.Path(dir_okay=False, path_type=pathlib.Path),
)
@click.option(
    "--env-file",
    type=click.Path(exists=True, dir_okay=False, path_type=pathlib.Path),
    help="Path to .env file with patternsleuth-discovered addresses "
    "(default: .env next to DUMP_PATH).",
)
def jmap(
    dump_path: pathlib.Path,
    output: pathlib.Path,
    env_file: pathlib.Path | None,
) -> None:
    """Run jmap_dumper on DUMP_PATH; OUTPUT extension picks the format
    (.jmap, .jmap.gz, .usmap, .h)."""
    require(JMAP_DUMPER)
    if env_file is None:
        env_file = dump_path.parent / ".env"
        if not env_file.is_file():
            raise click.ClickException(
                f"missing env file: {env_file} (use --env-file to override)"
            )
    env = os.environ.copy()
    extra = parse_env_file(env_file)
    env.update(extra)
    click.echo(f"[env] loaded {len(extra)} vars from {env_file}")
    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(JMAP_DUMPER), "--minidump", str(dump_path), str(output)]
    click.echo(f"[run] {' '.join(cmd)}")
    result = subprocess.run(cmd, env=env)
    if result.returncode != 0:
        raise click.ClickException(
            f"jmap_dumper exited with code {result.returncode}"
        )
    click.echo(f"[ok] wrote {output}")


@cli.command(
    name="patternsleuth",
    context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
)
@click.argument("args", nargs=-1, type=click.UNPROCESSED)
@click.pass_context
def patternsleuth_cmd(ctx: click.Context, args: tuple[str, ...]) -> None:
    """Run patternsleuth with passthrough ARGS (e.g. `... patternsleuth scan ...`)."""
    require(PATTERNSLEUTH)
    run([PATTERNSLEUTH, *args])


@cli.command(name="all")
@click.argument("process")
@click.option(
    "--workdir",
    type=click.Path(file_okay=False, path_type=pathlib.Path),
    help="Output directory (default: out/<stem>).",
)
@click.option(
    "--exe-name",
    help="Game exe filename used to pick the right module from the dump "
    "(default: <process> if it ends in .exe, else <process>.exe).",
)
@click.option(
    "--database",
    type=click.Path(dir_okay=False, path_type=pathlib.Path),
    default=DEFAULT_DATABASE,
    show_default=True,
)
@click.pass_context
def run_all(
    ctx: click.Context,
    process: str,
    workdir: pathlib.Path | None,
    exe_name: str | None,
    database: pathlib.Path,
) -> None:
    """Run dump + extract + analyze for PROCESS in sequence."""
    is_pid = process.isdigit()
    stem = f"pid{process}" if is_pid else pathlib.Path(process).stem
    if exe_name is None:
        exe_name = process if process.lower().endswith(".exe") else f"{process}.exe"
    if workdir is None:
        workdir = PROJECT_ROOT / "out" / stem
    workdir.mkdir(parents=True, exist_ok=True)

    dump_path = workdir / f"{stem}.dmp"
    ctx.invoke(dump, process=process, output=dump_path)

    extracted_exe = workdir / exe_name
    ctx.invoke(extract, dump_path=dump_path, output_exe=extracted_exe)

    ctx.invoke(analyze, exe=extracted_exe, database=database)

    click.secho(f"\n[done] outputs in {workdir}", fg="green")


if __name__ == "__main__":
    cli()
