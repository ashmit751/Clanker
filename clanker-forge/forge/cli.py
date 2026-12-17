"""Typer CLI entrypoint (`forge ...`) for Clanker Forge."""

from __future__ import annotations

import sys
from typing import Optional

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from forge.config import load_config
from forge.evals.runner import run_eval_suite
from forge.ingest.indexer import index_repositories
from forge.ingest.repos import add_repo, load_repos, remove_repo, update_repos
from forge.modelfiles import build_modelfiles
from forge.ollama_client import OllamaError
from forge.pipeline.engine import ForgePipeline

app = typer.Typer(name="forge", help="Clanker Forge — Local Ollama RAG & step-by-step runner", add_completion=False)
repos_app = typer.Typer(help="Manage curated repository knowledge base (`repos.yaml`)")
app.add_typer(repos_app, name="repos")

console = Console()


@repos_app.command("list")
def repos_list() -> None:
    """List configured repositories and their local commit hashes."""
    cfg = load_config()
    repos = load_repos(cfg)
    table = Table(title="Clanker Forge Repositories")
    table.add_column("Name", style="cyan")
    table.add_column("License", style="green")
    table.add_column("Tags")
    table.add_column("Commit")
    for r in repos:
        table.add_row(r.name, r.license, ", ".join(r.tags), (r.commit_hash or "-")[:12])
    console.print(table)


@repos_app.command("add")
def repos_add(
    url: str = typer.Argument(..., help="Git URL of repository to add"),
    name: Optional[str] = typer.Option(None, "--name", help="Short repository alias"),
    license_name: str = typer.Option("MIT", "--license", help="SPDX license identifier"),
    tag: list[str] = typer.Option([], "--tag", help="Topic/stack tags (repeatable)"),
    include: list[str] = typer.Option([], "--include", help="Path prefix/glob to include (repeatable)"),
    exclude: list[str] = typer.Option([], "--exclude", help="Path prefix/glob to exclude (repeatable)"),
) -> None:
    """Register a repository in `repos.yaml`."""
    cfg = load_config()
    try:
        entry = add_repo(cfg, url=url, name=name, license_name=license_name, tags=tag, include_paths=include, exclude_paths=exclude)
        console.print(f"[green]Added repo:[/green] {entry.name} ({entry.license})")
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)


@repos_app.command("remove")
def repos_remove(
    name: str = typer.Argument(..., help="Repository alias to remove"),
    keep_files: bool = typer.Option(False, "--keep-files", help="Keep local clone in ./data/repos"),
) -> None:
    """Remove a repository from `repos.yaml`."""
    cfg = load_config()
    ok = remove_repo(cfg, name=name, delete_clone=not keep_files)
    if not ok:
        console.print(f"[red]Repository '{name}' not found.[/red]")
        raise typer.Exit(code=1)
    console.print(f"[green]Removed repository '{name}'.[/green]")


@repos_app.command("update")
def repos_update(
    names: list[str] = typer.Argument(None, help="Optional subset of repo names to clone/update"),
) -> None:
    """Shallow-clone or update repositories into `./data/repos`."""
    cfg = load_config()
    console.print("Updating curated repositories...")
    results = update_repos(cfg, names=names or None)
    table = Table(title="Repository Update Results")
    table.add_column("Repo", style="cyan")
    table.add_column("Status")
    table.add_column("Commit")
    table.add_column("Detail")
    for res in results:
        style = "green" if res["status"] in ("cloned", "updated") else "red"
        table.add_row(res["name"], f"[{style}]{res['status']}[/{style}]", res.get("commit_hash", "-"), res.get("detail", res.get("license", "")))
    console.print(table)


@app.command("index")
def cmd_index(
    repo: Optional[list[str]] = typer.Option(None, "--repo", help="Index only specified repo(s)"),
    force: bool = typer.Option(False, "--force", help="Force re-indexing unchanged files"),
) -> None:
    """Walk repos, chunk code/markdown, and upsert embeddings into local ChromaDB."""
    cfg = load_config()
    try:
        stats = index_repositories(
            cfg,
            repo_names=repo or None,
            force_reindex=force,
            progress_cb=lambda msg: console.print(f"[dim]{msg}[/dim]"),
        )
        console.print(
            f"[green]Index complete:[/green] repos={stats['repos_scanned']} "
            f"indexed={stats['files_indexed']} skipped={stats['files_skipped']} "
            f"chunks={stats['chunks_added']} deleted={stats['files_deleted']}"
        )
    except OllamaError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)


@app.command("build")
def cmd_build(
    base: Optional[str] = typer.Option(None, "--base", help="Base Ollama model (default from forge.toml)"),
    role: Optional[list[str]] = typer.Option(None, "--role", help="Build only specific role(s)"),
    write_only: bool = typer.Option(False, "--write-only", help="Write Modelfiles without calling `ollama create`"),
) -> None:
    """Generate role Modelfiles (`forge-coder`, `forge-explainer`, `forge-planner`) and run `ollama create`."""
    cfg = load_config()
    try:
        res = build_modelfiles(cfg, base_model=base, roles=role or None, execute_create=not write_only)
        for item in res:
            console.print(f"[green]{item['status'].upper()}[/green] {item['role']} -> {item['modelfile']}")
    except Exception as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)


