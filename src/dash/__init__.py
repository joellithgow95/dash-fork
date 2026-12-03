import asyncio
import logging
import os
import signal
from typing import TYPE_CHECKING

import click
import uvicorn

from dash.config import Settings

if TYPE_CHECKING:
    from dash.sources.common import Report, Source


@click.group()
def main() -> None:
    """dash: always-on assistant with its own agent, memories and connected apps."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@main.command()
def migrate() -> None:
    """Upgrade the database schema to head. Needs DATABASE_URL."""
    from dash.db import migrate as run

    run(Settings.from_env().database_url)


@main.command()
@click.option(
    "--host",
    default="127.0.0.1",
    show_default=True,
    help="Address to bind. Use 0.0.0.0 only inside a container.",
)
@click.option("--port", default=8000, show_default=True, help="Port to bind.")
def serve(*, host: str, port: int) -> None:
    """Run the web UI and API."""
    uvicorn.run("dash.web:create_production_app", factory=True, host=host, port=port)


@main.command()
@click.option(
    "--host",
    default="127.0.0.1",
    show_default=True,
    help="Address to bind. Use 0.0.0.0 only inside the sandbox pod.",
)
@click.option("--port", default=8001, show_default=True, help="Port to bind.")
def files(*, host: str, port: int) -> None:
    """Run the read-only git files service over bare hub repositories."""
    uvicorn.run(
        "dash.files.service:create_files_production_app", factory=True, host=host, port=port
    )


@main.command()
@click.option(
    "--source",
    "-s",
    "specs",
    multiple=True,
    envvar="SCRAPE_SOURCES",
    help="web:<url>. Repeatable, or space-separated in SCRAPE_SOURCES.",
)
@click.option("--dry-run", is_flag=True, help="Fetch and print new items without enqueuing.")
def scrape(*, specs: tuple[str, ...], dry_run: bool) -> None:
    """Fetch real-world updates and enqueue new ones for the worker. Run it from a cron."""
    from dash import telemetry
    from dash.sources.common import Source

    telemetry.setup("dash-scrape")

    try:
        sources = [Source.parse(spec) for spec in specs]
    except ValueError as ex:
        raise click.BadParameter(str(ex), param_hint="--source") from ex
    database_url = os.environ.get("DATABASE_URL")
    if not sources and not database_url:
        raise click.UsageError(
            "No sources: pass --source, set SCRAPE_SOURCES, or set DATABASE_URL."
        )
    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    sources, report = asyncio.run(_scrape(sources, redis_url, database_url, dry_run=dry_run))
    for item in report.enqueued:
        click.echo(f"{'new' if dry_run else 'enqueued'} {item.source} {item.title} <{item.url}>")
    for source, error in report.failed.items():
        click.echo(f"failed {source}: {error}", err=True)
    click.echo(
        f"{len(sources)} sources, {report.found} items, {len(report.enqueued)} new, "
        f"{len(report.failed)} failed",
        err=True,
    )
    if report.failed and len(report.failed) == len(sources):
        raise SystemExit(1)


async def _scrape(
    sources: list["Source"], redis_url: str, database_url: str | None, *, dry_run: bool
) -> tuple[list["Source"], "Report"]:
    """Return every scraped source and the report for the given and the due stored sources."""
    from datetime import UTC, datetime

    from dash.db import Store
    from dash.sources.common import Source
    from dash.sources.db import SourceStore
    from dash.sources.scrape import run

    if not database_url:
        return sources, await run(sources, redis_url, dry_run=dry_run)
    now = datetime.now(UTC)
    async with Store.connect(database_url) as store:
        stored = SourceStore(store.sessions)
        due = await stored.due(now)
        sources = list(dict.fromkeys([*sources, *(Source(row.kind, row.target) for row in due)]))
        report = await run(sources, redis_url, dry_run=dry_run)
        if not dry_run:
            await stored.mark_checked([row.id for row in due], now)
    return sources, report


@main.command()
def dream() -> None:
    """Queue a job that folds recent conversations into the wiki. Run it from a cron."""
    queued = asyncio.run(_dream(os.environ.get("REDIS_URL", "redis://localhost:6379/0")))
    click.echo(f"queued dream {queued}" if queued else "a dream is already queued")


async def _dream(redis_url: str) -> str | None:
    """Return the id of the queued dream job, or None if one is already waiting."""
    from dash.queue import Queue

    queue = Queue.from_url(redis_url)
    try:
        return await queue.enqueue_dream()
    finally:
        await queue.close()


@main.command()
def worker() -> None:
    """Consume the job queue and answer with the agent."""
    asyncio.run(_worker())


async def _worker() -> None:
    from pathlib import Path

    import httpx
    from pydantic_ai import UsageLimits
    from pydantic_ai.toolsets import AbstractToolset

    from dash import telemetry
    from dash.agent import Engine, build_agent, build_model, mcp
    from dash.agent.classifier import LlmClassifier
    from dash.agent.deps import TurnDeps
    from dash.agent.hubs import Workspaces
    from dash.agent.policy import ToolPolicy
    from dash.agent.sandbox import Sandbox, private_key_copy
    from dash.agent.tools import (
        artifact_tools,
        hub_tools,
        inbox_tools,
        memory_tools,
        routine_tools,
        sandbox_tools,
        source_tools,
        thread_tools,
        web_tools,
        wiki_tools,
        workflow_tools,
    )
    from dash.agent.web import Fetcher
    from dash.agent.workspace import parse_profiles
    from dash.artifacts.db import ArtifactStore
    from dash.artifacts.git import ArtifactWriter
    from dash.artifacts.service import ArtifactService
    from dash.catalog import Catalog
    from dash.db import Store
    from dash.files.client import FilesClient
    from dash.github.db import GitHubStore
    from dash.github.review import GitHubReviewer
    from dash.inbox.db import InboxStore
    from dash.memory import Bedrock
    from dash.model_catalog import ModelCatalog
    from dash.queue import Queue
    from dash.routines import utcnow
    from dash.routines.db import RoutineStore
    from dash.routines.models import RoutineLimits
    from dash.sources.db import SourceStore
    from dash.threads.db import TaskStore
    from dash.wiki import Wiki, with_wiki
    from dash.worker import Worker
    from dash.workflows.db import WorkflowStore

    telemetry.setup("dash-worker")
    settings = Settings.from_env()
    if settings.wiki_enabled and not settings.sandbox_host:
        raise click.UsageError("WIKI=on needs SANDBOX_HOST.")
    catalog = Catalog.parse(settings.workspace_catalog)
    if not catalog.empty and not settings.sandbox_host:
        raise click.UsageError("WORKSPACE_CATALOG needs SANDBOX_HOST.")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    bedrock = Bedrock(settings.embed_model, settings.extract_model)
    model = build_model(settings.agent_model, settings.agent_base_url, settings.agent_api_key)
    choices = ModelCatalog.parse(settings.agent_models).choices
    models = {c.id: build_model(c.model, c.base_url, c.api_key()) for c in choices}
    policy = ToolPolicy.parse(settings.agent_tool_policy)
    classifier = LlmClassifier(f"bedrock:{settings.extract_model}", settings.agent_auto_timeout)
    servers = [mcp.ServerTools.connect(s) for s in mcp.parse(settings.agent_mcp_servers)]
    queue = Queue.from_url(settings.redis_url)
    files_client = (
        FilesClient(settings.files_url, max_bytes=settings.files_max_bytes)
        if settings.files_url
        else None
    )
    async with (
        Store.connect(settings.database_url) as store,
        httpx.AsyncClient(timeout=20, headers={"User-Agent": "dash"}) as http,
    ):
        inbox = InboxStore(store.sessions)
        workflows = WorkflowStore(store.sessions)
        routines = RoutineStore(store.sessions)
        tasks = TaskStore(store.sessions)
        artifact_store = ArtifactStore(store.sessions)
        wiki = None
        sandbox = None
        workspaces = None
        artifact_service = None
        toolsets: list[AbstractToolset[TurnDeps]] = [
            web_tools(Fetcher(http)),
            memory_tools(store, bedrock),
            inbox_tools(inbox, artifact_store),
            thread_tools(tasks, store),
            source_tools(SourceStore(store.sessions)),
            routine_tools(
                routines,
                RoutineLimits(
                    agent_floor_minutes=settings.routine_agent_floor_minutes,
                    agent_max=settings.routine_agent_max,
                    timezone=settings.routine_timezone,
                ),
                utcnow,
            ),
            workflow_tools(workflows, models.keys(), catalog),
        ]
        profiles = parse_profiles(settings.workspace_profiles) if settings.sandbox_host else {}
        if settings.sandbox_host:
            key = private_key_copy(Path(settings.sandbox_key_path))
            sandbox = Sandbox(
                settings.sandbox_host, settings.sandbox_port, settings.sandbox_user, key
            )
            if settings.wiki_enabled:
                profiles = with_wiki(profiles)
                wiki = Wiki(sandbox)
                toolsets.append(wiki_tools(wiki))
            workspaces = Workspaces(catalog, store, sandbox, profiles, hub_sync=files_client)
            if not catalog.empty:
                toolsets.append(hub_tools(workspaces))
            toolsets.append(sandbox_tools(sandbox, profiles, workspaces))
            writer = ArtifactWriter(sandbox, max_bytes=settings.files_max_bytes)
            artifact_service = ArtifactService(artifact_store, writer, files=files_client)
            toolsets.append(
                artifact_tools(artifact_service, profiles=profiles, workspaces=workspaces)
            )
        agent = build_agent(
            model,
            toolsets=toolsets,
            policy=policy,
            classifier=classifier,
            web_search=settings.agent_web_search,
            thinking=settings.agent_thinking,
        )
        limits = UsageLimits(
            request_limit=settings.agent_request_limit,
            tool_calls_limit=settings.agent_tool_call_limit,
        )
        engine = Engine(agent, limits, servers=servers, policy=policy, classifier=classifier)
        dream_engine = Engine(
            build_agent(model, toolsets=toolsets, policy=policy, thinking=settings.agent_thinking),
            limits,
            policy=policy,
        )
        try:
            await Worker(
                store=store,
                inbox=inbox,
                queue=queue,
                agent=engine,
                embedder=bedrock,
                extractor=bedrock,
                top_k=settings.memory_top_k,
                reviewer=GitHubReviewer(GitHubStore(store.sessions)),
                wiki=wiki,
                dream_agent=dream_engine if wiki else None,
                catalog=catalog,
                models=models,
                allow_skip=settings.agent_allow_skip,
                workflows=workflows,
                routines=routines,
                sandbox=sandbox,
                tasks=tasks,
                artifacts=artifact_service,
                thread_idle_days=settings.thread_idle_days,
                turn_timeout_seconds=settings.turn_timeout_seconds,
                workspaces=workspaces,
            ).run(stop)
        finally:
            if files_client is not None:
                await files_client.close()
            await queue.close()
