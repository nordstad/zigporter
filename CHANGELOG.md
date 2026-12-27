# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.0.1] - 2026-12-27

### Changed

- `zigporter audit` now lists entities with a similar name for a missing reference (`similar:`, and `similar` in `--json`), says what `missing`, `orphaned` and `disabled` mean and how to fix each, and where to edit by hand. `--fix` now offers a choice between the suggestion, the similar names and "Skip" for each missing reference, and ends with a recap of what it could not change (#227)

## [2.0.0] - 2026-12-26

### Added

- `zigporter recreate-entity-ids` renames entities to the IDs Home Assistant would generate today, and rewrites every reference in automations, scripts, scenes, dashboards and helpers, which HA's own "Recreate entity IDs" action does not. Pick a scope with `--device`, `--area`, `--entity` or `--all`, narrow it with `--domain`, and protect IDs you chose yourself with `--exclude <glob>`. Renames that cannot be done (an ID that is taken, two entities wanting the same ID, cycles) are skipped and listed; chains are done in order. It shows the plan first; `--apply` writes without asking, `--json` prints the plan, and `zigporter undo` reverses it (#227)
- `zigporter replace-device <old> <new>` moves everything that depends on one device over to another, for any integration: it pairs the entities of the two devices (shared key, device class, or the only one left in a domain; never a guess), rewrites every reference in automations, scripts, scenes, dashboards and helpers, and copies area, labels, names, aliases and icons the new device lacks. Entities with no partner can be paired by hand (`--map old=new`) or left out (`--skip-unmatched`); `--keep-ids` gives the new entities the old IDs instead; `--remove-old` removes the old device (not undoable); `--json` prints the plan. The old device is left alone by default, and `zigporter undo` reverses the change (#227)
- `rename-entity`, `rename-device`, `fix-device` and both migrate wizards record every change they make in `~/.config/zigporter/history`, and the new `zigporter history` command lists them (`--json` for scripts). Removing a device or deleting an entity is recorded as irreversible. This is the start of the undo log (#227)
- `zigporter undo [id]` reverses a recorded change, last step first (latest by default; `--dry-run` previews it). Anything edited in HA since is skipped unless you pass `--force`; it asks before changing anything unless you pass `--yes`. Removing a device or deleting an entity cannot be undone (#227)
- `stale` stores your decisions in Home Assistant as device labels (`zigporter:stale`, `zigporter:ignored`, `zigporter:suppressed`), so they show in the HA UI and follow you across machines. Decisions saved in `stale.json` are written to HA once on the first interactive run; notes and first-seen times stay local (#226)
- `zigporter audit` finds references to entities and devices that do not exist, in automations, scripts, scenes, dashboards and helpers. It is read-only. A reference is broken when the entity is in no registry and has no state, or the device is not in the device registry; references to disabled entities and to entities whose integration is gone are listed as warnings. It prints what it could not read (items defined in YAML, YAML-mode dashboards). `--json` prints everything and `--fail-on-broken` exits with code 2 for CI (`--include-warnings` counts the warnings too) (#227)
- `zigporter audit` suggests a replacement when exactly one existing entity could have taken a missing one's place (the same ID with a numeric suffix or an area prefix, or the base ID of a `_2` reference), and `--fix` applies the suggestions you accept, one question each. It needs a terminal, writes every config once and records the change, so `zigporter undo` reverses it. IDs quoted inside Jinja2 templates are listed, not patched (#227)
- An agent skill for Claude Code, OpenCode and other agents that read `SKILL.md` files: `skills/zigporter/SKILL.md` tells an agent how to drive `audit`, `replace-device`, `recreate-entity-ids`, `stale`, `history` and `undo` through their `--json` and headless modes, plan first and write only after you agree. No MCP server is needed; see the guide (#227)

### Removed

- **Breaking:** the `network-map` command, its SVG renderer and the `svgwrite` dependency. The network map now lives in the [Zigporter Home Assistant integration](https://github.com/nordstad/zigporter-ha), which shows it as a live Lovelace card. The `Z2M_NETWORK_MAP_TIMEOUT` setting is gone with it (#227)

### Fixed

- On Home Assistant 2026.12 `rename-entity`, `rename-device`, `replace-device`, `recreate-entity-ids`, `stale`, `inspect`, `export` and `undo` never saw automations, scripts or scenes: the WebSocket commands they used no longer exist, and the error was swallowed. They are now read and saved over the REST API. Items defined in YAML cannot be read; the plan commands now say how many were not scanned (`not_scanned` in `--json`) instead of skipping them silently. If you renamed entities with an earlier version, references in automations, scripts and scenes were not updated (#259)

## [1.6.0] - 2026-12-26

### Added

- `stale` shows the automations, scripts, scenes, dashboards and helpers that reference a device before you remove it (#226)
- `stale` shows how long each device has been offline, taken from Home Assistant's recorder history (`9d+` means at least that long), and `--offline-for 14d` lists only devices offline at least that long (#226)
- `stale --json` prints offline devices (status, `offline_since`, `offline_exact`, dependents) as JSON for scripts and agents (#226)

### Changed

- `list-z2m` and the migration wizard now show the real device type (`Router`/`EndDevice`) and power source on Z2M 2.x, read from Z2M's retained `bridge/devices` MQTT message; previously every device was shown as `EndDevice` (#229)
- `stale` ignores diagnostic and config entities when deciding whether a device is offline, so a device whose diagnostic entity keeps reporting is still detected (#226)

## [1.5.0] - 2026-12-25

### Changed

- chore(deps-dev): bump ruff from 0.15.14 to 0.15.15 (#116)
- chore(deps): bump typer from 0.26.2 to 0.26.7 (#115)
- chore(deps-dev): bump mkdocstrings-python from 2.0.3 to 2.0.4 (#120)
- chore(deps-dev): bump ruff from 0.15.15 to 0.15.16 (#119)
- chore(deps-dev): bump zensical from 0.0.43 to 0.0.45 (#118)
- chore(deps): bump codecov/codecov-action from 6 to 7 (#117)
- chore(deps-dev): bump ruff from 0.15.16 to 0.15.17 (#122)
- chore(deps-dev): bump pytest from 9.0.3 to 9.1.0 (#121)
- chore(deps): bump actions/checkout from 6 to 7 (#124)
- chore(deps): bump cryptography from 46.0.7 to 48.0.1 (#123)
- chore(deps): bump typer from 0.26.7 to 0.26.8 (#130)
- chore(deps-dev): bump ruff from 0.15.17 to 0.15.20 (#129)
- chore(deps-dev): bump pytest from 9.1.0 to 9.1.1 (#128)
- chore(deps-dev): bump zensical from 0.0.45 to 0.0.46 (#126)
- chore(deps-dev): bump mkdocstrings-python from 2.0.4 to 2.0.5 (#125)
- chore(deps-dev): bump zensical from 0.0.46 to 0.0.47 (#131)
- chore(deps-dev): bump zensical from 0.0.47 to 0.0.50 (#135)
- chore(deps): bump websockets from 16.0 to 16.1 (#134)
- chore(deps-dev): bump ruff from 0.15.20 to 0.15.21 (#133)
- chore(deps-dev): bump mkdocstrings from 1.0.4 to 1.0.6 (#132)
- chore(deps): bump websockets from 16.1 to 16.1.1 (#139)
- chore(deps): bump pymdown-extensions from 10.21.3 to 11.0 (#140)
- chore(deps): bump typer from 0.26.8 to 0.27.0 (#138)
- chore(deps-dev): bump zensical from 0.0.50 to 0.0.51 (#137)
- chore(deps-dev): bump ruff from 0.15.21 to 0.15.22 (#136)
- chore(deps-dev): bump twine from 6.2.0 to 7.0.0 (#143)
- chore(deps-dev): update uv-build requirement from <0.12.0,>=0.9.26 to >=0.9.26,<0.13.0 (#141)
- chore(deps-dev): bump ruff from 0.15.22 to 0.16.0 (#142)
- chore(deps): bump pymdown-extensions from 11.0 to 11.0.1 (#148)
- chore(deps-dev): bump zensical from 0.0.51 to 0.0.52 (#147)
- chore(deps): bump websockets from 16.1.1 to 17.0.1 (#146)
- chore(deps-dev): bump ruff from 0.16.0 to 0.16.1 (#145)
- chore(deps): bump cryptography from 48.0.1 to 50.0.0 (#144)
- chore(deps): bump typer from 0.27.0 to 0.27.1 (#151)
- chore(deps-dev): bump zensical from 0.0.52 to 0.0.53 (#150)
- chore(deps-dev): bump ruff from 0.16.1 to 0.16.2 (#149)
- chore(deps-dev): bump zensical from 0.0.53 to 0.0.54 (#153)
- chore(deps-dev): bump ruff from 0.16.2 to 0.16.3 (#152)
- chore(deps-dev): bump zensical from 0.0.54 to 0.0.57 (#158)
- chore(deps-dev): bump pygments from 2.20.0 to 2.21.0 (#157)
- chore(deps-dev): bump ruff from 0.16.3 to 0.16.4 (#156)
- chore(deps-dev): bump mkdocstrings-python from 2.0.5 to 2.0.7 (#155)
- chore(deps): bump python-dotenv from 1.2.2 to 1.2.3 (#154)
- chore(deps): bump websockets from 17.0.1 to 17.1 (#162)
- chore(deps): bump pydantic from 2.13.4 to 2.13.5 (#161)
- chore(deps): bump typer from 0.27.1 to 0.27.2 (#160)
- chore(deps-dev): bump ruff from 0.16.4 to 0.16.5 (#159)
- chore(deps-dev): bump zensical from 0.0.57 to 0.0.59 (#165)
- chore(deps-dev): bump ruff from 0.16.5 to 0.16.6 (#164)
- chore(deps-dev): bump mkdocstrings-python from 2.0.7 to 2.0.8 (#163)
- chore(deps-dev): bump ruff from 0.16.6 to 0.16.7 (#167)
- chore(deps-dev): bump zensical from 0.0.59 to 0.0.61 (#166)
- chore(deps): bump anyio from 4.12.1 to 4.14.2 (#168)
- chore(deps-dev): bump ruff from 0.16.7 to 0.16.8 (#170)
- chore(deps-dev): bump zensical from 0.0.61 to 0.0.63 (#169)
- chore(deps-dev): bump zensical from 0.0.63 to 0.0.65 (#173)
- chore(deps-dev): bump mkdocstrings-python from 2.0.8 to 2.0.9 (#172)
- chore(deps-dev): bump ruff from 0.16.8 to 0.16.9 (#171)
- chore(deps-dev): bump pytest-mock from 3.15.1 to 3.16.0 (#178)
- chore(deps): bump urllib3 from 2.7.0 to 2.8.0 (#179)
- chore(deps): bump websockets from 17.1 to 17.2 (#177)
- chore(deps): bump python-dotenv from 1.2.3 to 1.2.4 (#176)
- chore(deps-dev): bump zensical from 0.0.65 to 0.0.67 (#175)
- chore(deps-dev): bump ruff from 0.16.9 to 0.16.10 (#174)
- chore(deps-dev): bump mkdocstrings from 1.0.6 to 1.0.7 (#184)
- chore(deps): bump pydantic from 2.13.5 to 2.14.1 (#183)
- chore(deps): bump typer from 0.27.2 to 0.27.3 (#182)
- chore(deps-dev): update uv-build requirement from <0.13.0,>=0.9.26 to >=0.9.26,<0.14.0 (#181)
- chore(deps-dev): bump zensical from 0.0.67 to 0.0.69 (#180)
- chore(deps-dev): bump zensical from 0.0.69 to 0.0.71 (#187)
- chore(deps): bump certifi from 2026.1.4 to 2026.10.19 (#188)
- chore(deps-dev): bump ruff from 0.16.10 to 0.17.1 (#186)
- chore(deps-dev): bump pytest-mock from 3.16.0 to 3.17.0 (#185)
- chore(deps): bump websockets from 17.2 to 17.3 (#193)
- chore(deps-dev): bump mkdocstrings-python from 2.0.9 to 2.0.10 (#192)
- chore(deps-dev): bump ruff from 0.17.1 to 0.17.2 (#191)
- chore(deps-dev): bump zensical from 0.0.71 to 0.0.72 (#189)
- chore(deps-dev): bump pytest from 9.1.1 to 9.2.0 (#194)
- chore(deps-dev): bump pytest-asyncio from 1.4.0 to 1.4.1 (#199)
- chore(deps-dev): bump ruff from 0.17.2 to 0.17.3 (#197)
- chore(deps-dev): bump zensical from 0.0.72 to 0.0.74 (#196)
- chore(deps): bump pydantic from 2.14.1 to 2.14.2 (#198)
- chore(deps): bump websockets from 17.3 to 17.4 (#195)
- chore(deps): bump typer from 0.27.3 to 0.28.0 (#204)
- chore(deps): bump pydantic from 2.14.2 to 2.14.3 (#203)
- chore(deps-dev): bump zensical from 0.0.74 to 0.1.0 (#202)
- chore(deps-dev): bump ruff from 0.17.3 to 0.17.4 (#201)
- chore(deps-dev): bump pytest-asyncio from 1.4.1 to 1.4.1.post1 (#200)
- chore(deps): bump typer from 0.28.0 to 0.29.1 (#209)
- chore(deps-dev): bump pytest-asyncio from 1.4.1.post1 to 1.5.0 (#206)
- chore(deps-dev): bump ruff from 0.17.4 to 0.17.5 (#208)
- chore(deps-dev): bump zensical from 0.1.0 to 0.1.1 (#207)
- chore(deps-dev): bump mkdocstrings-python from 2.0.10 to 2.0.11 (#205)
- chore(deps): bump typer from 0.29.1 to 0.29.2 (#213)
- chore(deps-dev): bump zensical from 0.1.1 to 0.1.3 (#212)
- chore(deps): bump pydantic from 2.14.3 to 2.14.4 (#211)
- chore(deps-dev): bump ruff from 0.17.5 to 0.17.6 (#210)
- chore(deps): bump httpx from 0.28.1 to 0.29.0 (#216)
- chore(deps): bump typer from 0.29.2 to 0.29.3 (#215)
- chore(deps-dev): bump zensical from 0.1.3 to 0.1.4 (#214)
- chore(deps-dev): bump zensical from 0.1.4 to 0.1.5 (#217)
- chore(deps-dev): bump ruff from 0.17.6 to 0.17.7 (#219)
- chore(deps-dev): bump zensical from 0.1.5 to 0.1.6 (#218)
- chore(deps-dev): bump zensical from 0.1.6 to 0.1.7 (#224)
- chore(deps): bump typer from 0.29.3 to 0.29.5 (#223)
- chore(deps-dev): bump ruff from 0.17.7 to 0.17.8 (#222)
- chore(deps-dev): update uv-build requirement from <0.14.0,>=0.9.26 to >=0.9.26,<0.15.0 (#221)
- chore(deps): bump docutils from 0.22.4 to 0.23.1 (#220)
- chore: bump version to 1.5.0 (#230)
- `inspect` now searches all integrations by default (was ZHA only); use `--backend zha` for the old behaviour (#225)
- `network-map` and the `migrate` re-pair flow print a deprecation notice to stderr (#225)

### Fixed

- fix: identity-based entity matching, check/inspect defaults, deprecation notices (#225) (#228)
- `check` reports a missing ZHA setup as a non-blocking warning instead of a failure (#225)
- migrate (both directions) and `fix-device` now also restore original entity IDs when HA's area-prefixed naming means the new IDs differ without a `_2`/`_3` suffix (#225)

## [1.4.2] - 2026-05-31

### Changed

- chore(deps-dev): bump ruff from 0.15.10 to 0.15.14 (#98, #101, #110, #113)
- chore(deps): bump pydantic from 2.13.0 to 2.13.4 (#99, #106)
- chore(deps-dev): bump mkdocstrings from 1.0.3 to 1.0.4 (#97)
- chore(deps-dev): bump zensical from 0.0.34 to 0.0.43 (#102, #104, #107, #111)
- chore(deps): bump urllib3 from 2.6.3 to 2.7.0 (#105)
- chore(deps): bump typer from 0.24.1 to 0.26.2 (#103, #112)
- chore(deps): bump idna from 3.11 to 3.15 (#109)
- chore(deps): bump pymdown-extensions from 10.21.2 to 10.21.3 (#108)
- chore(deps-dev): bump pytest-asyncio from 1.3.0 to 1.4.0 (#114)
- Configure Dependabot to allow version updates beyond security patches

### Fixed

- fix(ci): regenerate homebrew resource stanzas on each release
- fix(docs): use absolute path for demo iframe to avoid zensical rewrite bug

### Documentation

- docs: add cross-references to zigporter-hacs companion integration


## [1.4.1] - 2026-04-22

### Changed

- chore(deps): bump cryptography from 46.0.5 to 46.0.6 (#82)
- chore(deps-dev): bump ruff from 0.15.7 to 0.15.8 (#85)
- chore(deps-dev): bump zensical from 0.0.29 to 0.0.30 (#84)
- chore(deps): bump pygments from 2.19.2 to 2.20.0 (#83)
- chore(deps): bump actions/github-script from 8 to 9 (#91)
- chore(deps-dev): bump ruff from 0.15.8 to 0.15.9 (#89)
- chore(deps-dev): bump pytest from 9.0.2 to 9.0.3 (#86)
- chore(deps): bump cryptography from 46.0.6 to 46.0.7 (#90)
- chore(deps-dev): bump respx from 0.22.0 to 0.23.0 (#88)
- chore(deps): bump actions/upload-pages-artifact from 4 to 5 (#92)
- chore(deps): bump pydantic from 2.12.5 to 2.13.0 (#96)
- chore(deps-dev): bump respx from 0.23.0 to 0.23.1 (#95)
- chore(deps): bump rich from 14.3.3 to 15.0.0 (#94)
- chore(deps-dev): bump ruff from 0.15.9 to 0.15.10 (#93)

## [1.4.1] - 2026-04-22

### Changed

- Bump ruff, rich, respx, pydantic, cryptography, pytest, zensical, pygments, actions/upload-pages-artifact, actions/github-script (#83–#96)
- Pin docs deps with explicit version bounds (`zensical>=0.0.34`, `mkdocstrings>=0.24.0`, `mkdocstrings-python>=1.8.0`, `pygments>=2,<2.21`)

### Fixed

- Pin `pygments<2.21` to fix zensical docs build breakage introduced by pygments 2.20

## [1.4.0] - 2026-03-27

### Changed

- chore(deps-dev): bump zensical from 0.0.27 to 0.0.29 (#78)
- chore(deps-dev): bump ruff from 0.15.6 to 0.15.7 (#77)
- chore(deps-dev): update uv-build requirement from <0.11.0,>=0.9.26 to >=0.9.26,<0.12.0 (#76)
- chore(deps-dev): bump pytest-cov from 7.0.0 to 7.1.0 (#75)
- chore(deps): bump actions/deploy-pages from 4 to 5 (#80)
- chore(deps): bump requests from 2.32.5 to 2.33.0 (#79)
- chore(deps): bump codecov/codecov-action from 5 to 6 (#81)
- feat: standalone network-map without Home Assistant (#65) (#67)

### Fixed

- Potential fix for code scanning alert no. 2: Workflow does not contain permissions (#74)

## [1.4.0] - 2026-03-27

### Added

- Standalone `network-map` without Home Assistant: pass `--z2m-url` and `--z2m-token` to fetch the network map directly via Z2M WebSocket, bypassing HA entirely (#65)

### Fixed

- HA config (`HA_URL`/`HA_TOKEN`) is now optional when `Z2M_URL` is set and `--z2m-url` is passed — regression introduced in standalone path (#65)

## [1.3.3] - 2026-03-19

### Changed

- Migrate Homebrew formula to dedicated tap repo `nordstad/homebrew-zigporter`; installation is now `brew tap nordstad/zigporter && brew install zigporter`
- Remove outdated backup warning from Z2M → ZHA migration wizard
- Update installation section in README
- chore(deps-dev): bump zensical from 0.0.26 to 0.0.27 (#73)
- chore(deps-dev): bump ruff from 0.15.5 to 0.15.6 (#72)

## [1.3.2] - 2026-03-18

### Fixed

- fix(config): CWD .env no longer blocks global config when Z2M_URL is absent (#70)
- fix(tests): eliminate unawaited-coroutine RuntimeWarnings (#71)

## [1.3.2] - 2026-03-18

### Fixed

- CWD `.env` no longer blocks global config when `Z2M_URL` is absent; both files are now
  merged so shell env vars > CWD `.env` > `~/.config/zigporter/.env` (#70)
- Test suite: eliminate unawaited-coroutine `RuntimeWarning`s emitted during teardown (#71)

## [1.3.1] - 2026-03-16

### Fixed

- fix: guard check command against non-TTY crash (#69)

## [1.3.1] - 2026-03-16

### Fixed

- `check` command no longer crashes with `OSError` when run in a non-TTY environment (CI, pipes, IDE terminals) — exits cleanly with code 1 instead (#68)

### Changed

- Homebrew tap added with auto-updating CI for simplified installation
- Documentation updates for Homebrew installation options and reverse migration wizard

## [1.3.0] - 2026-03-15

### Changed

- feat: Z2M to ZHA reverse migration (#66)

## [1.3.0] - 2026-03-15

### Added

- `migrate --direction z2m-to-zha`: full reverse migration wizard (Z2M → ZHA) — removes device from Z2M via MQTT, pairs with ZHA, restores name/area/entity IDs, resolves stale MQTT entity suffix conflicts, validates, optional cascade rename (#66)
- `export-z2m` command: snapshot Z2M devices (names, areas, entities, automation refs) to JSON before reverse migration (#66)

## [1.2.0] - 2026-03-12

### Changed

- chore(deps-dev): bump zensical from 0.0.24 to 0.0.26 (#60)
- chore(deps-dev): bump ruff from 0.15.4 to 0.15.5 (#59)
- feat: machine-readable output and headless modes for AI-agent workflows (#61)

### Fixed

- fix(export): handle missing ZHA integration gracefully (#58)

## [1.2.0] - 2026-03-12

### Added

- `--json` flag on `list-z2m` and `list-devices` for machine-readable output (#61)
- `--json` flag on `inspect` for structured JSON device dependency report (#61)
- Headless mode for `stale` and `fix-device` — pass a device arg to skip the picker; `--action` / `--apply` for fully non-interactive execution (#61)
- `inspect` now supports `--backend z2m` and `--backend all` to inspect non-ZHA devices (#61)
- `rename-entity` and `rename-device` warn when entity IDs appear inside Jinja2 template strings that cannot be patched automatically (#61)

### Fixed

- `inspect`: `--backend z2m` now accepts all valid Z2M MQTT identifier forms; `--json --debug` no longer mixes debug text into stdout; unknown `--backend` values now fail fast with a clear error (#61)
- `export`: handle missing ZHA integration gracefully (#58)


## [1.1.0] - 2026-03-10

### Added

- feat: add list-devices command, /smart-rename skill, and naming convention (#49)

### Fixed

- fix(network-map): show both LQI directions for asymmetric depth-1 links (#52)
- fix(network-map): update docs, handle cancelled backend prompt, isolate config tests (#57)

## [1.1.0] - 2026-03-11

### Added

- `list-devices` command: list all HA devices with optional `--integration` filter (#49)
- `/smart-rename` skill: AI-assisted naming convention audit and bulk rename workflow (#49)
- `naming_convention.py`: pluggable naming convention validation (#49)

### Fixed

- fix(network-map): show both LQI directions for asymmetric depth-1 links — tree output appends `(up: N)`, SVG edges show `↓N ↑N` for hop-1 devices (#52)
- fix(network-map): handle cancelled backend prompt instead of silently defaulting to Z2M (#57)
- fix(tests): isolate config tests from host `~/.config/zigporter/.env` (#57)
- docs(network-map): update guide for PR #52 — add `(up: N)` section, document `↓N ↑N` SVG labels, fix `--svg` → `--output`, rename `(coord: N)` → `(direct coord: N)` (#57)

## [1.0.3] - 2026-03-09

### Fixed

- fix(network-map): skip coordinator in path_min_lqi iterative walk (#51)

## [1.0.3] - 2026-03-09

### Fixed

- fix(network-map): SVG badges show `0` for all non-coordinator devices — iterative `_compute_path_min_lqi` walker included the coordinator (absent from `lqi_map`) and clamped every path-min LQI to `0` via the `get(node, 0)` default (#51)
- fix(network-map): label overlaps and lopsided layout in SVG — collision resolver used `min_dist = 2r + COLLISION_GAP` (128–140 px) while label pills require ≥ 142 px; also compresses subtree weights with `ceil(√leaves)` so a large hub no longer dominates the angular layout (#51)

## [1.0.2] - 2026-03-09

### Fixed

- fix(network-map): prevent parent_map cycles in BFS re-placement (#50)

## [1.0.2] - 2026-03-09

### Fixed

- fix(network-map): prevent `RecursionError` crash in SVG export caused by cycles in `parent_map` — adds `_is_ancestor` guard in BFS re-placement loop and converts recursive `_compute_path_min_lqi` to iterative (#50)

## [1.0.1] - 2026-03-09

### Fixed

- Fix/ws ssl incompatible uri (#48)

## [1.0.1] - 2026-03-08

### Fixed

- fix(ha-client): don't pass ssl context for ws:// WebSocket connections — fixes `network-map` and all WebSocket commands on HTTP HA instances with `HA_VERIFY_SSL=false` (#48)

## [1.0.0] - 2026-03-08

### Added

- feat(network-map): add ZHA backend with --backend flag (#47)

### Fixed

- fix(rename-device): auto-accept suggested IDs for odd entities when --apply is set (#46)

## [1.0.0] - 2026-03-08

### Added

- `network-map`: ZHA backend support via `--backend auto|z2m|zha`.  Auto-detect picks the
  available integration and prompts when both Z2M and ZHA are present.  Multi-hop routing
  paths are read from ZHA device neighbor tables; falls back to a flat single-hop view with
  per-device LQI when no topology scan data is available yet.  `--backend zha` validates
  ZHA reachability upfront and prints an actionable error if ZHA is not installed.

### Changed

- docs: expand Confirmed Working section — split into Platform/Software tables, add OS, HA install type, and Python 3.12/3.13/3.14 rows
- docs: add compatibility report issue template so users can submit their environment details


## [0.9.0] - 2026-03-06

### Changed

- feat(migrate): interactive area picker in step 4 (#43)
- feat(network-map): content-aware ring radii + distinct hop colors in SVG (#45)

### Fixed

- fix(migrate): detect interview completion via MQTT bridge events (#44)

## [0.9.0] - 2026-03-06

### Added

- `network-map`: content-aware ring radii scale automatically to fit all devices
  without label overlap; each hop ring uses a distinct colour (#45)
- `migrate` wizard: interactive area picker in step 4 — choose from existing HA
  areas instead of typing a name (#43)

### Fixed

- `migrate`: detect Z2M interview completion via MQTT bridge events instead of
  polling `get_devices()`, which never returned `interview_completed` in Z2M 2.x (#44)
- `network-map`: increase `MIN_RING_GAP`, `COLLISION_GAP`, and `COLLISION_ITERS`
  to eliminate label overlap in dense networks

## [0.8.0] - 2026-03-06

### Added

- feat(network-map): add network-map command with polished SVG export (#42)

## [0.8.0] - 2026-03-06

### Added

- `network-map` command: renders Zigbee mesh topology as a Rich tree or table
  with LQI colour-coding (WEAK/CRITICAL annotations); `--output` flag exports a
  polished radial SVG diagram with glow filters, in-circle path-min LQI badges,
  and pill label backgrounds (#42)
- Z2M MQTT fallback for `network-map`: when Z2M 2.x returns 404 on the REST
  endpoint, the client subscribes to the MQTT response topic and publishes the
  request via HA WebSocket `call_service` (#42)
- Docs: guide pages for `fix-device` and utility commands; all commands now
  linked from the docs index

## [0.7.0] - 2026-03-05

### Added

- feat(migrate): add optional post-migration rename step (step 8) (#41)

## [0.7.0] - 2026-03-05

### Added

- `stale` command: **Suppress** action permanently hides ghost entries or false positives
  from all future runs; the device vanishes from the picker immediately
- `stale` command: auto-prune resolved entries — devices that came back online are removed
  from `stale.json` on each run with a brief log line
- `migrate` wizard: optional step 8 — rename the device in Home Assistant immediately after
  migration, before leaving the wizard (#41)
- Demo: add `rename-entity` and `setup` interactive scenarios; sort command cards
  alphabetically

### Fixed

- Demo: fix mobile layout issues — button spacing and card height on narrow viewports

## [0.6.1] - 2026-03-05

### Fixed

- fix: handle YAML_MODE sentinel in inspect dashboard scan (#40)

## [0.6.1] - 2026-03-05

### Fixed

- Handle `YAML_MODE` sentinel in inspect dashboard scan — fixes `AttributeError` crash in migration step 6 and the `inspect` command when a dashboard is in YAML mode (#40)

## [0.6.0] - 2026-03-04

### Changed

- chore(deps): bump python-dotenv from 1.2.1 to 1.2.2 (#39)
- chore(deps-dev): bump zensical from 0.0.23 to 0.0.24 (#38)
- chore(deps-dev): bump ruff from 0.15.2 to 0.15.4 (#37)
- chore(deps): bump actions/upload-pages-artifact from 3 to 4 (#36)
- chore(deps): bump actions/upload-artifact from 4 to 7 (#35)
- chore(deps): bump actions/download-artifact from 4 to 8 (#34)
- chore(deps): bump actions/github-script from 7 to 8 (#33)
- chore(deps): bump actions/checkout from 4 to 6 (#32)
- feat(rename): interactive wizard mode for rename-device and rename-entity (#31)

## [0.6.0] - 2026-03-04

### Added

- `rename-device` accepts `--filter=zigbee` to restrict the interactive picker to ZHA and Zigbee2MQTT devices only.

### Changed

- `rename-device` new-name prompt now starts empty instead of pre-filling the current name.

### Refactored

- `ha_client`: `YAML_MODE` sentinel changed from a plain `dict` to a typed `_YamlMode` instance for
  safer identity checks. All callers must use `is_yaml_mode()` — direct equality comparisons (`== YAML_MODE`)
  are no longer meaningful. `is_yaml_mode` is a public export.

## [0.5.1] - 2026-03-03

### Fixed

- Use absolute URL for logo so it renders correctly on PyPI
- Fix Documentation link in package metadata to point to the MkDocs site

## [0.5.0] - 2026-03-03

### Added

- `stale` command: scan all integrations for offline devices and interactively
  remove, annotate, or ignore them; state persists across runs in
  `~/.config/zigporter/stale.json`

### Fixed

- Handle `unknown_command` fallback for ZHA device removal in stale command
- Reduce false positives: exclude HA core device, `entry_type=service` devices,
  and hub/gateway devices with responsive children
- Newly-seen offline devices now appear under the "New" group in the picker
  instead of being mixed into "Stale"

## [0.4.0] - 2026-03-03

### Fixed

- fix: handle lovelace strategy dashboards and save failures gracefully (#28)

## [0.4.0] - 2026-03-03

### Fixed

- Handle Lovelace strategy dashboards and save failures gracefully (#28)

### Changed

- Clarify Z2M is optional: `Z2M_URL` is only required for `migrate` and `list-z2m`
- Remove 'Try it' section from README; use GitHub NOTE alert for early development notice
- Add Google Analytics to the docs site

## [0.3.0] - 2026-03-02

### Added

- docs: add interactive migrate wizard playground (#26)

### Changed

- refactor: safety, parser consistency, and code quality improvements (#25)
- feat: cascade rename-entity into Helper / Group config entries (#27)

## [0.3.0] - 2026-03-02

### Added

- `rename-entity` now cascades changes into HA Helper / Group config entries,
  keeping group members and template helpers in sync after a rename (#27)
- Interactive migrate wizard playground added to the site (#26)

### Changed

- Safety, parser consistency, and code quality improvements (#25)

## [0.2.1] - 2026-03-01

### Fixed

- fix: reload Z2M integration after rename-device to restore MQTT subscriptions (#24)

## [0.2.1] - 2026-03-01

### Fixed

- Reload the Zigbee2MQTT integration after `rename-device` so HA re-subscribes to the
  new MQTT topic, fixing entities showing as Unknown after a rename (#24)

## [0.2.0] - 2026-03-01

### Added

- `rename-entity` and `rename-device` commands: cascade entity ID changes across HA config files, dashboards, and automations (#19)
- `fix-device` command: post-migration cleanup for stale ZHA registry entries — renames suffixed entities (e.g. `sensor.light_2`) back to their originals (#23)
- `rename-device` now syncs the Z2M friendly name in addition to updating HA entity IDs (#22)

## [0.1.5] - 2026-02-27

### Fixed

- fix: detect wrong device joining Z2M, force-continue at timeout, fix 7-step wizard (#14)

## [0.1.5] - 2026-02-27

### Fixed

- Detect when the wrong device joins Z2M during pairing and warn immediately with the interloper's IEEE address (#14)
- Replace binary "Retry pairing?" timeout prompt with a 3-choice menu: Retry, Force continue (when device is visibly in Z2M but auto-detection failed), and Mark as failed (#14)
- Broaden `get_devices()` fallback to catch `httpx.HTTPStatusError` and `httpx.RequestError` in addition to `RuntimeError`, preventing transient HTTP errors from silently aborting the polling loop (#14)
- Fix wizard step count: `WIZARD_STEPS` updated to 7, "Review entities & dashboards" registered as step 6, Validate renumbered to step 7 — closing the gap left by PR #13 (#14)


## [0.1.4] - 2026-02-27

### Changed

- feat: show entity and dashboard summary in migrate wizard before validate (#13)

## [0.1.4] - 2026-02-27

### Added

- Show entity and dashboard summary in the migration wizard between step 5 (Restore entity IDs) and step 6 (Validate). After renaming, the wizard now displays the device's current entity IDs and all Lovelace dashboard cards that reference them — the same inspect-style output as `zigporter inspect`.

## [0.1.3] - 2026-02-27

### Fixed

- fix: skip entity ID rename when target is already occupied by a stale entity (#12)

## [0.1.3] - 2026-02-27

### Fixed

- Skip entity ID rename when the target is already occupied by a stale entity (e.g. an old ZHA leftover), preventing broken dashboards after migration (#12)

### Thanks

- [@mrpuurple](https://github.com/mrpuurple) for reporting stale entities breaking dashboards after migration

## [0.1.2] - 2026-02-27

### Fixed

- fix: skip entity ID renames that HA already applied after Z2M rename (#11)

## [0.1.2] - 2026-02-27

### Fixed

- Skip entity ID renames that HA already applied after Z2M device rename, eliminating a spurious "Entity not found" warning in step 5 of the migration wizard (#11)

### Thanks

- [@mrpuurple](https://github.com/mrpuurple) for reporting the entity ID rename warning

## [0.1.1] - 2026-02-27

### Fixed

- Potential fix for code scanning alert no. 1: Workflow does not contain permissions (#9)
- fix: use XDG config dir (~/.config/zigporter) on all platforms (#10)

## [0.1.0] - 2026-02-26

### Added

- Add streamlined UX: preflight check, auto-export, config dir (#7)

### Changed

- Update uv-build requirement from <0.10.0,>=0.9.26 to >=0.9.26,<0.11.0 (#6)
- Streamlined UX: setup wizard, check command, improved migrate flow (#8)

### Dependencies

- Bump astral-sh/setup-uv from 6 to 7 (#1)
- Bump actions/upload-artifact from 4 to 6 (#5)
- Bump actions/download-artifact from 4 to 7 (#4)
- Bump codecov/codecov-action from 4 to 5 (#3)
- Bump actions/github-script from 7 to 8 (#2)

[Unreleased]: https://github.com/nordstad/zigporter/compare/v2.0.1...HEAD
[2.0.1]: https://github.com/nordstad/zigporter/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/nordstad/zigporter/compare/v1.6.0...v2.0.0
[1.6.0]: https://github.com/nordstad/zigporter/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/nordstad/zigporter/compare/v1.4.2...v1.5.0
[1.4.2]: https://github.com/nordstad/zigporter/compare/v1.4.2...v1.4.2
[1.4.2]: https://github.com/nordstad/zigporter/compare/v1.4.1...v1.4.2
[1.4.1]: https://github.com/nordstad/zigporter/compare/v1.4.1...v1.4.1
[1.4.1]: https://github.com/nordstad/zigporter/compare/v1.4.0...v1.4.1
[1.4.0]: https://github.com/nordstad/zigporter/compare/v1.4.0...v1.4.0
[1.4.0]: https://github.com/nordstad/zigporter/compare/v1.3.3...v1.4.0
[1.3.3]: https://github.com/nordstad/zigporter/compare/v1.3.2...v1.3.3
[1.3.2]: https://github.com/nordstad/zigporter/compare/v1.3.2...v1.3.2
[1.3.2]: https://github.com/nordstad/zigporter/compare/v1.3.1...v1.3.2
[1.3.1]: https://github.com/nordstad/zigporter/compare/v1.3.1...v1.3.1
[1.3.1]: https://github.com/nordstad/zigporter/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/nordstad/zigporter/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/nordstad/zigporter/compare/v1.2.0...v1.2.0
[1.2.0]: https://github.com/nordstad/zigporter/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/nordstad/zigporter/compare/v1.1.0...v1.1.0
[1.1.0]: https://github.com/nordstad/zigporter/compare/v1.0.3...v1.1.0
[1.0.3]: https://github.com/nordstad/zigporter/compare/v1.0.3...v1.0.3
[1.0.3]: https://github.com/nordstad/zigporter/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/nordstad/zigporter/compare/v1.0.2...v1.0.2
[1.0.2]: https://github.com/nordstad/zigporter/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/nordstad/zigporter/compare/v1.0.1...v1.0.1
[1.0.1]: https://github.com/nordstad/zigporter/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/nordstad/zigporter/compare/v0.9.0...v1.0.0
[0.9.0]: https://github.com/nordstad/zigporter/compare/v0.9.0...v0.9.0
[0.9.0]: https://github.com/nordstad/zigporter/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/nordstad/zigporter/compare/v0.8.0...v0.8.0
[0.8.0]: https://github.com/nordstad/zigporter/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/nordstad/zigporter/compare/v0.7.0...v0.7.0
[0.7.0]: https://github.com/nordstad/zigporter/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/nordstad/zigporter/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/nordstad/zigporter/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/nordstad/zigporter/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/nordstad/zigporter/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/nordstad/zigporter/compare/v0.4.0...v0.4.0
[0.4.0]: https://github.com/nordstad/zigporter/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/nordstad/zigporter/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/nordstad/zigporter/compare/v0.2.1...v0.2.1
[0.2.1]: https://github.com/nordstad/zigporter/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/nordstad/zigporter/compare/v0.1.5...v0.2.0
[0.1.5]: https://github.com/nordstad/zigporter/compare/v0.1.5...v0.1.5
[0.1.5]: https://github.com/nordstad/zigporter/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/nordstad/zigporter/compare/v0.1.4...v0.1.4
[0.1.3]: https://github.com/nordstad/zigporter/compare/v0.1.3...v0.1.3
[0.1.3]: https://github.com/nordstad/zigporter/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/nordstad/zigporter/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/nordstad/zigporter/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/nordstad/zigporter/releases/tag/v0.1.0
