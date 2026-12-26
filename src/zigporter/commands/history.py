"""history command — list what zigporter changed in Home Assistant (the undo log)."""

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from zigporter.config import default_history_dir
from zigporter.history import IrreversibleOp, list_changesets

console = Console()


def history_command(json_output: bool = False, history_dir: Path | None = None) -> None:
    changesets = list_changesets(history_dir or default_history_dir())

    if json_output:
        rows = [
            {
                "id": cs.id,
                "command": cs.command,
                "description": cs.description,
                "created_at": cs.created_at.isoformat(),
                "status": cs.status,
                "changes": sum(1 for op in cs.ops if not isinstance(op, IrreversibleOp)),
                "irreversible": sum(1 for op in cs.ops if isinstance(op, IrreversibleOp)),
            }
            for cs in changesets
        ]
        typer.echo(json.dumps(rows, indent=2))
        return

    if not changesets:
        console.print("[dim]No changes recorded yet.[/dim]")
        return

    table = Table(show_header=True, header_style="bold")
    table.add_column("ID", no_wrap=True)
    table.add_column("Changes", justify="right")
    table.add_column("Status")
    table.add_column("What")
    for cs in changesets:
        changes = sum(1 for op in cs.ops if not isinstance(op, IrreversibleOp))
        table.add_row(
            cs.id,
            str(changes),
            cs.status,
            cs.description,
        )
    console.print(table)
