"""Bootstrap di un ambiente (livello 1, ADR 0002). Idempotente: si può rilanciare quando si vuole.

Crea il bucket dello stato di Terraform (#6), pool e provider WIF e gli account
terraform-plan e terraform-apply (#7). Prima di tutto attiva le API di base (#21).
"""

import argparse
import json
import shlex
import subprocess
import time
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

Runner = Callable[[list[str]], subprocess.CompletedProcess]

ISSUER = "https://token.actions.githubusercontent.com"
MAPPING = {
    "google.subject": "assertion.sub",
    "attribute.repository": "assertion.repository",
    "attribute.ref": "assertion.ref",
}


@dataclass(frozen=True)
class Account:
    """Account di Terraform: ruoli sul progetto e sul bucket dello stato."""

    account_id: str
    roles: tuple[str, ...]
    bucket_role: str


# Il piano legge soltanto: anche lo stato, senza lucchetto (terraform plan -lock=false).
PLAN = Account(
    "terraform-plan", ("roles/viewer", "roles/iam.securityReviewer"), "roles/storage.objectViewer"
)
# I servizi gestiti da infra/terraform; projectIamAdmin perché Terraform assegna i ruoli di runtime.
APPLY = Account(
    "terraform-apply",
    (
        "roles/serviceusage.serviceUsageAdmin",
        "roles/artifactregistry.admin",
        "roles/run.admin",
        "roles/iam.serviceAccountAdmin",
        "roles/iam.serviceAccountUser",
        "roles/resourcemanager.projectIamAdmin",
        "roles/cloudscheduler.admin",
        "roles/cloudtasks.admin",
        "roles/datastore.owner",
        "roles/logging.configWriter",
        "roles/monitoring.editor",
        "roles/secretmanager.admin",
        "roles/storage.admin",
    ),
    "roles/storage.objectUser",
)


