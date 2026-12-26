# Installation

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- Home Assistant (any integration) for `audit`, `rename-*`, `replace-device`, `recreate-entity-ids`, `stale` and `undo`
- ZHA and the Zigbee2MQTT add-on, only for the `migrate` wizards

## Confirmed Working

**Platform**

| | |
|---|---|
| OS | Linux, macOS, Windows 11 |

**Software**

| | Version |
|---|---|
| Home Assistant OS | 2026.2.3 |
| HA Supervisor | 2026.02.2 |
| HA install type | HA OS |
| Zigbee2MQTT | 2.8.0-1 |
| Python | 3.12, 3.13, 3.14 |

Running a different version? [Submit a compatibility report](https://github.com/nordstad/zigporter/issues/new?template=compatibility_report.md) to let us know.

## Install via uv

```bash
uv tool install zigporter
```

## Install via pip

```bash
pip install zigporter
```

## Install via Homebrew (macOS)

Shell completions are installed automatically — no post-install steps required.

```zsh
brew tap nordstad/zigporter
brew install zigporter
```

## Install from source

```bash
git clone https://github.com/nordstad/zigporter.git
cd zigporter
uv sync
uv run zigporter --help
```

## Verify installation

```bash
zigporter --version
zigporter --help
```
