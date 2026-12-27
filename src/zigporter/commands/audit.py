"""audit command: find references to entities and devices that do not exist."""

import asyncio
import json
import sys
from collections import Counter

import questionary
import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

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


COLOURS = {MISSING: "red", ORPHANED: "yellow", DISABLED: "yellow"}
HINTS = {
    MISSING: (
        "Nothing with this ID exists. Point the reference at the entity that replaced it, "
        "or remove it."
    ),
    ORPHANED: (
        "The integration that created it is gone (only a restored state is left). "
        "Re-add the integration, or remove the reference."
    ),
    DISABLED: (
        "The entity is disabled. Enable it under Settings > Devices & services > Entities, "
        "or remove the reference."
    ),
}


def _hint_table(rows: list[tuple[str, str]]) -> Table:
    table = Table.grid(padding=(0, 2))
    table.add_column()  # indent
    table.add_column(no_wrap=True)
    table.add_column(ratio=1)
    for label, text in rows:
        table.add_row("", label, text)
    return table


def _print_hints(result: AuditResult) -> None:
    """Say what each status means and how to fix it, for the statuses that occur."""
    present = {f.status for f in result.findings}
    if not present:
        return

    console.print("\n  [bold]What the statuses mean[/bold]")
    console.print(
        _hint_table(
            [
                (f"[{COLOURS[status]}]{status}[/{COLOURS[status]}]", f"[dim]{text}[/dim]")
                for status, text in HINTS.items()
                if status in present
            ]
        )
    )

    kinds = {f.item_kind for f in result.findings}
    edit = []
    if kinds & {"automation", "script", "scene"}:
        edit.append(("automation, script, scene", "Open the item, then Edit in YAML."))
    if "dashboard" in kinds:
        edit.append(("dashboard", "Edit, the three dots, Raw configuration editor."))
    if edit:
        console.print("\n  [bold]Edit by hand[/bold]")
        console.print(_hint_table([(f"[cyan]{k}[/cyan]", f"[dim]{t}[/dim]") for k, t in edit]))

    notes = []
    if result.suggestions or any(f.similar for f in result.findings):
        notes.append(
            "`zigporter audit --fix` lets you accept a suggestion or pick a similar name "
            "for each missing reference; nothing is changed without your answer."
        )
    if notes:
        console.print()
        for note in notes:
            console.print(f"  [dim]{note}[/dim]")


def display_result(result: AuditResult) -> None:
    if result.findings:
        console.print()
        grid = Table.grid(padding=(0, 2))
        grid.add_column()  # indent
        grid.add_column(no_wrap=True)
        grid.add_column(ratio=1, overflow="fold")
        for i, f in enumerate(result.findings):
            if i:
                grid.add_row("", "", "")
            colour = "red" if f.broken else "yellow"
            label = CONTEXT_LABEL.get(f.item_kind, f.item_kind)
            where = escape(f.path) + (" (template)" if f.in_template else "")
            hint = (
                f"  [dim]→ suggested:[/dim] [green]{f.suggestion}[/green]" if f.suggestion else ""
            )
            lines = [
                f"[cyan]{f.value}[/cyan]{hint}",
                f"[dim]{label}  {escape(f.item_name)}  ·  {where}[/dim]",
            ]
            if f.similar:
                lines.append(f"[dim]similar: {', '.join(f.similar)}[/dim]")
            grid.add_row("", f"[{colour}]{f.status}[/{colour}]", "\n".join(lines))
        console.print(grid)
    _print_hints(result)
    console.print(
        f"\n  [bold]Checked[/bold]  [dim]{result.references_checked} reference(s) · "
        f"[/dim][bold]{len(result.broken)}[/bold][dim] broken · "
        f"{len(result.warnings)} warning(s)[/dim]"
    )
    for line in result.coverage.lines():
        console.print(f"    [dim]{line}[/dim]")
    for kind, ids in result.coverage.not_audited.items():
        if ids:
            console.print(f"    [dim]not audited ({kind}): {', '.join(ids)}[/dim]")
    for name in result.coverage.yaml_dashboards:
        console.print(f"    [dim]not audited (dashboard): {name} (YAML mode)[/dim]")


async def _ask(message: str) -> bool:
    return bool(
        await questionary.confirm(
            message, default=False, style=QUESTIONARY_STYLE
        ).unsafe_ask_async()
    )


async def _choose(message: str, choices: list[str]) -> str | None:
    """Pick one of ``choices``; None means skip."""
    skip = "Skip (leave it as it is)"
    answer = await questionary.select(
        message, choices=[*choices, skip], style=QUESTIONARY_STYLE
    ).unsafe_ask_async()
    return None if answer == skip else str(answer)


def _options(result: AuditResult) -> dict[str, list[str]]:
    """For each missing entity ID, the replacements to offer: the suggestion, then similar names."""
    options: dict[str, list[str]] = {}
    for f in result.findings:
        if f.broken and f.ref_kind == "entity_id" and f.value not in options:
            found = ([f.suggestion] if f.suggestion else []) + list(f.similar)
            if found:
                options[f.value] = found
    return options


def _print_recap(result: AuditResult, fixed: set[str]) -> None:
    """Say what ``--fix`` cannot change, so the report does not look unchanged."""
    left = [f for f in result.findings if f.in_template or f.value not in fixed]
    if not left:
        console.print("\n  Nothing left to fix.")
        return
    counts = Counter(f.status for f in left)
    parts = ", ".join(f"{n} {status}" for status, n in counts.items())
    console.print(
        f"\n  [bold]{len(left)}[/bold] finding(s) left that --fix did not change: {parts}."
        "\n  [dim]Edit those by hand (see the hints above), or run `zigporter audit`.[/dim]"
    )


async def fix_references(ha: HAClient, snapshot: HASnapshot, result: AuditResult) -> bool:
    """Walk the missing references, then apply the accepted ones in one journaled rewrite.

    A reference with a single suggestion is a yes/no question; one with similar names is a
    choice between them and "skip". Nothing is replaced unless you say so.
    """
    options = _options(result)
    candidates = build_reference_fix_plan(snapshot, {old: new[0] for old, new in options.items()})
    accepted: dict[str, str] = {}
    for old, found in options.items():
        places = sum(1 for r in candidates.rewrites if old in r.mapping)
        if not places:
            console.print(f"  [dim]{old}: only quoted in text, not offered (fix it by hand)[/dim]")
        elif len(found) == 1:
            if await _ask(f"Replace {old} with {found[0]} in {places} item(s)?"):
                accepted[old] = found[0]
        else:
            labelled = [f"{found[0]} (suggested)" if result.suggestions.get(old) else found[0]]
            labelled += found[1:]
            picked = await _choose(f"Replace {old} ({places} item(s)) with:", labelled)
            if picked:
                accepted[old] = picked.removesuffix(" (suggested)")
    if not accepted:
        console.print("\n  Nothing to fix.")
        _print_recap(result, set())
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
    _print_recap(result, set(accepted))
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
        return 0 if await fix_references(ha, snapshot, result) else 1

    failing = result.findings if include_warnings else result.broken
    return EXIT_BROKEN if fail_on_broken and failing else 0


def audit_command(ha_url: str, token: str, verify_ssl: bool, **options: bool) -> None:
    code = asyncio.run(run_audit(ha_url, token, verify_ssl, **options))
    if code:
        raise typer.Exit(code=code)
