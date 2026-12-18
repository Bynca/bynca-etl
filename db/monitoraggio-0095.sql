-- #95: origine e comando negli eventi, per il curator di bynca-controllo (ADR 0008).
-- Solo su uno schema creato prima del 18/12/2026; chi crea ora db/monitoraggio.sql li ha già.
-- A mano nell'SQL Editor del Supabase di monitoraggio, PRIMA del merge: la copia li scrive subito.
alter table monitoraggio.eventi add column if not exists origine text;
alter table monitoraggio.eventi add column if not exists comando text;
