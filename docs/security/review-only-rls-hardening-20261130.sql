-- REVIEW ONLY: verify server writer credentials and staging regression before deployment.
BEGIN;
DROP POLICY IF EXISTS atlas_hourly_signal_snapshots_insert ON public.atlas_hourly_signal_snapshots;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, TRIGGER, REFERENCES ON public.atlas_hourly_signal_snapshots FROM anon, authenticated, PUBLIC;
DROP POLICY IF EXISTS atlas_lifecycle_insert ON public.atlas_signal_lifecycle;
DROP POLICY IF EXISTS atlas_lifecycle_update ON public.atlas_signal_lifecycle;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, TRIGGER, REFERENCES ON public.atlas_signal_lifecycle FROM anon, authenticated, PUBLIC;
DROP POLICY IF EXISTS atlas_lifecycle_events_insert ON public.atlas_signal_lifecycle_events;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, TRIGGER, REFERENCES ON public.atlas_signal_lifecycle_events FROM anon, authenticated, PUBLIC;
DROP POLICY IF EXISTS atlas_signal_notification_state_insert ON public.atlas_signal_notification_state;
DROP POLICY IF EXISTS atlas_signal_notification_state_update ON public.atlas_signal_notification_state;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, TRIGGER, REFERENCES ON public.atlas_signal_notification_state FROM anon, authenticated, PUBLIC;
DO $$
DECLARE t text; r text; p text;
BEGIN
 FOREACH t IN ARRAY ARRAY['public.atlas_hourly_signal_snapshots','public.atlas_signal_lifecycle','public.atlas_signal_lifecycle_events','public.atlas_signal_notification_state'] LOOP
 FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
 FOREACH p IN ARRAY ARRAY['INSERT','UPDATE','DELETE','TRUNCATE','TRIGGER','REFERENCES'] LOOP
 IF has_table_privilege(r,t,p) THEN RAISE EXCEPTION 'Unexpected privilege: % % %',r,t,p; END IF;
 END LOOP;
 IF NOT has_table_privilege(r,t,'SELECT') THEN RAISE EXCEPTION 'Read access lost: % %',r,t; END IF;
 END LOOP;
 IF NOT has_table_privilege('service_role',t,'INSERT') THEN RAISE EXCEPTION 'Server insert missing: %',t; END IF;
 END LOOP;
END $$;
COMMIT;
