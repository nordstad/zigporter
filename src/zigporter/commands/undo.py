"""undo command — reverse a change zigporter recorded (see ``zigporter history``)."""

import asyncio
import sys
from pathlib import Path

import questionary
import typer
from rich.console import Console
from rich.table import Table

from zigporter.config import default_history_dir, load_z2m_config
from zigporter.ha_client import HAClient
from zigporter.history import Changeset, Z2MNameOp, list_changesets, load_changeset
from zigporter.ui import QUESTIONARY_STYLE
from zigporter.undo import UndoStep, execute_undo, plan_undo
from zigporter.z2m_client import Z2MClient

console = Console()

_ACTION_LABEL = {
    "undo": "[green]will undo[/green]",
    "already": "[dim]already as before[/dim]",
    "done": "[dim]already undone[/dim]",
    "drift": "[yellow]changed since (skipped)[/yellow]",
    "irreversible": "[red]cannot be undone[/red]",
}


def _pick(history_dir: Path, changeset_id: str | None) -> Changeset | None:
    if changeset_id:
        try:
            return load_changeset(history_dir, changeset_id)
        except (OSError, ValueError):
            console.print(f"[red]No recorded change with id[/red] {changeset_id!r}")
            return None
    for changeset in list_changesets(history_dir):  # newest first
        if changeset.status != "undone":
            return changeset
    console.print("[dim]Nothing to undo.[/dim]")
    return None


def _show_plan(changeset: Changeset, steps: list[UndoStep], force: bool) -> None:
    console.print(f"\n[bold]{changeset.id}[/bold]  {changeset.description}")
    table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
    table.add_column("Change")
    table.add_column("Now")
    for step in steps:
        label = _ACTION_LABEL[step.action]
        if step.action == "drift":
            label += f" [dim]({step.reason})[/dim]"
            if force:
                label = "[yellow]will overwrite (--force)[/yellow]"
        table.add_row(step.description, label)
    console.print(table)


async def run_undo(
    ha_url: str,
    token: str,
    verify_ssl: bool,
    changeset_id: str | None = None,
    dry_run: bool = False,
    force: bool = False,
    yes: bool = False,
    history_dir: Path | None = None,
) -> bool:
    history_dir = history_dir or default_history_dir()
    changeset = _pick(history_dir, changeset_id)
    if changeset is None:
        return changeset_id is None  # "nothing to undo" is fine; an unknown id is not

    ha = HAClient(ha_url, token, verify_ssl)
    z2m = None
    if any(isinstance(op, Z2MNameOp) and not op.undone for op in changeset.ops):
        z2m_url, mqtt_topic = load_z2m_config()
        z2m = Z2MClient(ha_url, token, z2m_url, verify_ssl, mqtt_topic)

    steps = await plan_undo(ha, changeset, z2m)
    _show_plan(changeset, steps, force)

    doable = [
        s for s in steps if s.action in ("undo", "already") or (force and s.action == "drift")
    ]
    if not doable:
        console.print("\n[dim]Nothing can be undone.[/dim]")
        return True
    if dry_run:
        console.print("\n[dim]Dry run: nothing was changed.[/dim]")
        return True

    if not yes:
        if not sys.stdin.isatty():
            console.print(
                "[red]Error:[/red] stdin is not a TTY. Use [bold]--yes[/bold] to undo "
                "non-interactively."
            )
            return False
        if not await questionary.confirm(
            "Undo these changes?", default=False, style=QUESTIONARY_STYLE
        ).unsafe_ask_async():
            console.print("[dim]Aborted.[/dim]")
            return True

    def report(step: UndoStep, outcome: str) -> None:
        marks = {
            "undone": "[green]✓[/green]",
            "already": "[dim]✓ already[/dim]",
            "failed": f"[red]✗ {step.reason}[/red]",
            "skipped": "[yellow]skipped[/yellow]",
            "done": "[dim]already undone[/dim]",
        }
        console.print(f"  {step.description}  {marks[outcome]}")

    console.print()
    result = await execute_undo(
        ha, changeset, steps, history_dir, z2m=z2m, force=force, on_step=report
    )
    console.print(
        f"\n{result.undone} undone, {result.skipped} skipped, {result.failed} failed. "
        f"[dim]Status: {changeset.status}[/dim]"
    )
    if result.skipped:
        console.print("[dim]Skipped changes are listed above; --force overwrites them.[/dim]")
    return result.failed == 0


def undo_command(
    ha_url: str,
    token: str,
    verify_ssl: bool,
    changeset_id: str | None = None,
    dry_run: bool = False,
    force: bool = False,
    yes: bool = False,
) -> None:
    ok = asyncio.run(run_undo(ha_url, token, verify_ssl, changeset_id, dry_run, force, yes))
    if not ok:
        raise typer.Exit(code=1)
