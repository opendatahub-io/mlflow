"""Commands for inspecting Agent Plugin packages."""

import json
from dataclasses import asdict
from typing import Literal

import click

from mlflow.entities.skill_source import GitSource, OCISource, ZipSource
from mlflow.exceptions import MlflowException
from mlflow.genai.agent_plugins import introspect_agent_plugin


@click.group("agent-plugins")
def commands():
    """Inspect Agent Plugin packages and their members."""


@commands.command("introspect")
@click.option("--source", required=True, help="Local directory or remote package source.")
@click.option(
    "--source-type",
    type=click.Choice(["git", "oci", "zip"]),
    help="Disambiguate an external source. Otherwise infer the type from --source.",
)
@click.option("--ref", help="Git branch, tag, or commit to inspect.")
@click.option("--subpath", help="Relative directory within the source to use as the plugin root.")
def introspect_command(
    source: str,
    source_type: Literal["git", "oci", "zip"] | None,
    ref: str | None,
    subpath: str | None,
):
    """Print a JSON preview without registry writes or artifact uploads.

    SOURCE can be a local directory, Git URL, OCI image, ZIP URL, or existing MLflow
    artifact URI. Recoverable problems appear in the warnings list. Invalid selected
    manifests, invalid Skills, and unsafe paths fail the command.
    """
    if ref is not None and source_type in ("oci", "zip"):
        raise click.UsageError("--ref applies to Git sources only.")

    try:
        if source_type == "git":
            preview = introspect_agent_plugin(source=GitSource(source, ref=ref, subpath=subpath))
        elif source_type == "oci":
            preview = introspect_agent_plugin(source=OCISource(source, subpath=subpath))
        elif source_type == "zip":
            preview = introspect_agent_plugin(source=ZipSource(source, subpath=subpath))
        else:
            preview = introspect_agent_plugin(source=source, ref=ref, subpath=subpath)
    except MlflowException as e:
        raise click.ClickException(e.message) from e

    click.echo(json.dumps(asdict(preview), indent=2))
