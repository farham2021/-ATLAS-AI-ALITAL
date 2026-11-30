-- Run in an isolated migrated Postgres database; rolls back its test observations.
begin;
do $test$
declare
  sample jsonb := jsonb_build_object('model_version','liquidity-quant-v1','venue','BINANCE_USDM',
    'symbol','DBTESTUSDT','timeframe','1h','candle_close',now()-interval '1 minute','status','unavailable',
    'direction',null,'quant_score',null,'alert',false,'details','{}'::jsonb);
  dest text := repeat('a',64);
  token uuid := gen_random_uuid();
  again uuid := gen_random_uuid();
begin
  assert public.atlas_save_liquidity(jsonb_build_array(sample))=1;
  assert public.atlas_save_liquidity(jsonb_build_array(sample))=0;
  sample:=sample || '{"status":"early_warning","direction":"SHORT","quant_score":26,"alert":true}'::jsonb;
  assert public.atlas_save_liquidity(jsonb_build_array(sample))=1;
  assert public.atlas_save_liquidity(jsonb_build_array(sample))=0;
  assert (select count(*)=1 from public.atlas_liquidity_latest('1h') where symbol='DBTESTUSDT');
  assert (select count(*)=1 from public.atlas_claim_liquidity(dest,token,1));
  assert (select count(*)=0 from public.atlas_claim_liquidity(dest,again,1));
  update public.atlas_liquidity_deliveries set state='retry',retry_at=now()-interval '1 second' where claim_token=token;
  assert (select count(*)=1 from public.atlas_claim_liquidity(dest,again,1));
  update public.atlas_liquidity_deliveries set state='sent',message_id=123 where claim_token=again;
  assert (select count(*)=0 from public.atlas_claim_liquidity(dest,token,1));
  assert not has_function_privilege('anon','public.atlas_save_liquidity(jsonb)','execute');
  assert not has_table_privilege('authenticated','public.atlas_liquidity_deliveries','select');
  assert has_function_privilege('anon','public.atlas_liquidity_latest(text)','execute');
end
$test$;
rollback;
