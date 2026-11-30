# RLContainShield Python requirements

This file documents the Python environment for RLContainShield. Dependency
constraints in `pyproject.toml` are the installable source of truth.
`requirements-lock.txt` pins the resolved runtime and development environment
for repeatable setup and deliberately contains no machine-specific editable
install path.

## Supported environment

- Python 3.12 or later
- Windows PowerShell for the commands below
- Git

Docker is not required. Ollama is only needed for the optional Qwen features;
it is an external service and is not a Python package dependency.

## Runtime dependencies

These are installed with the project and include the packages used by the
simulation, RL environments, analysis, and report generation:

| Package | Supported version |
| --- | --- |
| `cryptography` | `>=42,<47` |
| `gymnasium` | `>=0.29,<0.30` |
| `httpx` | `>=0.27,<1` |
| `matplotlib` | `>=3.10,<4` |
| `numpy` | `>=2.3,<3` |
| `pydantic` | `>=2.7,<3` |
| `PyYAML` | `>=6,<7` |
| `python-docx` | `>=1.1,<2` |

## Development dependencies

The `dev` extra installs the tools used for tests, linting, and type checking:

| Package | Supported version |
| --- | --- |
| `mypy` | `>=1.10,<2` |
| `pytest` | `>=8,<9` |
| `ruff` | `>=0.5,<1` |

## Create the RL virtual environment

Run these commands from the repository root. They create `.venv-rl`, install
the pinned runtime and development dependencies, then install the project in
editable mode:

```powershell
py -3.12 -m venv .venv-rl
.\.venv-rl\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv-rl\Scripts\python.exe -m pip install --no-deps -e .
```

Check that Python imports the working copy:

```powershell
.\.venv-rl\Scripts\python.exe -c "import containshield; print(containshield.__file__)"
```

The printed path should be under this repository's `src\containshield`
directory. To verify the development tools:

```powershell
.\.venv-rl\Scripts\python.exe -m pytest -q
.\.venv-rl\Scripts\python.exe -m ruff check .
.\.venv-rl\Scripts\python.exe -m mypy src scripts
```
