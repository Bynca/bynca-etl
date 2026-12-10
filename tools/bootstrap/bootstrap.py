"""Bootstrap di un ambiente (livello 1, ADR 0002). Idempotente: si può rilanciare quando si vuole.

Oggi crea il bucket dello stato di Terraform (#6).
API di base, WIF e account Terraform arrivano con #7 e #8.
"""

import argparse
import json
import shlex
import subprocess
import tomllib
from collections.abc import Callable
from pathlib import Path

Runner = Callable[[list[str]], subprocess.CompletedProcess]


def _gcloud(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def state_bucket_name(project_id: str) -> str:
    return f"{project_id}-tfstate"


def ensure_state_bucket(
    project: str, region: str, bucket: str, dry_run: bool, run: Runner = _gcloud
) -> list[str]:
    """Bucket con versioning, accesso uniforme, niente accesso pubblico; restituisce i comandi."""
    url = f"gs://{bucket}"
    found = run(
        ["gcloud", "storage", "buckets", "describe", url, f"--project={project}", "--format=json"]
    )
    todo: list[list[str]] = []
    if found.returncode != 0:
        if "404" not in found.stderr and "not found" not in found.stderr.lower():
            raise RuntimeError(f"lettura di {url} fallita: {found.stderr.strip()}")
        todo.append(
            [
                "gcloud", "storage", "buckets", "create", url, f"--project={project}",
                f"--location={region}", "--uniform-bucket-level-access",
                "--public-access-prevention",
            ]
        )  # fmt: skip
        todo.append(["gcloud", "storage", "buckets", "update", url, "--versioning"])
    else:
        info = json.loads(found.stdout)
        if not info.get("versioning_enabled"):
            todo.append(["gcloud", "storage", "buckets", "update", url, "--versioning"])
        if not info.get("uniform_bucket_level_access"):
            todo.append(
                ["gcloud", "storage", "buckets", "update", url, "--uniform-bucket-level-access"]
            )
        if info.get("public_access_prevention") != "enforced":
            todo.append(
                ["gcloud", "storage", "buckets", "update", url, "--public-access-prevention"]
            )

    for cmd in todo:
        print(("[dry-run] " if dry_run else "$ ") + shlex.join(cmd))
        if not dry_run:
            done = run(cmd)
            if done.returncode != 0:
                raise RuntimeError(f"comando fallito: {done.stderr.strip()}")
    return [shlex.join(cmd) for cmd in todo]


def main() -> None:
    p = argparse.ArgumentParser(description="Bootstrap di un ambiente GCP (ADR 0002)")
    p.add_argument("--config", type=Path, default=Path("tools/bootstrap/config.example.toml"))
    p.add_argument("--dry-run", action="store_true", help="mostra i comandi senza eseguirli")
    p.add_argument("--step", choices=["all", "state"], default="all")
    a = p.parse_args()
    cfg = tomllib.loads(a.config.read_text(encoding="utf-8"))
    proj = cfg["project"]
    project, region = proj["gcp_project_id"], proj["gcp_region"]
    print(f"[{'DRY-RUN' if a.dry_run else 'RUN'}] {proj['name']} | {project} ({region})")

    if a.step in ("all", "state"):
        bucket = state_bucket_name(project)
        changes = ensure_state_bucket(project, region, bucket, a.dry_run)
        print(
            f"Bucket dello stato gs://{bucket}: "
            + ("Nessuna modifica" if not changes else f"{len(changes)} modifiche")
        )


if __name__ == "__main__":
    main()
