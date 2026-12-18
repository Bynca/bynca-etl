#!/usr/bin/env bash
# Prova gli script SQL (#101) su un Postgres locale e usa e getta, mai su Supabase:
# 1. installazione da zero: applica gli script due volte, la seconda non deve cambiare niente;
# 2. aggiornamento (con --da <ref git>): applica gli script com'erano in <ref>, poi quelli di adesso;
#    il risultato deve essere uguale all'installazione da zero.
# Ogni script gira in una transazione. Crea (e ricrea) i database prova_nuovo e prova_aggiornato.
# Uso: tools/prova_sql.sh [--da origin/main] postgresql://postgres:postgres@localhost:5432/postgres db/monitoraggio.sql ...
set -euo pipefail
export PGOPTIONS='-c client_min_messages=warning'

da=""
if [ "${1:-}" = "--da" ]; then da="$2"; shift 2; fi
url="$1"
shift
case "$url" in
  *@localhost[:/]* | *@127.0.0.1[:/]*) ;;
  *) echo "Solo su un Postgres locale di prova, non su Supabase: $url" >&2; exit 2 ;;
esac
base="${url%/*}"

sql() { psql "$1" -X -q -v ON_ERROR_STOP=1 "${@:2}"; }

# Su Supabase questi ruoli esistono già; su un Postgres vuoto li creiamo per far girare gli script.
sql "$url" -c "do \$\$ begin
  if not exists (select from pg_roles where rolname = 'anon') then create role anon nologin; end if;
  if not exists (select from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
end \$\$;"

nuovo_db() {
  sql "$url" -c "drop database if exists $1 with (force)" -c "create database $1"
  echo "$base/$1"
}

applica() {
  local db="$1"
  shift
  for f in "$@"; do sql "$db" -1 -f "$f"; done
}

# Impronta di quello che gli script creano: colonne, indici, viste, policy, permessi, ruoli.
impronta() {
  sql "$1" -At -c "select md5(string_agg(x, E'\n' order by x)) from (
    select concat_ws(' ', table_schema, table_name, column_name, data_type, is_nullable, column_default)
      from information_schema.columns where table_schema in ('monitoraggio', 'prova')
    union all select concat_ws(' ', schemaname, indexname, indexdef)
      from pg_indexes where schemaname in ('monitoraggio', 'prova')
    union all select concat_ws(' ', schemaname, viewname, definition)
      from pg_views where schemaname in ('monitoraggio', 'prova')
    union all select concat_ws(' ', schemaname, tablename, policyname, cmd, roles::text, qual, with_check)
      from pg_policies where schemaname in ('monitoraggio', 'prova')
    union all select concat_ws(' ', grantee, table_schema, table_name, privilege_type)
      from information_schema.role_table_grants where table_schema in ('monitoraggio', 'prova')
    union all select concat_ws(' ', rolname, rolcanlogin, rolconfig::text)
      from pg_roles where rolname like 'monitoraggio%'
  ) t(x);"
}

# Si parte puliti: i ruoli valgono per tutto il server, e gli script vecchi li creano senza "if not exists".
sql "$url" -c "drop database if exists prova_nuovo with (force)" -c "drop database if exists prova_aggiornato with (force)"
sql "$url" -c "do \$\$ declare r text; begin
  for r in select rolname from pg_roles where rolname like 'monitoraggio%' loop execute format('drop role %I', r); end loop;
end \$\$;"

if [ -n "$da" ]; then
  aggiornato=$(nuovo_db prova_aggiornato)
  vecchi=$(mktemp -d)
  for f in "$@"; do
    # uno script che in <ref> non c'era (o che sta fuori dal repo) si applica com'è adesso
    if git show "$da:$f" > "$vecchi/$(basename "$f")" 2>/dev/null; then
      applica "$aggiornato" "$vecchi/$(basename "$f")"
    else
      applica "$aggiornato" "$f"
    fi
  done
  applica "$aggiornato" "$@"
  dopo_aggiornamento=$(impronta "$aggiornato")
fi

nuovo=$(nuovo_db prova_nuovo)
applica "$nuovo" "$@"
attesa=$(impronta "$nuovo")
applica "$nuovo" "$@"
if [ "$(impronta "$nuovo")" != "$attesa" ]; then
  echo "La seconda esecuzione ha cambiato lo schema: gli script non sono idempotenti" >&2
  exit 1
fi
echo "Da zero e rieseguiti: uguali ($attesa)"

if [ -n "$da" ]; then
  if [ "$dopo_aggiornamento" != "$attesa" ]; then
    echo "Aggiornare da $da non dà lo stesso schema di un'installazione da zero" >&2
    exit 1
  fi
  echo "Aggiornati da $da: uguali a un'installazione da zero"
fi
