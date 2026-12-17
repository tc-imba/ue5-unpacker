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
uv run scripts/pipeline.py dump <process> <output.dmp> [--no-clone]
uv run scripts/pipeline.py extract <dump.dmp> <output.exe>
uv run scripts/pipeline.py analyze <exe> [--database <unreal.fold>]
uv run scripts/pipeline.py patternsleuth <patternsleuth-args...>
uv run scripts/pipeline.py jmap <dump.dmp> <output.usmap> [--env-file <.env>]
uv run scripts/pipeline.py all <process> [--no-clone]
```

`dump` requires Administrator privileges. Open a Developer Command Prompt as
Admin (right-click -> Run as Administrator) before running anything that
invokes `dump`.

## End-to-end workflow

The full flow against a running game (using `Aion2.exe` as the example —
substitute your own process name):

### 1. Dump the running process

Requires Administrator. ProcDump's `-r` mode clones the process so the dump
runs without freezing the game.

```powershell
uv run scripts/pipeline.py dump Aion2.exe out\Aion2\Aion2.dmp
```

Produces a full memory minidump (typically several GB).

If clone mode fails (for example, with `Target process no longer running` and
`0x800707D1` while the game is still running), try a direct capture:

```powershell
uv run scripts/pipeline.py dump ArcheAgeChronicles.exe out\ArcheAgeChronicles\ArcheAgeChronicles.dmp --no-clone
```

`--no-clone` omits ProcDump's `-r` flag and may pause the game while the dump
is written. It is also available on `all`. This is a diagnostic alternative;
the error alone does not identify the cause or guarantee direct capture will
succeed. Check that the target is still running and use an Administrator shell.

Check first that the process you name is the real UE5 image and not a launcher
shim. Some builds ship a small stub that spawns the actual engine process, in
which case dumping the stub yields no `FNamePool`/`GUObjectArray` at all:

```powershell
Get-CimInstance Win32_Process -Filter "Name='Game.exe'" |
  Select-Object ProcessId,ParentProcessId,CommandLine
