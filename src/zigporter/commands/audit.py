"""audit command: find references to entities and devices that do not exist."""

import asyncio
import json
import sys

import questionary
import typer
from rich.console import Console
from rich.markup import escape

from zigporter.audit import DISABLED, MISSING, ORPHANED, AuditResult, audit_references
from zigporter.ha_client import HAClient
from zigporter.journal import Journal
from zigporter.recreate_plan import build_reference_fix_plan, execute_recreate
from zigporter.rename_plan import CONTEXT_LABEL, HASnapshot, fetch_ha_snapshot
from zigporter.ui import QUESTIONARY_STYLE

console = Console()

EXIT_BROKEN = 2  # exit code 1 stays "the command failed to run"


def result_to_dict(result: AuditResult) -> dict:
    return {
        "references_checked": result.references_checked,
        "broken": len(result.broken),
        "warnings": len(result.warnings),
        "coverage": {
            "audited": dict(result.coverage.audited),
            "not_audited": result.coverage.not_audited,
            "yaml_dashboards": result.coverage.yaml_dashboards,
        },
        "findings": [
            {
                "status": f.status,
                "type": f.item_kind,
                "name": f.item_name,
                "id": f.item_id,
                "path": f.path,
                "reference_kind": f.ref_kind,
                "reference": f.value,
                "in_template": f.in_template,
                "suggestion": f.suggestion,
                "similar": list(f.similar),
            }
            for f in result.findings
        ],
    }


HINTS = {
    MISSING: "missing: nothing with this ID exists. Point the reference at the entity that "
    "replaced it, or remove it.",
    ORPHANED: "orphaned: the integration that created it is gone (only a restored state is "
    "left). Re-add the integration, or remove the reference.",
    DISABLED: "disabled: the entity exists but is disabled. Enable it under Settings > "
    "Devices & services > Entities, or remove the reference.",
}


def _print_hints(result: AuditResult) -> None:
    """Say what each status means and how to fix it, for the statuses that occur."""
    present = {f.status for f in result.findings}
    if not present:
        return
    console.print()
    for status in (MISSING, ORPHANED, DISABLED):
        if status in present:
            console.print(f"  [dim]{HINTS[status]}[/dim]")
    kinds = {f.item_kind for f in result.findings}
    where = []
    if kinds & {"automation", "script", "scene"}:
        where.append("automations, scripts and scenes: open the item, Edit in YAML")
    if "dashboard" in kinds:
        where.append("dashboards: Edit, then the three dots, Raw configuration editor")
    if where:
        console.print(f"  [dim]Edit by hand ({'; '.join(where)}).[/dim]")
    if result.suggestions:
        console.print("  [dim]`audit --fix` applies the suggested replacements you accept.[/dim]")
    if any(f.similar for f in result.findings):
        console.print('  [dim]"similar" names are hints to check, never applied by --fix.[/dim]')


def display_result(result: AuditResult) -> None:
    if result.findings:
        console.print()
    for f in result.findings:
        colour = "red" if f.broken else "yellow"
        label = CONTEXT_LABEL.get(f.item_kind, f.item_kind)
        where = escape(f.path) + (" (template)" if f.in_template else "")
        hint = f"  [dim]→ suggested:[/dim] [green]{f.suggestion}[/green]" if f.suggestion else ""
        console.print(f"  [{colour}]{f.status:9}[/{colour}] [cyan]{f.value}[/cyan]{hint}")
        console.print(f"  [dim]{'':9} {label}  {escape(f.item_name)}  ·  {where}[/dim]")
        if f.similar:
            console.print(f"  [dim]{'':9} similar: {', '.join(f.similar)}[/dim]")
    _print_hints(result)
    console.print(
        f"\n  [dim]{result.references_checked} reference(s) checked · "
        f"[/dim][bold]{len(result.broken)}[/bold][dim] broken · "
        f"{len(result.warnings)} warning(s)[/dim]"
    )
    for line in result.coverage.lines():
        console.print(f"  [dim]{line}[/dim]")
    for kind, ids in result.coverage.not_audited.items():
        if ids:
            console.print(f"  [dim]not audited ({kind}): {', '.join(ids)}[/dim]")
    for name in result.coverage.yaml_dashboards:
        console.print(f"  [dim]not audited (dashboard): {name} (YAML mode)[/dim]")


async def _ask(message: str) -> bool:
    return bool(
        await questionary.confirm(
            message, default=False, style=QUESTIONARY_STYLE
        ).unsafe_ask_async()
    )


async def fix_references(ha: HAClient, snapshot: HASnapshot, suggestions: dict[str, str]) -> bool:
    """Walk the suggestions, then apply the accepted ones in one journaled rewrite."""
    candidates = build_reference_fix_plan(snapshot, suggestions)
    accepted: dict[str, str] = {}
    for old, new in suggestions.items():
        places = sum(1 for r in candidates.rewrites if old in r.mapping)
        if not places:
            console.print(f"  [dim]{old}: only quoted in text, not offered (fix it by hand)[/dim]")
        elif await _ask(f"Replace {old} with {new} in {places} item(s)?"):
            accepted[old] = new
    if not accepted:
        console.print("\n  Nothing to fix.")
        return True

    plan = build_reference_fix_plan(snapshot, accepted)
    console.print()
    for r in plan.rewrites:
        label = CONTEXT_LABEL.get(r.context, r.context)
        console.print(f"  [dim]{label:12}[/dim] {escape(r.name)}  [dim]({r.occurrences})[/dim]")
    if not await _ask("Apply these changes?"):
        console.print("  Cancelled.")
        return False

    journal = Journal(ha, "audit", f"{len(accepted)} broken reference(s) fixed")
    _, warnings = await execute_recreate(ha, plan, journal)
    for warning in warnings:
        console.print(f"  [yellow]⚠ {warning}[/yellow]")
    console.print(f"\n[green]✓[/green] Fixed {len(accepted)} reference(s)")
    console.print(f"[dim]Recorded as {journal.changeset.id} (see: zigporter history)[/dim]")
    return True


async def run_audit(
    ha_url: str,
    token: str,
    verify_ssl: bool,
    *,
    json_output: bool = False,
    fail_on_broken: bool = False,
    include_warnings: bool = False,
    fix: bool = False,
) -> int:
    """Run the audit and return the exit code: 0, or 2 when the failure condition is met."""
    if fix and (json_output or not sys.stdin.isatty()):
        console.print(
            "[red]--fix asks before every change: it needs a terminal, without --json.[/red]"
        )
        return 1
    ha = HAClient(ha_url, token, verify_ssl)
    snapshot = await fetch_ha_snapshot(ha)
    states = await ha.get_states()
    devices = await ha.get_device_registry()
    services = await ha.get_service_names()
    result = audit_references(snapshot, states, devices, services)

    if json_output:
        typer.echo(json.dumps(result_to_dict(result), indent=2))
    else:
        display_result(result)

    if fix:
        return 0 if await fix_references(ha, snapshot, result.suggestions) else 1

    failing = result.findings if include_warnings else result.broken
    return EXIT_BROKEN if fail_on_broken and failing else 0


def audit_command(ha_url: str, token: str, verify_ssl: bool, **options: bool) -> None:
    code = asyncio.run(run_audit(ha_url, token, verify_ssl, **options))
    if code:
        raise typer.Exit(code=code)
