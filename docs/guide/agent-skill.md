# Agent skill

zigporter ships a skill for AI coding agents, so an agent can find broken references, rename and
replace entities and devices, clean up offline devices and undo changes through the CLI's
`--json` and headless modes. There is no separate server to run: the skill is one file,
`skills/zigporter/SKILL.md`, that tells the agent which commands to use and how to use them safely.

It works with Claude Code and OpenCode (and any agent that reads `SKILL.md` files). It does not
need an MCP server: the agent runs `zigporter` itself.

## Install

In this repository the skill is already available: open the repo in Claude Code or OpenCode and
the agent finds it in `.claude/skills/zigporter`.

To use it from anywhere, copy the folder into your personal skills directory:

```bash
git clone https://github.com/nordstad/zigporter
cp -r zigporter/skills/zigporter ~/.claude/skills/
```

Claude Code reads `~/.claude/skills`, and OpenCode reads it too (its own folder is
`~/.config/opencode/skills`). `zigporter` itself must be installed and configured
(`zigporter setup`, then `zigporter check`).

## What it tells the agent

- **Read first, write second.** Show the plan (`--json`, or no `--apply`), and write only after
  you agree to it.
- **No surprises.** Removals (`--remove-old`, `stale --action remove`) only on request, never
  `recreate-entity-ids --all` without an agreed `--exclude` list, and never print the HA token.
- **Report coverage.** Items defined in YAML cannot be read through HA's API; a clean
  `audit` covers only what was read, and the agent says so.
- **Mention the undo.** After a write, give the changeset ID and the `zigporter undo` command.
- Leave the interactive wizards (`migrate`, `fix-device`, `setup`) to you.

## What it covers

| You ask | The agent runs |
|---|---|
| "Are there broken references?" | `zigporter audit --json` |
| "Replace this plug with the new one" | `zigporter replace-device <old> <new> --json` |
| "Make my entity IDs match HA's naming" | `zigporter recreate-entity-ids ... --json` |
| "Rename this entity everywhere" | `zigporter rename-entity <old> <new>` |
| "Which devices have been offline for two weeks?" | `zigporter stale --json --offline-for 14d` |
| "Undo that" | `zigporter history --json`, `zigporter undo --dry-run`, then `zigporter undo --yes` |

Without a terminal a command that would write refuses unless given `--apply`, `--yes` or
`--action`, so an agent that skips the plan step is stopped by the CLI.
