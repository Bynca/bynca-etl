# Componenti di terzi in `.claude/`

Alcuni agenti e skill dell'harness Claude Code sono copiati da repository pubblici. Restano sotto la licenza originale, il cui testo è in `THIRD_PARTY_LICENSES/`. Sono stati copiati il 2026-12-06 dal branch `main` di ciascun repository.

| Componente | Origine | Licenza |
|---|---|---|
| `agents/deployment-engineer.md`, `agents/terraform-specialist.md` | [wshobson/agents](https://github.com/wshobson/agents), `plugins/cicd-automation/agents/` | MIT |
| `agents/observability-engineer.md` | wshobson/agents, `plugins/observability-monitoring/agents/` | MIT |
| `agents/fastapi-pro.md` | wshobson/agents, `plugins/python-development/agents/` | MIT |
| `agents/security-auditor.md` | wshobson/agents, `plugins/security-scanning/agents/` | MIT |
| `skills/async-python-patterns`, `python-background-jobs`, `python-resilience`, `python-testing-patterns`, `uv-package-manager` | wshobson/agents, `plugins/python-development/skills/` | MIT |
| `skills/github-actions-templates` | wshobson/agents, `plugins/cicd-automation/skills/` | MIT |
| `skills/git-advanced-workflows` | wshobson/agents, `plugins/developer-essentials/skills/` | MIT |
| `agents/architect-reviewer.md` | [VoltAgent/awesome-claude-code-subagents](https://github.com/VoltAgent/awesome-claude-code-subagents), `categories/04-quality-security/` | MIT |
| `skills/cloud-run-basics`, `cloud-logging-query-generation`, `cloud-monitoring-alert-configuration`, `cloud-trace-querying`, `google-cicd-terraform` | [google/skills](https://github.com/google/skills), `skills/cloud/` | Apache-2.0 |
| `skills/ponytail` (versione 5.4.0, controllata il 2026-12-21: `SKILL.md` uguale alla 5.3.3 copiata il 2026-12-12) | [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail), `skills/ponytail/` | MIT |
| `skills/terraform-test` | [hashicorp/agent-skills](https://github.com/hashicorp/agent-skills), `plugins/terraform/skills/terraform-test` | MPL-2.0: il sorgente originale è disponibile al link indicato |

`skills/etl-pipeline-dev`, `skills/gcp-etl-ops` e `skills/gcp-solution-architect` sono scritte per questo progetto.