def _gcloud(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def _read(run: Runner, cmd: list[str], what: str) -> dict | None:
    """JSON della risorsa, None se non esiste; errore per qualsiasi altro problema."""
    found = run([*cmd, "--format=json"])
    if found.returncode == 0:
        return json.loads(found.stdout or "{}")
    err = found.stderr.lower()
    if "404" in err or "not found" in err or "not_found" in err:
        return None
    raise RuntimeError(f"lettura di {what} fallita: {found.stderr.strip()}")


def _apply(todo: list[list[str]], dry_run: bool, run: Runner) -> list[str]:
    for cmd in todo:
        print(("[dry-run] " if dry_run else "$ ") + shlex.join(cmd))
        if dry_run:
            continue
        for attempt in range(6):
            done = run(cmd)
            # un account appena creato può non essere visibile per qualche secondo
            if done.returncode == 0 or "does not exist" not in done.stderr or attempt == 5:
                break
            time.sleep(5)
        if done.returncode != 0:
            raise RuntimeError(f"comando fallito: {done.stderr.strip()}")
    return [shlex.join(cmd) for cmd in todo]


def _missing_roles(policy: dict | None, member: str, roles: Sequence[str]) -> list[str]:
    bindings = (policy or {}).get("bindings", [])
    return [
        role
        for role in roles
        if not any(
            b.get("role") == role and member in b.get("members", []) and "condition" not in b
            for b in bindings
        )
    ]


def _grant(
    run: Runner, group: list[str], target: list[str], member: str, roles: Sequence[str], *extra: str
) -> list[list[str]]:
    """Comandi `add-iam-policy-binding` per i ruoli che `member` non ha ancora su `target`."""
    policy = _read(run, [*group, "get-iam-policy", *target], shlex.join(target))
    add = [*group, "add-iam-policy-binding", *target, f"--member={member}"]
    return [[*add, f"--role={role}", *extra] for role in _missing_roles(policy, member, roles)]


@dataclass(frozen=True)
class Env:
    """Un ambiente: un progetto GCP e il ref Git che può modificarlo (ADR 0002)."""

    project: str
    region: str
    repo: str
    apply_ref: str = "refs/heads/main"
    pool: str = "github-actions-pool"
    provider: str = "github-actions-provider"

    @property
    def bucket(self) -> str:
        return f"{self.project}-tfstate"

    def email(self, account_id: str) -> str:
        return f"{account_id}@{self.project}.iam.gserviceaccount.com"


# --- API di base (#21): senza, la pipeline non riesce a leggere il progetto ---

BASE_APIS = [
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "serviceusage.googleapis.com",
    "storage.googleapis.com",
]


def ensure_base_apis(env: Env, dry_run: bool, run: Runner = _gcloud) -> list[str]:
    project = f"--project={env.project}"
    services = ["gcloud", "services"]
    found = run([*services, "list", "--enabled", project, "--format=value(config.name)"])
    if found.returncode != 0:
        raise RuntimeError(f"lettura delle API fallita: {found.stderr.strip()}")
    missing = [api for api in BASE_APIS if api not in found.stdout.split()]
    return _apply([[*services, "enable", *missing, project]] if missing else [], dry_run, run)


# --- Bucket dello stato (#6) ---


def ensure_state_bucket(env: Env, dry_run: bool, run: Runner = _gcloud) -> list[str]:
    """Bucket con versioning, accesso uniforme, niente accesso pubblico; restituisce i comandi."""
    url = f"gs://{env.bucket}"
    buckets = ["gcloud", "storage", "buckets"]
    info = _read(run, [*buckets, "describe", url, f"--project={env.project}"], url)
    update = [*buckets, "update", url]
    if info is None:
        create = [*buckets, "create", url, f"--project={env.project}", f"--location={env.region}"]
        todo = [
            [*create, "--uniform-bucket-level-access", "--public-access-prevention"],
            [*update, "--versioning"],
        ]
    else:
        todo = [
            [*update, flag]
            for flag, ok in [
                ("--versioning", info.get("versioning_enabled")),
                ("--uniform-bucket-level-access", info.get("uniform_bucket_level_access")),
                ("--public-access-prevention", info.get("public_access_prevention") == "enforced"),
            ]
            if not ok
        ]
    return _apply(todo, dry_run, run)


# --- WIF e account di Terraform (#7) ---

POOLS = ["gcloud", "iam", "workload-identity-pools"]
SERVICE_ACCOUNTS = ["gcloud", "iam", "service-accounts"]


def ensure_pool_and_provider(env: Env, dry_run: bool, run: Runner) -> list[str]:
    """Il provider ammette solo questo repository; i ref si limitano account per account."""
    loc = ["--location=global", f"--project={env.project}"]
    todo: list[list[str]] = []
    if _read(run, [*POOLS, "describe", env.pool, *loc], env.pool) is None:
        todo.append([*POOLS, "create", env.pool, *loc, "--display-name=GitHub Actions Pool"])

    condition = f"assertion.repository=='{env.repo}'"
    oidc = [
        f"--attribute-mapping={','.join(f'{k}={v}' for k, v in MAPPING.items())}",
        f"--attribute-condition={condition}",
    ]
    provider = [*POOLS, "providers"]
    args = [env.provider, f"--workload-identity-pool={env.pool}", *loc]
    info = _read(run, [*provider, "describe", *args], env.provider)
    if info is None:
        todo.append([*provider, "create-oidc", *args, f"--issuer-uri={ISSUER}", *oidc])
    elif info.get("attributeCondition") != condition or info.get("attributeMapping") != MAPPING:
        todo.append([*provider, "update-oidc", *args, *oidc])
    return _apply(todo, dry_run, run)


def ensure_terraform_account(
    env: Env, account: Account, wif_member: str, dry_run: bool, run: Runner
) -> list[str]:
    """Account con i ruoli sul progetto e sul bucket dello stato, usabile solo da `wif_member`."""
    email, project = env.email(account.account_id), f"--project={env.project}"
    member = f"serviceAccount:{email}"
    changes: list[str] = []
    exists = _read(run, [*SERVICE_ACCOUNTS, "describe", email, project], email) is not None
    if not exists:
        create = [*SERVICE_ACCOUNTS, "create", account.account_id, project]
        name = f"--display-name=Terraform ({account.account_id})"
        changes += _apply([[*create, name]], dry_run, run)

    projects, buckets = ["gcloud", "projects"], ["gcloud", "storage", "buckets"]
    todo = _grant(
        run, projects, [env.project], member, account.roles, "--condition=None", "--quiet"
    )
    todo += _grant(run, buckets, [f"gs://{env.bucket}"], member, [account.bucket_role])
    wif_role = ["roles/iam.workloadIdentityUser"]
    if exists:
        todo += _grant(run, SERVICE_ACCOUNTS, [email, project], wif_member, wif_role)
    else:  # appena creato (o da creare in dry-run): non ha ancora una policy da leggere
        add = [*SERVICE_ACCOUNTS, "add-iam-policy-binding", email, project]
        todo.append([*add, f"--member={wif_member}", f"--role={wif_role[0]}"])
    return changes + _apply(todo, dry_run, run)


def ensure_wif(env: Env, dry_run: bool, run: Runner = _gcloud) -> list[str]:
    """Pool e provider WIF, poi gli account terraform-plan e terraform-apply."""
    changes = ensure_pool_and_provider(env, dry_run, run)
    number = run(["gcloud", "projects", "describe", env.project, "--format=value(projectNumber)"])
    if number.returncode != 0:
        raise RuntimeError(f"progetto {env.project} non leggibile: {number.stderr.strip()}")
    pool = (
        f"principalSet://iam.googleapis.com/projects/{number.stdout.strip()}"
        f"/locations/global/workloadIdentityPools/{env.pool}"
    )
    # il piano gira da qualsiasi ref (PR), l'apply solo dal ref dell'ambiente
    changes += ensure_terraform_account(
        env, PLAN, f"{pool}/attribute.repository/{env.repo}", dry_run, run
    )
    changes += ensure_terraform_account(
        env, APPLY, f"{pool}/attribute.ref/{env.apply_ref}", dry_run, run
    )
    return changes


def _report(what: str, changes: list[str]) -> None:
    print(f"{what}: " + ("Nessuna modifica" if not changes else f"{len(changes)} modifiche"))


def main() -> None:
    p = argparse.ArgumentParser(description="Bootstrap di un ambiente GCP (ADR 0002)")
    p.add_argument("--config", type=Path, default=Path("tools/bootstrap/config.example.toml"))
    p.add_argument("--dry-run", action="store_true", help="mostra i comandi senza eseguirli")
    p.add_argument("--step", choices=["all", "apis", "state", "wif"], default="all")
    a = p.parse_args()
    cfg = tomllib.loads(a.config.read_text(encoding="utf-8"))["project"]
    env = Env(
        project=cfg["gcp_project_id"],
        region=cfg["gcp_region"],
        repo=cfg["github_repo"],
        apply_ref=cfg.get("apply_ref", "refs/heads/main"),
    )
    print(f"[{'DRY-RUN' if a.dry_run else 'RUN'}] {cfg['name']} | {env.project} ({env.region})")

    if a.step in ("all", "apis"):
        _report("API di base", ensure_base_apis(env, a.dry_run))
    if a.step in ("all", "state"):
        _report(f"Bucket dello stato gs://{env.bucket}", ensure_state_bucket(env, a.dry_run))
    if a.step in ("all", "wif"):
        _report("WIF e account di Terraform", ensure_wif(env, a.dry_run))
        print("Account per la pipeline (#21):")
        for account in (PLAN, APPLY):
            print(f"  {env.email(account.account_id)}")


if __name__ == "__main__":
    main()
