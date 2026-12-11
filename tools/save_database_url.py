"""Salva l'indirizzo del database in Secret Manager (#53). Solo macOS.

L'indirizzo è quello copiato da Supabase (Connect, Session pooler), senza password: la chiede con
una finestra, così non passa dal terminale né dalla cronologia.

Uso: uv run python tools/save_database_url.py '<indirizzo>'
"""

import re
import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.parse import quote


def ask(text: str, hidden: bool = False) -> str:
    script = f'text returned of (display dialog "{text}" default answer ""'
    script += " with hidden answer)" if hidden else ")"
    done = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if done.returncode != 0 or not done.stdout.strip():
        sys.exit("Annullato: non ho salvato niente.")
    return done.stdout.strip()


def build_url(template: str, password: str) -> str:
    """Sostituisce la password nell'indirizzo copiato da Supabase (Connect, Session pooler)."""
    match = re.fullmatch(r"(postgres(?:ql)?://[^:/@]+):.*@([^@/]+:5432/\w+)(?:\?.*)?", template)
    if not match or "pooler" not in template:
        raise ValueError("non è l'indirizzo del Session pooler (porta 5432)")
    return f"{match[1]}:{quote(password, safe='')}@{match[2]}"


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    config = tomllib.loads(Path("tools/bootstrap/config.example.toml").read_text())
    try:
        url = build_url(
            sys.argv[1],
            ask("Password del database", hidden=True),
        )
    except ValueError as exc:
        sys.exit(f"Indirizzo non valido: {exc}. Non ho salvato niente.")
    cmd = ["gcloud", "secrets", "versions", "add", "database-url", "--data-file=-"]
    project = config["project"]["gcp_project_id"]
    done = subprocess.run([*cmd, f"--project={project}"], input=url, text=True)
    sys.exit(done.returncode)


if __name__ == "__main__":
    main()
