ALTER TABLE members ADD COLUMN role text NOT NULL DEFAULT 'OWNER' CHECK(role IN ('OWNER','SCHEDULER'));
ALTER TABLE services ADD COLUMN revision int NOT NULL DEFAULT 1;
ALTER TABLE resources ADD COLUMN revision int NOT NULL DEFAULT 1;
ALTER TABLE contacts ADD COLUMN verified boolean NOT NULL DEFAULT false;
ALTER TABLE contacts ADD COLUMN push_enabled boolean NOT NULL DEFAULT false;
ALTER TABLE payments ADD COLUMN bank text, ADD COLUMN paid_on date, ADD COLUMN actor text,
 ADD COLUMN previous_until date, ADD COLUMN previous_status text, ADD COLUMN operation text;
CREATE UNIQUE INDEX transfer_identity ON payments(operation) WHERE operation IS NOT NULL;
CREATE TABLE reversals(
 tenant_id int NOT NULL, payment_id int NOT NULL, actor text NOT NULL, reason text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(tenant_id,payment_id),
 FOREIGN KEY(tenant_id,payment_id) REFERENCES payments
);
CREATE TABLE allocations(
 tenant_id int, payment_id int, starts date NOT NULL, ends date NOT NULL CHECK(ends>starts),
 plan_id int NOT NULL REFERENCES plans, charge bigint NOT NULL CHECK(charge>0),
 amount bigint NOT NULL CHECK(amount>0 AND amount<=charge),
 PRIMARY KEY(tenant_id,payment_id,starts), FOREIGN KEY(tenant_id,payment_id) REFERENCES payments
);
CREATE TABLE private_files(
 tenant_id int REFERENCES tenants, id uuid DEFAULT gen_random_uuid(), kind text NOT NULL,
 owner_subject text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(tenant_id,id)
);
CREATE TABLE delivery_reviews(
 tenant_id int, event_id uuid, channel text, actor text NOT NULL, decision text NOT NULL,
 created_at timestamptz DEFAULT now(), PRIMARY KEY(tenant_id,event_id,channel),
 FOREIGN KEY(tenant_id,event_id,channel) REFERENCES deliveries
);
CREATE TABLE plan_history (
 id bigserial PRIMARY KEY, actor text NOT NULL, plan_id int REFERENCES plans,
 created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE appointments ADD COLUMN service_name text, ADD COLUMN quoted_price int;
DO $$
DECLARE company int;
BEGIN
 FOR company IN SELECT id FROM tenants LOOP
   PERFORM set_config('app.tenant_id',company::text,true);
   INSERT INTO allocations SELECT tenant_id,payment_id,starts,ends,plan_id,charge,charge FROM periods WHERE tenant_id=company;
   UPDATE appointments a SET service_name=s.name,quoted_price=s.price FROM services s
    WHERE a.tenant_id=company AND s.tenant_id=a.tenant_id AND s.id=a.service_id;
 END LOOP;
END $$;
ALTER TABLE appointments ALTER COLUMN service_name SET NOT NULL, ALTER COLUMN quoted_price SET NOT NULL;
DO $$
DECLARE tab text;
BEGIN
 FOREACH tab IN ARRAY ARRAY['allocations','reversals','private_files','delivery_reviews'] LOOP
   EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',tab);
   EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',tab);
   EXECUTE format('CREATE POLICY tenant_scope ON %I USING (tenant_id = nullif(current_setting(''app.tenant_id'', true),'''')::int) WITH CHECK (tenant_id = nullif(current_setting(''app.tenant_id'',true),'''')::int)',tab);
 END LOOP;
END $$;
GRANT SELECT,INSERT ON allocations,reversals,private_files,delivery_reviews,plan_history TO turno_runtime;
GRANT USAGE ON SEQUENCE plan_history_id_seq TO turno_runtime;
GRANT DELETE ON closures TO turno_runtime;
REVOKE UPDATE ON plans FROM turno_runtime;
REVOKE INSERT ON periods FROM turno_runtime;
CREATE INDEX appointments_customer ON appointments(tenant_id,customer,start_at);
CREATE INDEX unsettled_delivery ON deliveries(tenant_id,updated_at) WHERE outcome IN ('UNKNOWN','FAILED');
CREATE INDEX allocation_start ON allocations(tenant_id,starts);
