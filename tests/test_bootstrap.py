import importlib.util
import json
import subprocess
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "bootstrap", Path(__file__).parents[1] / "tools/bootstrap/bootstrap.py"
)
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)

ENV = bootstrap.Env(project="prj", region="europe-west1", repo="Bynca/bynca-etl")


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
    first = bootstrap.ensure_state_bucket(ENV, False, gcloud)
    assert len(first) == 2 and gcloud.bucket["versioning_enabled"] is True
    assert "--location=europe-west1" in gcloud.calls[1]
    assert bootstrap.ensure_state_bucket(ENV, False, gcloud) == []


def test_existing_bucket_without_versioning_is_fixed():
    gcloud = FakeGcloud(
        {"uniform_bucket_level_access": True, "public_access_prevention": "enforced"}
    )
    changes = bootstrap.ensure_state_bucket(ENV, False, gcloud)
    assert changes == ["gcloud storage buckets update gs://prj-tfstate --versioning"]


def test_dry_run_only_reads():
    gcloud = FakeGcloud()
    changes = bootstrap.ensure_state_bucket(ENV, True, gcloud)
    assert len(changes) == 2
    assert [c[3] for c in gcloud.calls] == ["describe"]


class FakeIam:
    """Simula pool, provider, account e policy IAM come li vede gcloud."""

    def __init__(self, provider: dict | None = None) -> None:
        self.pool = True
        self.provider = provider
        self.accounts: set[str] = set()
        self.policies: dict[str, dict] = {}
        self.writes: list[list[str]] = []

    def _ok(self, cmd, out=""):
        return subprocess.CompletedProcess(cmd, 0, out, "")

    def _404(self, cmd):
        return subprocess.CompletedProcess(cmd, 1, "", "ERROR: NOT_FOUND")

    def __call__(self, cmd):
        if "providers" in cmd:
            verb = cmd[cmd.index("providers") + 1]
            if verb == "describe":
                return self._ok(cmd, json.dumps(self.provider)) if self.provider else self._404(cmd)
            self.writes.append(cmd)
            self.provider = {"attributeCondition": "x"}
            return self._ok(cmd)
        if cmd[:3] == ["gcloud", "iam", "workload-identity-pools"]:
            return self._ok(cmd, "{}")
        if cmd[:3] == ["gcloud", "projects", "describe"]:
            return self._ok(cmd, "123\n")
        verb = next(
            v
            for v in cmd
            if v in {"describe", "create", "get-iam-policy", "add-iam-policy-binding"}
        )
        target = cmd[cmd.index(verb) + 1]
        if verb == "describe":
            return self._ok(cmd, "{}") if target in self.accounts else self._404(cmd)
        if verb == "create":
            self.writes.append(cmd)
            self.accounts.add(f"{target}@prj.iam.gserviceaccount.com")
            return self._ok(cmd)
        if verb == "get-iam-policy":
            return self._ok(cmd, json.dumps(self.policies.get(target, {})))
        self.writes.append(cmd)
        member = next(a for a in cmd if a.startswith("--member=")).split("=", 1)[1]
        role = next(a for a in cmd if a.startswith("--role=")).split("=", 1)[1]
        self.policies.setdefault(target, {"bindings": []})["bindings"].append(
            {"role": role, "members": [member]}
        )
        return self._ok(cmd)


ALIGNED = {
    "attributeCondition": "assertion.repository=='Bynca/bynca-etl'",
    "attributeMapping": bootstrap.MAPPING,
}


def wif(fake, dry_run=False):
    return bootstrap.ensure_wif(ENV, dry_run, run=fake)


def test_wif_creates_accounts_and_second_run_changes_nothing():
    # #7 AC1
    fake = FakeIam(dict(ALIGNED))
    first = wif(fake)
    assert not any("providers" in c for c in fake.writes)  # provider già allineato
    project = fake.policies["prj"]["bindings"]
    apply_member = "serviceAccount:terraform-apply@prj.iam.gserviceaccount.com"
    assert {b["role"] for b in project if apply_member in b["members"]} == set(
        bootstrap.APPLY.roles
    )
    plan_wif = fake.policies["terraform-plan@prj.iam.gserviceaccount.com"]["bindings"][0]
    apply_wif = fake.policies["terraform-apply@prj.iam.gserviceaccount.com"]["bindings"][0]
    assert plan_wif["members"][0].endswith("/attribute.repository/Bynca/bynca-etl")
    assert apply_wif["members"][0].endswith("/attribute.ref/refs/heads/main")
    assert len(first) == 21
    assert wif(fake) == []


def test_wif_realigns_a_provider_with_a_different_condition():
    fake = FakeIam({"attributeCondition": "true", "attributeMapping": bootstrap.MAPPING})
    wif(fake)
    assert any("update-oidc" in c for c in fake.writes)


def test_wif_dry_run_writes_nothing():
    fake = FakeIam(dict(ALIGNED))
    assert len(wif(fake, dry_run=True)) == 21
    assert fake.writes == []


def test_base_apis_enables_only_the_missing_ones():
    enabled = set(bootstrap.BASE_APIS[1:])

    def gcloud(cmd):
        if cmd[2] == "enable":
            enabled.update(a for a in cmd[3:] if not a.startswith("--"))
        return subprocess.CompletedProcess(cmd, 0, "\n".join(enabled), "")

    missing = bootstrap.BASE_APIS[0]
    assert bootstrap.ensure_base_apis(ENV, False, gcloud) == [
        f"gcloud services enable {missing} --project=prj"
    ]
    assert bootstrap.ensure_base_apis(ENV, False, gcloud) == []
