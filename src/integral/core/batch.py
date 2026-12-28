#!/usr/bin/env python3
"""
scw_distributor.py
Splits a Science Window list into batch jobs for Kubernetes. Not supported yet.
"""

from pathlib import Path

import typer
from rich.console import Console

app = typer.Typer(help="INTEGRAL Science Window Batch Workload Partitioner (not supported yet)")
console = Console(stderr=True)


@app.command()
def partition(
    scw_file: Path = typer.Argument(..., help="Text file containing one ScW ID per line"),
    chunk_size: int = typer.Option(
        10, "--chunk-size", "-c", help="Number of ScWs per batch worker"
    ),
    output_dir: Path = typer.Option(
        Path("./k8s/batches"), "--output-dir", "-o", help="Output directory for manifests"
    ),
):
    """Not supported yet: no worker reads these batches, so this stops with an error."""
    console.print(
        "[bold red]Error: Kubernetes batch processing is not supported yet.[/bold red]\n"
        "The batch image does not contain OSA and no worker reads the batch files, so none were "
        "written. Use `integral analyse` to run a reduction."
    )
    raise typer.Exit(code=1)


def main():
    app()


if __name__ == "__main__":
    main()
