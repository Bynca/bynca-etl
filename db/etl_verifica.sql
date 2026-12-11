-- Verifica delle regole di etl.applica_lotto (db/etl.sql). Non lascia tracce: tutto si annulla alla fine.
-- Se una regola non vale, si ferma con un errore che dice quale.

begin;

do $$
declare
  esito jsonb;
  s prova.societa_oggi;
begin
  -- Primo arrivo.
  esito := etl.applica_lotto('{"lotto_id":"v-1","flusso":"giornaliero","classe":"societa","osservato_il":"2026-12-10T06:00:00Z",
    "records":[{"chiave":"VERIFICA","impronta":"a","stato":"trovato","valori":{"capitale":100}}]}');
  assert esito ->> 'applicati' = '1', 'primo arrivo: ' || esito;

  -- Lo stesso lotto due volte: scartato.
  esito := etl.applica_lotto('{"lotto_id":"v-1","flusso":"giornaliero","classe":"societa","osservato_il":"2026-12-10T06:00:00Z",
    "records":[{"chiave":"VERIFICA","impronta":"a","stato":"trovato","valori":{"capitale":100}}]}');
  assert esito ->> 'esito' = 'già applicato', 'lotto doppio: ' || esito;

  -- Regola 1: stessa impronta, nessuna scrittura.
  esito := etl.applica_lotto('{"lotto_id":"v-2","flusso":"giornaliero","classe":"societa","osservato_il":"2026-12-11T06:00:00Z",
    "records":[{"chiave":"VERIFICA","impronta":"a","stato":"trovato","valori":{"capitale":100}}]}');
  assert esito ->> 'applicati' = '0', 'regola 1: ' || esito;

  -- Regola 2: un'osservazione più vecchia non copre una più nuova.
  esito := etl.applica_lotto('{"lotto_id":"v-3","flusso":"giornaliero","classe":"societa","osservato_il":"2026-12-09T06:00:00Z",
    "records":[{"chiave":"VERIFICA","impronta":"vecchia","stato":"trovato","valori":{"capitale":50}}]}');
  assert esito ->> 'applicati' = '0', 'regola 2: ' || esito;

  -- Regola 3: assente dalla fonte, il dato resta e si segna "non più visto dal".
  esito := etl.applica_lotto('{"lotto_id":"v-4","flusso":"giornaliero","classe":"societa","osservato_il":"2026-12-12T06:00:00Z",
    "records":[{"chiave":"VERIFICA","impronta":"","stato":"cercato_non_trovato"}]}');
  select * into s from prova.societa_oggi where ticker = 'VERIFICA';
  assert s.capitale = 100 and s.non_piu_visto_dal is not null, 'regola 3';

  -- Un valore nuovo e più recente sostituisce, e il dato torna "visto".
  esito := etl.applica_lotto('{"lotto_id":"v-5","flusso":"giornaliero","classe":"societa","osservato_il":"2026-12-13T06:00:00Z",
    "records":[{"chiave":"VERIFICA","impronta":"b","stato":"trovato","valori":{"capitale":200}}]}');
  select * into s from prova.societa_oggi where ticker = 'VERIFICA';
  assert s.capitale = 200 and s.non_piu_visto_dal is null, 'aggiornamento';

  -- Regola 4: un campo corretto a mano non si sovrascrive.
  update prova.societa_oggi set corretto_a_mano = true, capitale = 250 where ticker = 'VERIFICA';
  esito := etl.applica_lotto('{"lotto_id":"v-6","flusso":"giornaliero","classe":"societa","osservato_il":"2026-12-14T06:00:00Z",
    "records":[{"chiave":"VERIFICA","impronta":"c","stato":"trovato","valori":{"capitale":300}}]}');
  select * into s from prova.societa_oggi where ticker = 'VERIFICA';
  assert s.capitale = 250, 'regola 4';

  -- Il ruolo dell'ETL esegue la funzione e non tocca le tabelle.
  assert has_function_privilege('etl_scrittore', 'etl.applica_lotto(jsonb)', 'execute'), 'ruolo: execute';
  assert not has_table_privilege('etl_scrittore', 'prova.societa_oggi', 'select,insert,update,delete'), 'ruolo: tabella app';
  assert not has_table_privilege('etl_scrittore', 'etl.lotto', 'select,insert,update,delete'), 'ruolo: etl.lotto';

  raise notice 'Verifica riuscita: tutte le regole valgono.';
end $$;

rollback;