@app.command("ask")
def cmd_ask(
    prompt: str = typer.Argument(..., help="Task or question for Clanker Forge"),
    model: Optional[str] = typer.Option(None, "--model", help="Override Ollama model"),
    fast: bool = typer.Option(False, "--fast", help="Skip PLAN and VERIFY stages"),
    no_rag: bool = typer.Option(False, "--no-rag", help="Disable repository retrieval"),
) -> None:
    """Run a prompt through the step-by-step Clanker Forge pipeline and stream output."""
    cfg = load_config()
    pipeline = ForgePipeline(cfg)
    streaming_started = False
    try:
        for ev in pipeline.run_stream(prompt=prompt, model=model, fast_mode=fast, use_rag=not no_rag):
            if ev.stage == "ASSEMBLE" and ev.token is not None:
                if not streaming_started:
                    console.print("\n[bold cyan]── Final Answer ──[/bold cyan]")
                    streaming_started = True
                sys.stdout.write(ev.token)
                sys.stdout.flush()
            elif ev.stage == "DONE":
                sys.stdout.write("\n")
                console.print(f"[dim]{ev.detail}[/dim]")
            elif ev.stage != "ASSEMBLE":
                step_info = f" [{ev.step}/{ev.total_steps}]" if ev.step and ev.total_steps else ""
                console.print(f"[bold]{ev.stage}{step_info}[/bold] ({ev.status}): {ev.detail}")
    except OllamaError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    finally:
        pipeline.close()


@app.command("serve")
def cmd_serve(
    host: Optional[str] = typer.Option(None, "--host", help="Bind host"),
    port: Optional[int] = typer.Option(None, "--port", help="Bind port"),
) -> None:
    """Start OpenAI-compatible Clanker Forge FastAPI server."""
    cfg = load_config()
    from forge.api.server import create_app

    fastapi_app = create_app(cfg)
    uvicorn.run(fastapi_app, host=host or cfg.api.host, port=port or cfg.api.port)


@app.command("eval")
def cmd_eval(
    model: Optional[str] = typer.Option(None, "--model", help="Ollama model under evaluation"),
    with_rag: bool = typer.Option(False, "--with-rag", help="Evaluate with repo retrieval"),
    without_rag: bool = typer.Option(False, "--without-rag", help="Evaluate without repo retrieval"),
    fast: bool = typer.Option(False, "--fast", help="Use --fast mode during evals"),
    limit: Optional[int] = typer.Option(None, "--limit", help="Run only first N starter tasks"),
) -> None:
    """Run starter eval suite and print a comparison table."""
    cfg = load_config()
    if not with_rag and not without_rag:
        run_with = True
        run_without = True
    else:
        run_with = with_rag
        run_without = without_rag

    try:
        report = run_eval_suite(
            cfg,
            model=model,
            with_rag=run_with,
            without_rag=run_without,
            fast_mode=fast,
            limit=limit,
        )
    except OllamaError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)

    table = Table(title=f"Clanker Forge Eval Comparison (model={report['model']}, fast={fast})")
    table.add_column("Task ID", style="cyan")
    table.add_column("Cat")
    if "with_rag" in report["modes"]:
        table.add_column("With RAG", justify="right")
        table.add_column("Cites", justify="right")
    if "without_rag" in report["modes"]:
        table.add_column("Without RAG", justify="right")

    by_id: dict[str, dict[str, dict]] = {}
    for mode_key, rows in report["modes"].items():
        for r in rows:
            by_id.setdefault(r["task_id"], {})[mode_key] = r

    for tid, mdict in by_id.items():
        sample = next(iter(mdict.values()))
        cols = [tid, sample["category"]]
        if "with_rag" in report["modes"]:
            wr = mdict.get("with_rag", {})
            cols.append(f"{wr.get('score_pct', 0.0)}%")
            cols.append(str(wr.get("citations_count", 0)))
        if "without_rag" in report["modes"]:
            wo = mdict.get("without_rag", {})
            cols.append(f"{wo.get('score_pct', 0.0)}%")
        table.add_row(*cols)

    console.print(table)
    for mode_key, summ in report["summary"].items():
        console.print(
            f"[bold]{mode_key}[/bold]: avg={summ['avg_score_pct']}% | "
            f"sandbox={summ['sandbox_pass_count']}/{summ['sandbox_total']} | "
            f"avg_citations={summ['avg_citations']} | avg_time={summ['avg_duration_s']}s"
        )
    console.print(f"[dim]Report written to {report['report_path']}[/dim]")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
