import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
PAGES = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", *sorted((ROOT / "docs").rglob("*.md"))]


def anchors(page: Path) -> set[str]:
    """Le ancore che GitHub ricava dai titoli."""
    titles = re.findall(r"^#+ (.+)$", page.read_text(), flags=re.M)
    return {re.sub(r"[^\w\- ]", "", t.lower()).replace(" ", "-") for t in titles}


def test_links_between_pages_exist():
    broken = []
    for page in PAGES:
        for link in re.findall(r"\]\(([^)\s]+)\)", page.read_text()):
            if link.startswith("http"):
                continue
            path, _, anchor = link.partition("#")
            target = (page.parent / path).resolve() if path else page
            if not target.exists() or (anchor and anchor not in anchors(target)):
                broken.append(f"{page.relative_to(ROOT)} -> {link}")
    assert broken == []


def test_every_alert_links_to_a_runbook_section():
    terraform = "".join(
        (ROOT / "infra/terraform" / f).read_text() for f in ("monitoring.tf", "monitoraggio.tf")
    )
    links = set(re.findall(r"\$\{var\.runbook_url\}#([\w\-]+)", terraform))
    assert len(links) == 8
    assert links <= anchors(ROOT / "docs/runbook.md")
