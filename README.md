# ue5-unpacker

A Python pipeline that orchestrates several upstream UE5 reverse-engineering
tools (`jmap_dumper`, `minidump-extractor`, `binfold`, `patternsleuth`) and
Sysinternals ProcDump. Each Rust tool is built via `cargo install` into
`vendor/<tool>/bin/`; this project itself contains no Rust source.

## Prerequisites

- **Rust** (stable, edition 2024 / 1.85+) — needed only by `install-tools` to
  build the vendored binaries.
- **Visual Studio Build Tools** with the C++ workload (MSVC `link.exe`).
  Install from <https://visualstudio.microsoft.com/visual-cpp-build-tools/>.
- **uv** for Python tooling. Install from
  <https://docs.astral.sh/uv/getting-started/installation/>.

## First-time setup

From a **Developer Command Prompt for VS** (so MSVC is on PATH):

```
# Python venv + deps
uv sync

# Download the unreal.fold data file (~1.9 GB)
uv run scripts/download_data.py

# Build and install the vendored Rust tools into vendor/<tool>/bin/
uv run scripts/pipeline.py install-tools
```

After this, the project is ready. To **update** any vendored tool later, rerun
`pipeline.py install-tools --force`.

## Pipeline commands

```bash
uv run scripts/pipeline.py install-tools [--force]
uv run scripts/pipeline.py dump <process> <output.dmp>
uv run scripts/pipeline.py extract <dump.dmp> <output.exe>
uv run scripts/pipeline.py analyze <exe> [--database <unreal.fold>]
uv run scripts/pipeline.py patternsleuth <patternsleuth-args...>
uv run scripts/pipeline.py jmap <dump.dmp> <output.usmap> [--env-file <.env>]
uv run scripts/pipeline.py all <process>
```

`dump` requires Administrator privileges. Open a Developer Command Prompt as
Admin (right-click -> Run as Administrator) before running anything that
invokes `dump`.

## End-to-end workflow

The full flow against a running game (using `AION2.exe` as the example —
substitute your own process name):

### 1. Dump the running process

Requires Administrator. ProcDump's `-r` mode clones the process so the dump
runs without freezing the game.

```powershell
uv run scripts/pipeline.py dump AION2.exe out\AION2\AION2.dmp
```

Produces a full memory minidump (typically several GB).

### 2. Extract the game executable from the dump

Pulls the game's PE image out of the minidump.

```powershell
uv run scripts/pipeline.py extract out\AION2\AION2.dmp out\AION2\AION2.exe
```

Note that the on-disk filename (e.g. `AION2.exe`) often differs from the UE5
build-time name (e.g. `Aion2-Win64-Shipping.exe`) embedded in the PE's
CodeView debug record. The next two steps follow the embedded name.

### 3. Generate a PDB with binfold

Matches functions in the extracted exe against the `unreal.fold` database
(downloaded by `download_data.py`) and writes a PDB next to the exe.

```powershell
uv run scripts/pipeline.py analyze out\AION2\AION2.exe
```

Output: `out\AION2\Aion2-Win64-Shipping.pdb` (binfold uses the embedded PDB
name, not the input filename).

### 4. Generate a `.env` of UE5 addresses with patternsleuth

Patternsleuth scans the exe for known UE5 patterns and emits an `.env` file
of resolved addresses (e.g. `FNamePool`, `GUObjectArray`, `EngineVersion`)
that `jmap_dumper` consumes. Drop the resulting `.env` next to the dump:

```
out/AION2/.env
```

### 5. Dump reflection data with jmap

Loads the `.env` into the subprocess environment and runs `jmap_dumper`.
Output format is chosen by extension — `.usmap`, `.jmap`, `.jmap.gz`, or
`.h`/`.hpp`.

```powershell
uv run scripts/pipeline.py jmap out\AION2\AION2.dmp out\AION2\AION2.usmap
```

The default `--env-file` is `.env` next to the dump; pass `--env-file` to
override.

### Final outputs (under `out/<game>/`)

| File | Source | Purpose |
|---|---|---|
| `<game>.dmp` | `dump` | Full process minidump |
| `<game>.exe` | `extract` | Game PE pulled from the dump |
| `<build-name>.pdb` | `analyze` | Symbolicated PDB for disassemblers |
| `.env` | (manual / patternsleuth) | UE5 address constants |
| `<game>.usmap` | `jmap` | Unreal reflection data (USMAP format) |

## Layout

```
.
├── pyproject.toml          # uv-managed Python project (gdown, click)
├── scripts/
│   ├── download_data.py    # Fetches data files from Google Drive
│   └── pipeline.py         # Pipeline CLI (install-tools, dump, extract, ...)
├── vendor/
│   ├── procdump/           # Sysinternals ProcDump (committed)
│   ├── jmap/               # cargo-installed (gitignored)
│   ├── minidump-extractor/ # cargo-installed (gitignored)
│   ├── binfold/            # cargo-installed (gitignored)
│   └── patternsleuth/      # cargo-installed (gitignored)
├── data/                   # Large data files (gitignored, downloaded)
└── out/                    # Pipeline outputs (gitignored)
```

## Adding a vendored Rust tool

Append a `(git_url, package_or_None, dir_name)` entry to `RUST_TOOLS` in
`scripts/pipeline.py`. Use `None` for the package when the repo has a single
binary; otherwise specify the package containing the binary you want. Then
re-run `pipeline.py install-tools`.

## Adding a downloaded data asset

Append a `(file_id, filename)` tuple to `ASSETS` in
`scripts/download_data.py` and re-run the script.
