-- Schema "monitoraggio": la copia del monitoraggio delle run (ADR 0006, #84).
-- Va nel progetto Supabase DEDICATO al monitoraggio, non in quello della webapp: a mano nell'SQL Editor.
-- Lo scrive solo il job egm-mini-etl-monitoraggio, ogni 10 minuti; l'app legge le viste.
-- Significato dei campi: docs/monitoraggio-supabase.md.
-- Unico script dello schema: ogni modifica si fa qui, così un ambiente nuovo (PROD) nasce con un solo passo.
-- Su un ambiente già creato la PR indica gli `alter` da eseguire a mano.
-- Per buttare tutto: drop schema monitoraggio cascade; drop role monitoraggio_scrittore;

create schema monitoraggio;

-- Eventi run.* della cronistoria: solo aggiunte, uno per riga di log.
create table monitoraggio.eventi (
  insert_id  text primary key,          -- id della riga di log
  ora        timestamptz not null,
  run_key    text,
  flusso     text,
  evento     text not null,             -- run.queued, run.started, run.completed, run.failed, ...
  tentativo  int,
  durata_ms  double precision,
  error_type text,
  motivo     text,                      -- reason dell'evento, al massimo 200 caratteri
  origine    text,                      -- etl o collettore; vuoto negli eventi prima del 18/12/2026 (#95)
  comando    text,                      -- comando del collettore, o flusso dell'ETL (#95)
  copiato    timestamptz not null       -- il giro della copia che l'ha scritto
);
create index on monitoraggio.eventi (ora);
create index on monitoraggio.eventi (copiato);

-- Ultimo stato di ogni run, da Firestore runs/{run_key}.
create table monitoraggio.run (
  run_key       text primary key,
  flusso        text not null,
  slot          timestamptz,
  stato         text not null,          -- queued, running, completed, failed, skipped
  tentativi     int not null default 0,
  in_coda       timestamptz,
  iniziata      timestamptz,
  finita        timestamptz,
  durata_ms     double precision,
  ultimo_errore text                    -- al massimo 200 caratteri
);
create index on monitoraggio.run (in_coda);

-- Flussi e orari, da infra/terraform/flussi.tf. Un flusso tolto resta, con attivo = false.
create table monitoraggio.flussi (
  flusso      text primary key,
  orario      text,                     -- cron, ora italiana
  descrizione text,
  attivo      boolean not null
);

-- Euro stimati negli ultimi 30 giorni, per voce, come li vedeva la dashboard dei costi quel giorno.
create table monitoraggio.costi_giorno (
  giorno         date not null,         -- giorno italiano
  voce           text not null,
  euro_30_giorni numeric(12, 4) not null,
  primary key (giorno, voce)
);

-- Un valore per ora intera e per misura: 5xx, errori_scheduler, task_in_coda_max, durata_p95_ms.
create table monitoraggio.stabilita_ora (
  ora    timestamptz not null,          -- inizio dell'ora, UTC
  misura text not null,
  valore double precision not null,
  primary key (ora, misura)
);

-- Alert di Cloud Monitoring, aperti e chiusi.
create table monitoraggio.incidenti (
  id      text primary key,
  alert   text not null,
  gravita text,
  aperto  timestamptz,
  chiuso  timestamptz,
  stato   text not null,                -- OPEN, CLOSED
  runbook text                          -- sezione del runbook dell'alert
);

-- Dove è arrivata ogni fonte: un giro fallito lo recupera quello dopo.
create table monitoraggio.sincronizzazioni (
  fonte                text primary key, -- eventi, run, flussi, costi, stabilita, incidenti
  punto                timestamptz,      -- ultimo punto letto
  ultimo_giro_riuscito timestamptz,
  ultimo_errore        text,             -- null dopo un giro riuscito
  errore_alle          timestamptz
);

-- Viste per l'app: leggono con i permessi di chi le interroga (RLS compresa).

create view monitoraggio.aggiornamento with (security_invoker = true) as
select min(ultimo_giro_riuscito) as dati_aggiornati_alle,
       count(*) filter (where ultimo_errore is not null) as fonti_in_errore
  from monitoraggio.sincronizzazioni;

create view monitoraggio.stato_flussi with (security_invoker = true) as
select f.flusso, f.orario, f.descrizione,
       u.run_key as ultima_run, u.stato as ultimo_stato, u.in_coda as ultima_in_coda,
       (select max(r.finita) from monitoraggio.run r
         where r.flusso = f.flusso and r.stato = 'completed') as ultima_riuscita,
       (select max(r.finita) from monitoraggio.run r
         where r.flusso = f.flusso || '-load' and r.stato = 'completed') as ultimo_caricamento
  from monitoraggio.flussi f
  left join lateral (
    select r.run_key, r.stato, r.in_coda from monitoraggio.run r
     where r.flusso = f.flusso order by r.in_coda desc nulls last limit 1
  ) u on true
 where f.attivo;

create view monitoraggio.ultime_24_ore with (security_invoker = true) as
select run_key, flusso, stato, tentativi, in_coda, iniziata, finita, durata_ms, ultimo_errore
  from monitoraggio.run
 where in_coda >= now() - interval '24 hours';

-- Come la tabella "Problemi" della dashboard: anche i guasti che un ritentativo ha risolto.
create view monitoraggio.problemi with (security_invoker = true) as
select run_key, flusso, stato, tentativi, in_coda, finita, ultimo_errore,
       case when stato = 'completed' then 'risolta da sola' else 'da guardare' end as esito
  from monitoraggio.run
 where in_coda >= now() - interval '7 days'
   and (stato in ('failed', 'skipped') or tentativi > 1);

create view monitoraggio.costi_30_giorni with (security_invoker = true) as
select giorno, voce, euro_30_giorni
  from monitoraggio.costi_giorno
 where giorno = (select max(giorno) from monitoraggio.costi_giorno);

-- Permessi: nulla per anon; lettura per gli utenti autenticati dell'app; scrittura per il job.
revoke all on schema monitoraggio from public, anon;
revoke all on all tables in schema monitoraggio from public, anon;

grant usage on schema monitoraggio to authenticated;
grant select on all tables in schema monitoraggio to authenticated; -- tabelle e viste

-- La password si imposta a parte, mai in questo file: alter role monitoraggio_scrittore with password '...';
create role monitoraggio_scrittore with login;
grant usage on schema monitoraggio to monitoraggio_scrittore;
grant select, insert, update, delete
  on monitoraggio.eventi, monitoraggio.run, monitoraggio.flussi, monitoraggio.costi_giorno,
     monitoraggio.stabilita_ora, monitoraggio.incidenti, monitoraggio.sincronizzazioni
  to monitoraggio_scrittore;

do $$
declare t text;
begin
  foreach t in array array['eventi', 'run', 'flussi', 'costi_giorno', 'stabilita_ora', 'incidenti',
                           'sincronizzazioni'] loop
    execute format('alter table monitoraggio.%I enable row level security', t);
    execute format('create policy lettura on monitoraggio.%I for select to authenticated using (true)', t);
    execute format('create policy copia on monitoraggio.%I for all to monitoraggio_scrittore'
                   ' using (true) with check (true)', t);
  end loop;
end $$;
