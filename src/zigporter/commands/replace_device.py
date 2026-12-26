"""replace-device command — move everything that depends on one device to another device."""

import asyncio
import json
import sys
from typing import Any

import questionary
import typer
from rich.console import Console
from rich.table import Table

from zigporter.commands.rename_device import device_display_name
from zigporter.entity_matching import EntityInfo, ReplaceMatch, match_replacement_entities
from zigporter.ha_client import HAClient
from zigporter.rename_plan import CONTEXT_LABEL, fetch_ha_snapshot, not_scanned_note
from zigporter.replace_plan import ReplacePlan, build_replace_plan, execute_replace
from zigporter.ui import QUESTIONARY_STYLE

console = Console()


class _Stop(Exception):
    """A reason to stop before anything is written."""


def parse_maps(values: list[str]) -> list[tuple[str, str]]:
    pairs = []
    for value in values:
        old, sep, new = value.partition("=")
        if not sep or "." not in old or "." not in new:
            raise _Stop(f"--map expects old_entity=new_entity, got {value!r}")
        pairs.append((old.strip(), new.strip()))
    return pairs


def _info(entry: dict[str, Any]) -> EntityInfo:
    return EntityInfo(
        entity_id=entry["entity_id"],
        unique_id=entry.get("unique_id"),
        translation_key=entry.get("translation_key"),
        original_name=entry.get("original_name"),
        device_class=entry.get("device_class") or entry.get("original_device_class"),
    )


async def resolve_device(ha: HAClient, name: str, interactive: bool) -> dict[str, Any]:
    """Find a device by ID or name (exact first, then partial)."""
    registry = await ha.get_device_registry()
    by_id = [d for d in registry if d["id"] == name]
    exact = [d for d in registry if device_display_name(d).lower() == name.lower()]
    partial = [d for d in registry if name.lower() in device_display_name(d).lower()]
    found = by_id or exact or partial
    if not found:
        raise _Stop(f"No device matches {name!r}.")
    if len(found) == 1:
        return found[0]
    if not interactive:
        names = ", ".join(device_display_name(d) for d in found[:5])
        raise _Stop(f"{name!r} matches {len(found)} devices ({names}). Use a more exact name.")
    choices = [questionary.Choice(device_display_name(d), value=d) for d in found]
    answer = await questionary.select(
        f"Several devices match {name!r}. Which one?", choices=choices, style=QUESTIONARY_STYLE
    ).unsafe_ask_async()
    if answer is None:
        raise _Stop("Aborted.")
    return answer


async def device_entries(ha: HAClient, device_id: str) -> dict[str, dict[str, Any]]:
    """Full registry entries (with aliases) of a device's entities, by entity ID."""
    registry = await ha.get_entity_registry()
    ids = [e["entity_id"] for e in registry if e.get("device_id") == device_id]
    entries = await asyncio.gather(*[ha.get_entity_entry(i) for i in ids])
    return {e["entity_id"]: e for e in entries}


def apply_maps(
    maps: list[tuple[str, str]], old: dict[str, Any], new: dict[str, Any]
) -> list[tuple[str, str]]:
    for old_id, new_id in maps:
        if old_id not in old:
            raise _Stop(f"--map: {old_id} is not an entity of the old device.")
        if new_id not in new:
            raise _Stop(f"--map: {new_id} is not an entity of the new device.")
    return maps


async def _prompt_partner(old_id: str, candidates: list[str]) -> str | None:
    choices = [questionary.Choice(c, value=c) for c in candidates]
    choices.append(questionary.Choice("(skip: leave it out)", value=None))
    return await questionary.select(
        f"No partner found for {old_id}. Which new entity replaces it?",
        choices=choices,
        style=QUESTIONARY_STYLE,
    ).unsafe_ask_async()


async def match_entities(
    old: dict[str, Any], new: dict[str, Any], maps: list[tuple[str, str]], interactive: bool
) -> ReplaceMatch:
    """Forced pairs, then the matching rules, then (when interactive) a question per leftover."""
    forced_old = {o for o, _ in maps}
    forced_new = {n for _, n in maps}
    result = match_replacement_entities(
        [_info(e) for i, e in old.items() if i not in forced_old],
        [_info(e) for i, e in new.items() if i not in forced_new],
    )
    result.pairs = list(maps) + result.pairs
    if interactive:
        for old_id in list(result.unmatched_old):
            if not result.unmatched_new:
                break
            choice = await _prompt_partner(old_id, result.unmatched_new)
            if choice:
                result.pairs.append((old_id, choice))
                result.unmatched_old.remove(old_id)
                result.unmatched_new.remove(choice)
    return result


def plan_to_dict(plan: ReplacePlan, match: ReplaceMatch) -> dict[str, Any]:
    return {
        "old_device": plan.old_name,
        "new_device": plan.new_name,
        "pairs": [{"old": o, "new": n} for o, n in plan.pairs],
        "unmatched_old": match.unmatched_old,
        "unmatched_new": match.unmatched_new,
        "keep_ids": plan.keep_ids,
        "remove_old": plan.remove_old,
        "rewrites": [
            {
                "type": r.context,
                "name": r.name,
                "id": r.item_id,
                "hits": r.occurrences,
                "pairs": [{"old": o, "new": n} for o, n in r.pairs],
            }
            for r in plan.rewrites
        ],
        "entity_settings": plan.entity_settings,
        "device_settings": plan.device_settings,
        "templates_to_review": [{"type": t, "name": n} for t, n in plan.jinja_template_names],
        "yaml_dashboards": plan.yaml_mode_dashboard_names,
        "not_scanned": plan.not_scanned,
    }


