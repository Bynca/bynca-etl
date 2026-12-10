import importlib.util
import json
import subprocess
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "bootstrap", Path(__file__).parents[1] / "tools/bootstrap/bootstrap.py"
)
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)


class FakeGcloud:
    """Simula un bucket: lo crea e aggiorna come farebbe gcloud."""

    def __init__(self, bucket: dict | None = None) -> None:
        self.bucket, self.calls = bucket, []

    def __call__(self, cmd):
        self.calls.append(cmd)
        verb = cmd[3]
        if verb == "describe":
            if self.bucket is None:
                return subprocess.CompletedProcess(cmd, 1, "", "ERROR: 404 bucket not found")
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.bucket), "")
        if verb == "create":
            self.bucket = {
                "uniform_bucket_level_access": True,
                "public_access_prevention": "enforced",
            }
        if "--versioning" in cmd:
            self.bucket["versioning_enabled"] = True
        return subprocess.CompletedProcess(cmd, 0, "", "")


def test_state_bucket_is_created_then_second_run_changes_nothing():
    # #6 AC4: idempotente
    gcloud = FakeGcloud()
    first = bootstrap.ensure_state_bucket("prj", "europe-west1", "prj-tfstate", False, gcloud)
    assert len(first) == 2 and gcloud.bucket["versioning_enabled"] is True
    assert "--location=europe-west1" in gcloud.calls[1]
    assert bootstrap.ensure_state_bucket("prj", "europe-west1", "prj-tfstate", False, gcloud) == []


def test_existing_bucket_without_versioning_is_fixed():
    gcloud = FakeGcloud(
        {"uniform_bucket_level_access": True, "public_access_prevention": "enforced"}
    )
    changes = bootstrap.ensure_state_bucket("prj", "europe-west1", "prj-tfstate", False, gcloud)
    assert changes == ["gcloud storage buckets update gs://prj-tfstate --versioning"]


def test_dry_run_only_reads():
    gcloud = FakeGcloud()
    changes = bootstrap.ensure_state_bucket("prj", "europe-west1", "prj-tfstate", True, gcloud)
    assert len(changes) == 2
    assert [c[3] for c in gcloud.calls] == ["describe"]
