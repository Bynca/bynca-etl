-- Schema "etl": la zona di arrivo dell'ETL nel Supabase (ADR 0005 punto 5, #69).
-- Laboratorio: va nel progetto Supabase di prova, a mano nell'SQL Editor. La tabella di destinazione
-- (prova.societa_oggi) fa le veci di una tabella della webapp.
-- Per buttare tutto: drop schema etl cascade; drop table prova.societa_oggi; drop role etl_scrittore;

create schema etl;

-- Lotti già applicati: un lotto che arriva due volte si scarta.
create table etl.lotto (
  lotto_id     text primary key,
  flusso       text not null,
  classe       text not null,
  record       int not null,
  applicati    int not null,
  applicato_il timestamptz not null default now()
);
alter table etl.lotto enable row level security;

-- Destinazione di prova, come sarà una tabella dell'app: valore di oggi, impronta e provenienza.
create table prova.societa_oggi (
  ticker            text primary key,
  capitale          numeric(14, 2),
  impronta          text not null,
  osservato_il      timestamptz not null,
  non_piu_visto_dal timestamptz,
  corretto_a_mano   boolean not null default false, -- lo segna l'app quando una persona corregge
  lotto_id          text not null
);
alter table prova.societa_oggi enable row level security;

-- Applica un lotto con le regole 1–4 dell'ADR 0005, in una transazione.
-- Lotto: {"lotto_id", "flusso", "classe", "osservato_il",
--         "records": [{"chiave", "impronta", "stato": "trovato"|"cercato_non_trovato", "valori": {...}}]}
create function etl.applica_lotto(lotto jsonb) returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  r jsonb;
  quando timestamptz := (lotto ->> 'osservato_il')::timestamptz;
  n_applicati int := 0;
  n int;
begin
  if lotto ->> 'classe' <> 'societa' then
    raise exception 'classe non gestita: %', lotto ->> 'classe';
  end if;

  insert into etl.lotto (lotto_id, flusso, classe, record, applicati)
  values (lotto ->> 'lotto_id', lotto ->> 'flusso', lotto ->> 'classe',
          jsonb_array_length(lotto -> 'records'), 0)
  on conflict (lotto_id) do nothing;
  if not found then
    return jsonb_build_object('lotto_id', lotto ->> 'lotto_id', 'esito', 'già applicato', 'applicati', 0);
  end if;

  for r in select * from jsonb_array_elements(lotto -> 'records') loop
    if r ->> 'stato' = 'cercato_non_trovato' then
      -- Regola 3: assenza non è cancellazione.
      update prova.societa_oggi s
         set non_piu_visto_dal = coalesce(s.non_piu_visto_dal, quando)
       where s.ticker = r ->> 'chiave' and s.osservato_il <= quando;
    else
      insert into prova.societa_oggi as s (ticker, capitale, impronta, osservato_il, lotto_id)
      values (r ->> 'chiave', (r -> 'valori' ->> 'capitale')::numeric, r ->> 'impronta', quando,
              lotto ->> 'lotto_id')
      on conflict (ticker) do update
         set capitale = excluded.capitale, impronta = excluded.impronta,
             osservato_il = excluded.osservato_il, non_piu_visto_dal = null,
             lotto_id = excluded.lotto_id
       where s.impronta is distinct from excluded.impronta    -- regola 1
         and excluded.osservato_il >= s.osservato_il           -- regola 2: monotonia
         and not s.corretto_a_mano;                            -- regola 4: vince la persona
      -- shortcut: con corretto_a_mano la differenza non si segnala ancora al Master, si farà con l'app.
    end if;
    get diagnostics n = row_count;
    n_applicati := n_applicati + n;
  end loop;

  update etl.lotto l set applicati = n_applicati where l.lotto_id = lotto ->> 'lotto_id';
  return jsonb_build_object('lotto_id', lotto ->> 'lotto_id', 'esito', 'applicato', 'applicati', n_applicati);
end;
$$;

-- Ruolo dell'ETL: può solo eseguire la funzione, nessun accesso alle tabelle.
-- La password si imposta a parte, mai in questo file: alter role etl_scrittore with password '...';
create role etl_scrittore with login;
revoke execute on function etl.applica_lotto(jsonb) from public;
grant usage on schema etl to etl_scrittore;
grant execute on function etl.applica_lotto(jsonb) to etl_scrittore;