```

A stub is obvious from its tiny working set and from the child process holding
the `.uproject` argument — dump the child. For example `UnrealCombatDemo.exe`
(7 MB) is only a launcher for `UnrealGame.exe` (2.2 GB), which is the process
worth dumping.

### 2. Extract the game executable from the dump

Pulls the game's PE image out of the minidump.

```powershell
uv run scripts/pipeline.py extract out\Aion2\Aion2.dmp out\Aion2\Aion2.exe
```

Note that the on-disk filename (e.g. `Aion2.exe`) often differs from the UE5
build-time name (e.g. `Aion2-Win64-Shipping.exe`) embedded in the PE's
CodeView debug record. The next two steps follow the embedded name.

### 3. Generate a PDB with binfold

Matches functions in the extracted exe against the `unreal.fold` database
(downloaded by `download_data.py`) and writes a PDB next to the exe.

```powershell
uv run scripts/pipeline.py analyze out\Aion2\Aion2.exe
```

Output: `out\Aion2\Aion2-Win64-Shipping.pdb` (binfold uses the embedded PDB
name, not the input filename).

### 4. Generate a `.env` of UE5 addresses with patternsleuth

Patternsleuth scans the exe for known UE5 patterns and emits an `.env` file
of resolved addresses (e.g. `FNamePool`, `GUObjectArray`, `EngineVersion`)
that `jmap_dumper` consumes. Drop the resulting `.env` next to the dump:

```
out/Aion2/.env
```

### 5. Dump reflection data with jmap

Loads the `.env` into the subprocess environment and runs `jmap_dumper`.
Output format is chosen by extension — `.usmap`, `.jmap`, `.jmap.gz`, or
`.h`/`.hpp`.

```powershell
uv run scripts/pipeline.py jmap out\Aion2\Aion2.dmp out\Aion2\Aion2.usmap
```

The default `--env-file` is `.env` next to the dump; pass `--env-file` to
override.

### Build layout quirks

Engine version alone does not pin down struct layout: individual builds shift
fields around, so two different UE 5.1 games can need different layouts. These
are opt-in `.env` booleans (set to `1`) rather than version checks, because a
version check would misfire on every other build of the same version:

| `.env` key | jmap flag | Symptom when it is wrong |
|---|---|---|
| `ENUM_EXTRA_FIELD` | `--enum-extra-field` | `Invalid ECppForm discriminant: N` |
| `STATS` | `--stats` | `unexpected null ptr` / `out of range integral type conversion` |
| `CASE_PRESERVING` | `--case-preserving` | `invalid utf-8 sequence` |
| `PACK_FUOBJECT_ITEM` | `--pack-fuobject-item` | `Only read 0/8 bytes starting at address ...` |
| `CHUNKED_ARRAY_COUNTS_FIRST` | `--chunked-array-counts-first` | `Only read 0/8 bytes` at a small two-int address like `0x300000041` (chunk counts read as the `Objects` pointer) |
| `USTRUCT_EXTRA_MAP` | `--ustruct-extra-map` | dies on the first `UClass` (`/Script/CoreUObject:Object`) |
| `FFIELD_NEXT_FIRST` | `--ffield-next-first` | property owner/next chain read swapped |
| `FFIELDCLASS_REORDERED` | `--ffieldclass-reordered` | garbage read via `FFieldClass` (e.g. `0x200000004d000018`) |

`STATS`, `EDITOR` and `FUOBJECT_FLAGS_REFCOUNT` are upstream jmap flags; the
rest come from the `tc-imba/jmap` fork that `install-tools` builds.

Known so far: Palworld's modified 5.1 needs `ENUM_EXTRA_FIELD`; the stock 5.1
packaged Development build of UnrealCombatDemo needs `STATS` (its
`FUObjectItem` carries a trailing `StatID`, making the stride `0x20`, not
`0x18`); Aion2 (5.3) needs none; Phantom Blade Zero's custom 5.7
(`CL-301524_JKS-17219`) needs `CHUNKED_ARRAY_COUNTS_FIRST`,
`USTRUCT_EXTRA_MAP`, `FFIELD_NEXT_FIRST` and `FFIELDCLASS_REORDERED`.

To diagnose a new build, note that `jmap_dumper` dumps objects concurrently, so
the last `-v` line printed is *not* the object that failed. Force sequential
order first, then compare the reported layout against the dump:

```powershell
$env:JMAP_CONCURRENCY=1   # then run jmap with -v
```

`out/UnrealCombatDemo/probe_mem.py` is a standalone minidump reader for exactly
this: it walks `GUObjectArray` and prints `InternalIndex` per slot. The index is
contiguous (`0,1,2,...`) only at the correct `FUObjectItem` stride, which
identifies the stride without needing symbols.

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

Append a `(git_url, branch_or_None, package_or_None, dir_name)` entry to `RUST_TOOLS` in
`scripts/pipeline.py`. Use `None` for the branch to track the default branch,
and `None` for the package when the repo has a single binary; otherwise specify the package containing the binary you want. Then
re-run `pipeline.py install-tools`.

## Adding a downloaded data asset

Append a `(file_id, filename)` tuple to `ASSETS` in
`scripts/download_data.py` and re-run the script.

### Rebuilding on a different PC

Use an x64 Visual Studio Developer Command Prompt with the C++ workload, Rust
MSVC and uv. Run `uv sync --locked` first. For a local jmap checkout run
`build_jmap.bat <path-to-jmap>` from this directory. The default is a sibling
jmap-patch checkout. For the original installed toolchain use the revisions
below with cargo install --locked --git URL --rev SHA and the corresponding
vendor root instead of building from a moving branch.

| Root | Repository | Revision | Package |
| --- | --- | --- | --- |
| vendor/jmap | tc-imba/jmap | 904cd0602d78501497dea29c909023b3a7c4b347 | jmap_dumper |
| vendor/minidump-extractor | trumank/minidump-extractor | 56449d9f3075e0220c4877a2859b12758fd1dd9a | default |
| vendor/binfold | trumank/binfold | 04e42b15b1b5665bbdf84460934e95ac82d60dbd | default |
| vendor/patternsleuth | trumank/patternsleuth | da8bfe4c5a464be0ef225c2c9a6ccaa2d9284018 | patternsleuth_cli |

Back up build-specific mappings and overrides privately. Never commit memory
dumps, local profiles or keys. Verify mappings against the matching client build.
