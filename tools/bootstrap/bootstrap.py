import argparse
import tomllib
from pathlib import Path


def main() -> None:
    p = argparse.ArgumentParser(description="ETL bootstrap CLI")
    p.add_argument("--config", type=Path, default=Path("tools/bootstrap/config.example.toml"))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--step", choices=["all", "gcp", "scaffold", "harness"], default="all")
    a = p.parse_args()
    cfg = tomllib.loads(a.config.read_text(encoding="utf-8"))
    proj = cfg["project"]
    svc = cfg["services"]
    mode = "DRY-RUN" if a.dry_run else "RUN"
    print(f"[{mode}] {proj['name']} | {proj['gcp_project_id']} ({proj['gcp_region']})")
    print(f"Step: {a.step} | Cloud Run: {svc['cloud_run_service']}")


if __name__ == "__main__":
    main()
