"""Load config/pipeline.yaml and initialize Earth Engine."""

import os
from functools import lru_cache
from pathlib import Path

import yaml

from geepipe.data_access import repo_root


@lru_cache(maxsize=1)
def pipeline_config() -> dict:
    with open(repo_root() / "config" / "pipeline.yaml") as fh:
        return yaml.safe_load(fh)


def init_ee(project: str | None = None) -> None:
    """Initialize Earth Engine against ``project`` (default: EE_PROJECT, then config)."""
    import ee

    project = project or os.environ.get("EE_PROJECT") or pipeline_config()["ee_project"]
    try:
        ee.Initialize(project=project)
    except ee.EEException as exc:
        raise RuntimeError(
            f"Earth Engine initialization failed for project {project!r}: {exc}\n"
            "Re-authenticate with:  uv run earthengine authenticate --auth_mode=localhost"
        ) from exc


def runs_dir() -> Path:
    return repo_root() / "data" / "runs"
