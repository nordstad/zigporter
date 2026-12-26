"""audit command: find references to entities and devices that do not exist."""

import asyncio
import json

import typer
from rich.console import Console
from rich.markup import escape

from zigporter.audit import AuditResult, audit_references
from zigporter.ha_client import HAClient
from zigporter.rename_plan import CONTEXT_LABEL, fetch_ha_snapshot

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
            }
            for f in result.findings
        ],
    }


def display_result(result: AuditResult) -> None:
    if result.findings:
        console.print()
    for f in result.findings:
        colour = "red" if f.broken else "yellow"
        label = CONTEXT_LABEL.get(f.item_kind, f.item_kind)
        where = escape(f.path) + (" (template)" if f.in_template else "")
        console.print(f"  [{colour}]{f.status:9}[/{colour}] [cyan]{f.value}[/cyan]")
        console.print(f"  [dim]{'':9} {label}  {escape(f.item_name)}  ·  {where}[/dim]")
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


async def run_audit(
    ha_url: str,
    token: str,
    verify_ssl: bool,
    *,
    json_output: bool = False,
    fail_on_broken: bool = False,
    include_warnings: bool = False,
) -> int:
    """Run the audit and return the exit code: 0, or 2 when the failure condition is met."""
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

    failing = result.findings if include_warnings else result.broken
    return EXIT_BROKEN if fail_on_broken and failing else 0


def audit_command(ha_url: str, token: str, verify_ssl: bool, **options: bool) -> None:
    code = asyncio.run(run_audit(ha_url, token, verify_ssl, **options))
    if code:
        raise typer.Exit(code=code)
