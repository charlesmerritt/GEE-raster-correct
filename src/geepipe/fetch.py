"""
``geepipe fetch``: materialize a run's ``dest=local`` exports on disk, optionally in R2.

Reads ``data/runs/<run>/manifest.json``, checks each export task, downloads finished
image assets to GeoTIFF and table assets to CSV beside the manifest, and records what was
fetched. Re-running skips files already on disk, so it can be polled or resumed.
"""

import json
import logging
import time

import ee

from geepipe import data_access, download
from geepipe.config import runs_dir

logger = logging.getLogger(__name__)

TERMINAL_FAILURES = {"FAILED", "CANCELLED", "CANCEL_REQUESTED"}


def task_state(task_id: str | None, asset_id: str) -> tuple[str, str | None]:
    """(state, error). A record without a task id (submitted elsewhere) counts as COMPLETED
    once its asset exists."""
    if task_id is None:
        return ("COMPLETED" if download.asset_exists(asset_id) else "NOT_SUBMITTED"), None
    (status,) = ee.data.getTaskStatus(task_id)
    return status["state"], status.get("error_message")


def fetch(run: str, wait: bool = False, poll_seconds: int = 300, r2: bool = False, delete_assets: bool = False) -> dict:
    run_dir = runs_dir() / run
    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    records = [e for e in manifest.get("exports", []) if e.get("asset_id")]
    if not records:
        raise RuntimeError(f"{run} has no asset exports to fetch (dest was {manifest['params'].get('dest')!r})")

    fetched = manifest.get("fetched", {})
    while True:
        waiting = []
        for rec in records:
            ext = ".tif" if rec["kind"] == "image" else ".csv"
            out = run_dir / f"{rec['description']}{ext}"
            if out.exists():
                fetched[rec["description"]] = str(out.relative_to(data_access.repo_root()))
                continue
            state, error = task_state(rec.get("task_id"), rec["asset_id"])
            if state in TERMINAL_FAILURES:
                raise RuntimeError(f"export {rec['description']} {state}: {error}")
            if state != "COMPLETED":
                waiting.append(f"{rec['description']} ({state})")
                continue
            if rec["kind"] == "image":
                download.image_to_geotiff(rec["asset_id"], out)
            else:
                download.table_to_csv(rec["asset_id"], out)
            fetched[rec["description"]] = str(out.relative_to(data_access.repo_root()))
            if delete_assets:
                ee.data.deleteAsset(rec["asset_id"])
        if not waiting or not wait:
            break
        logger.info("waiting on %s; next check in %ds", ", ".join(waiting), poll_seconds)
        time.sleep(poll_seconds)

    manifest["fetched"] = fetched
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))

    uploaded = []
    if r2 and not waiting:
        for f in sorted(run_dir.iterdir()):
            if f.is_file() and not f.name.endswith(".part"):
                uploaded.append(data_access.upload(f))
    return {"run": run, "fetched": fetched, "waiting": waiting, "uploaded": uploaded}