def display_plan(plan: ReplacePlan, match: ReplaceMatch) -> None:
    console.print(
        f"\n  [bold]{plan.old_name}[/bold]  [dim]→[/dim]  [bold cyan]{plan.new_name}[/bold cyan]\n"
    )
    table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
    table.add_column("Old entity")
    table.add_column("")
    table.add_column("New entity", style="cyan")
    for old_id, new_id in plan.pairs:
        table.add_row(old_id, "→", new_id)
    console.print(table)
    for old_id in match.unmatched_old:
        console.print(f"  [yellow]–[/yellow]  {old_id}  [yellow]no partner[/yellow]")
    for new_id in match.unmatched_new:
        console.print(f"  [dim]–  {new_id}  (new entity with no old one, left as is)[/dim]")

    if plan.keep_ids:
        console.print(
            "\n  [bold]--keep-ids[/bold]: each old entity is renamed to [dim]<id>_old[/dim] and "
            "the new entity takes its ID. References stay as they are."
        )
    else:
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

    for label, fields in [("device", plan.device_settings), *plan.entity_settings.items()]:
        if fields:
            console.print(f"  [dim]copy to {label}:[/dim] {', '.join(fields)}")
    if plan.jinja_template_names:
        console.print(
            "\n  [yellow bold]⚠  Jinja2 templates not patched automatically[/yellow bold]"
        )
        for ctx, name in plan.jinja_template_names:
            console.print(f"  [yellow][ ][/yellow]  [dim]{ctx:12}[/dim]  {name}")
    for name in plan.yaml_mode_dashboard_names:
        console.print(
            f"  [yellow]⚠ dashboard {name!r} is stored in YAML: update it by hand[/yellow]"
        )
    if note := not_scanned_note(plan.not_scanned):
        console.print(f"\n  [yellow]⚠ {note}[/yellow]")
    if plan.remove_old:
        console.print(
            f"\n  [red]--remove-old[/red]: the old device {plan.old_name!r} will be removed "
            "(this cannot be undone)."
        )
    else:
        console.print(f"\n  [dim]The old device {plan.old_name!r} is left as it is.[/dim]")


async def _confirm() -> bool:
    return bool(
        await questionary.confirm(
            "Apply these changes?", default=False, style=QUESTIONARY_STYLE
        ).unsafe_ask_async()
    )


async def run_replace(
    ha_url: str,
    token: str,
    verify_ssl: bool,
    old_name: str,
    new_name: str,
    *,
    apply: bool = False,
    maps: list[str] | None = None,
    skip_unmatched: bool = False,
    keep_ids: bool = False,
    remove_old: bool = False,
    json_output: bool = False,
) -> bool:
    ha = HAClient(ha_url, token, verify_ssl)
    interactive = sys.stdin.isatty() and not json_output
    match = ReplaceMatch()
    plan: ReplacePlan | None = None
    try:
        old_device = await resolve_device(ha, old_name, interactive)
        new_device = await resolve_device(ha, new_name, interactive)
        if old_device["id"] == new_device["id"]:
            raise _Stop("The old and the new device are the same device.")
        old_entries = await device_entries(ha, old_device["id"])
        new_entries = await device_entries(ha, new_device["id"])
        forced = apply_maps(parse_maps(maps or []), old_entries, new_entries)
        match = await match_entities(old_entries, new_entries, forced, interactive)
        if match.unmatched_old and not skip_unmatched and not interactive:
            raise _Stop(
                "No partner found for: "
                + ", ".join(match.unmatched_old)
                + ". Use --map old=new, or --skip-unmatched."
            )
        if not match.pairs:
            raise _Stop("No entities to move.")
        snapshot = await fetch_ha_snapshot(ha)
        plan = build_replace_plan(
            snapshot,
            match.pairs,
            old_device,
            new_device,
            {**old_entries, **new_entries},
            keep_ids=keep_ids,
            remove_old=remove_old,
        )
    except (_Stop, ValueError) as exc:
        if json_output:
            typer.echo(json.dumps({"error": str(exc), "unmatched_old": match.unmatched_old}))
        else:
            console.print(f"[red]Error:[/red] {exc}")
        return False

    result: dict[str, Any] = plan_to_dict(plan, match)
    if not json_output:
        display_plan(plan, match)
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

    journal, warnings = await execute_replace(ha, plan)
    if json_output:
        result.update(applied=True, changeset=journal.changeset.id, warnings=warnings)
        typer.echo(json.dumps(result, indent=2))
        return True
    for warning in warnings:
        console.print(f"  [yellow]{warning}[/yellow]")
    console.print(f"\n[green]✓[/green] Moved {len(plan.pairs)} entity(ies) to {plan.new_name!r}")
    console.print(f"[dim]Recorded as {journal.changeset.id} (see: zigporter history)[/dim]")
    return True


def replace_device_command(
    ha_url: str, token: str, verify_ssl: bool, old_name: str, new_name: str, **options: Any
) -> None:
    ok = asyncio.run(run_replace(ha_url, token, verify_ssl, old_name, new_name, **options))
    if not ok:
        raise typer.Exit(code=1)
