"""recreate-entity-ids command — rename entities to the IDs HA would generate today."""

import asyncio
import json
import sys
from typing import Any

import questionary
import typer
from rich.console import Console
from rich.table import Table

from zigporter.commands.replace_device import _Stop, resolve_device
from zigporter.ha_client import HAClient
from zigporter.recreate_plan import (
    RecreatePlan,
    build_recreate_plan,
    execute_recreate,
    select_entities,
)
from zigporter.rename_plan import CONTEXT_LABEL, fetch_ha_snapshot, not_scanned_note
from zigporter.ui import QUESTIONARY_STYLE

console = Console()

MAX_SHOWN = 25  # renames printed in the table; --json has all of them


async def resolve_area(ha: HAClient, name: str) -> str:
    """Find an area by ID or name (exact first, then partial); ambiguity is an error."""
    areas = await ha.get_area_registry()
    by_id = [a for a in areas if a["area_id"] == name]
    exact = [a for a in areas if a["name"].lower() == name.lower()]
    partial = [a for a in areas if name.lower() in a["name"].lower()]
    found = by_id or exact or partial
    if not found:
        raise _Stop(f"No area matches {name!r}.")
    if len(found) > 1:
        raise _Stop(f"{name!r} matches {len(found)} areas ({', '.join(a['name'] for a in found)}).")
    return found[0]["area_id"]


def plan_to_dict(plan: RecreatePlan) -> dict[str, Any]:
    return {
        "renames": [{"old": o, "new": n} for o, n in plan.renames],
        "skipped": [
            {"entity": s.entity_id, "wanted": s.wanted, "reason": s.reason} for s in plan.skipped
        ],
        "unchanged": plan.unchanged,
        "rewrites": [
            {"type": r.context, "name": r.name, "id": r.item_id, "hits": r.occurrences}
            for r in plan.rewrites
        ],
        "templates_to_review": [
            {"type": t, "name": n, "entities": ids} for t, n, ids in plan.templates
        ],
        "yaml_dashboards": plan.yaml_mode_dashboard_names,
        "not_scanned": plan.not_scanned,
    }


def display_plan(plan: RecreatePlan) -> None:
    console.print(
        f"\n  [bold]{len(plan.renames)}[/bold] entity ID(s) to recreate, "
        f"[dim]{plan.unchanged} already right[/dim]\n"
    )
    table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
    table.add_column("Current")
    table.add_column("")
    table.add_column("New", style="cyan")
    for old_id, new_id in plan.renames[:MAX_SHOWN]:
        table.add_row(old_id, "→", new_id)
    console.print(table)
    if len(plan.renames) > MAX_SHOWN:
        console.print(
            f"  [dim]… and {len(plan.renames) - MAX_SHOWN} more (all of them with --json)[/dim]"
        )

    for skipped in plan.skipped:
        console.print(
            f"  [yellow]–[/yellow]  {skipped.entity_id} → {skipped.wanted}  "
            f"[yellow]skipped: {skipped.reason}[/yellow]"
        )

    if plan.rewrites:
        refs = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
        refs.add_column("Type", style="dim", width=12)
        refs.add_column("Name")
        refs.add_column("Hits", justify="right", style="dim")
        for r in plan.rewrites:
            refs.add_row(CONTEXT_LABEL.get(r.context, r.context), r.name, str(r.occurrences))
        console.print()
        console.print(refs)
    console.print(
        f"\n  [dim]{len(plan.rewrites)} location(s) · "
        f"{plan.total_occurrences} reference(s) to update[/dim]"
    )

    if plan.templates:
        console.print(
            "\n  [yellow bold]⚠  Jinja2 templates not patched automatically[/yellow bold]"
        )
        for ctx, name, ids in plan.templates:
            console.print(
                f"  [yellow][ ][/yellow]  [dim]{ctx:12}[/dim]  {name}  [dim]{', '.join(ids)}[/dim]"
            )
    for name in plan.yaml_mode_dashboard_names:
        console.print(
            f"  [yellow]⚠ dashboard {name!r} is stored in YAML: update it by hand[/yellow]"
        )
    if note := not_scanned_note(plan.not_scanned):
        console.print(f"\n  [yellow]⚠ {note}[/yellow]")


async def _confirm() -> bool:
    return bool(
        await questionary.confirm(
            "Apply these changes?", default=False, style=QUESTIONARY_STYLE
        ).unsafe_ask_async()
    )


async def run_recreate(
    ha_url: str,
    token: str,
    verify_ssl: bool,
    *,
    devices: list[str] | None = None,
    areas: list[str] | None = None,
    entities: list[str] | None = None,
    everything: bool = False,
    domains: list[str] | None = None,
    excludes: list[str] | None = None,
    apply: bool = False,
    json_output: bool = False,
) -> bool:
    ha = HAClient(ha_url, token, verify_ssl)
    interactive = sys.stdin.isatty() and not json_output
    try:
        if not (devices or areas or entities or everything):
            raise _Stop("Choose a scope: --device, --area, --entity or --all.")
        device_registry = await ha.get_device_registry()
        device_ids = [(await resolve_device(ha, n, interactive))["id"] for n in devices or []]
        area_ids = [await resolve_area(ha, n) for n in areas or []]
        entity_registry = await ha.get_entity_registry()
        selected = select_entities(
            entity_registry,
            device_registry,
            device_ids=device_ids,
            area_ids=area_ids,
            entity_ids=entities,
            everything=everything,
            domains=domains,
            excludes=excludes,
        )
        suggestions = await ha.get_automatic_entity_ids(selected) if selected else {}
        plan = build_recreate_plan(await fetch_ha_snapshot(ha), suggestions, selected)
    except (_Stop, ValueError) as exc:
        if json_output:
            typer.echo(json.dumps({"error": str(exc)}))
        else:
            console.print(f"[red]Error:[/red] {exc}")
        return False

    result = plan_to_dict(plan)
    if not json_output:
        display_plan(plan)
    if not plan.renames:
        if json_output:
            typer.echo(json.dumps({**result, "applied": False}, indent=2))
        else:
            console.print("\n[dim]Nothing to do.[/dim]")
        return True
    if not apply:
        if json_output:
            typer.echo(json.dumps({**result, "applied": False}, indent=2))
            return True
        if not interactive:
            console.print(
                "[red]Error:[/red] stdin is not a TTY. "
                "Use [bold]--apply[/bold] to apply changes non-interactively."
            )
            return False
        if not await _confirm():
            console.print("[dim]Aborted.[/dim]")
            return True

    journal, warnings = await execute_recreate(ha, plan)
    if json_output:
        result.update(applied=True, changeset=journal.changeset.id, warnings=warnings)
        typer.echo(json.dumps(result, indent=2))
        return True
    for warning in warnings:
        console.print(f"  [yellow]{warning}[/yellow]")
    console.print(f"\n[green]✓[/green] Recreated {len(plan.renames)} entity ID(s)")
    console.print(f"[dim]Recorded as {journal.changeset.id} (see: zigporter history)[/dim]")
    return True


def recreate_entity_ids_command(ha_url: str, token: str, verify_ssl: bool, **options: Any) -> None:
    if not asyncio.run(run_recreate(ha_url, token, verify_ssl, **options)):
        raise typer.Exit(code=1)
