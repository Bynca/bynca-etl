# Contribuire

[← README](README.md)

1. **Parti da una issue.** Le issue sono il contesto persistente del lavoro e usano il template `.github/ISSUE_TEMPLATE/factory.yml`: tipo, priorità, descrizione, criteri di accettazione con la loro prova, regole di validazione, quando fermarsi, perimetro, dipendenze.
2. **Etichette:**

   | Etichetta | Significato |
   |---|---|
   | `tipo:*` | Tipo di lavoro |
   | `priorità:P0`–`P3` | P0 è la più alta |
   | `rischio:*` | Rischio della modifica |
   | `mio` | Lavoro che può fare solo una persona |
   | `attende-via` | C'è un costo: serve il via esplicito |
   | `decisione-aperta` | Decisione senza esito |

   Le issue di tipo `architettura` o `decisione` aperte bloccano lo sviluppo della loro area.
3. **Branch** da `main`: `feat/<issue>-<slug>`, `fix/…`, `docs/…`, `chore/…`.
4. **Commit** in stile [Conventional Commits](https://www.conventionalcommits.org/), con `Refs #<issue>`.
5. **Prima di ogni push:**
   ```bash
   uv run ruff check . && uv run ruff format --check . && uv run pytest -v
   ```
6. **PR** verso `main` con `Closes #<issue>`. Se cambi un flusso, aggiorna la pagina in `docs/` nella stessa PR.
7. **Changelog:** ogni PR che cambia un comportamento aggiunge una riga in [`CHANGELOG.md`](CHANGELOG.md), sezione "Non rilasciato".
8. **Mai** nel repository: `.env`, `infra/terraform/.terraform/`, `*.tfstate*`, chiavi JSON, secret, email personali.

**Harness Claude Code:** `.claude/` contiene agenti, skill e impostazioni del progetto, e `CLAUDE.md` contiene le istruzioni per l'agente. Gli MCP sono in `.mcp.json`. I componenti di terzi e le loro licenze sono elencati in [`.claude/THIRD_PARTY_NOTICES.md`](.claude/THIRD_PARTY_NOTICES.md).
