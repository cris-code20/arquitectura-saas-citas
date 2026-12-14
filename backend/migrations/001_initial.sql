CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE TABLE plans (
 id serial PRIMARY KEY, name text UNIQUE NOT NULL, monthly integer NOT NULL CHECK(monthly>=0),
 annual integer NOT NULL CHECK(annual>=0), currency char(3) NOT NULL, max_resources integer NOT NULL CHECK(max_resources>0)
);
CREATE TABLE tenants (
 id serial PRIMARY KEY, name text NOT NULL, zone text NOT NULL, published boolean NOT NULL DEFAULT true,
 hold_minutes integer NOT NULL DEFAULT 15 CHECK(hold_minutes BETWEEN 1 AND 1440),
 grace_days int NOT NULL DEFAULT 5, plan_id int NOT NULL REFERENCES plans,
 cadence text NOT NULL DEFAULT 'monthly' CHECK(cadence IN ('monthly','annual')),
 status text NOT NULL DEFAULT 'TRIAL' CHECK(status IN ('TRIAL','ACTIVE','PAST_DUE','SUSPENDED','CANCELLED')),
 paid_until date NOT NULL, anchor_day int NOT NULL CHECK(anchor_day BETWEEN 1 AND 31)
);
CREATE TABLE members (
 tenant_id int REFERENCES tenants, subject text NOT NULL, active boolean NOT NULL DEFAULT true,
 PRIMARY KEY(tenant_id,subject)
);
CREATE TABLE services (
 tenant_id int REFERENCES tenants, id serial, name text NOT NULL, price int NOT NULL CHECK(price>=0),
 duration int NOT NULL CHECK(duration BETWEEN 5 AND 720), prep int NOT NULL DEFAULT 0, rest int NOT NULL DEFAULT 0,
 published boolean NOT NULL DEFAULT true, PRIMARY KEY(tenant_id,id)
);
CREATE TABLE resources (
 tenant_id int REFERENCES tenants, id serial, name text NOT NULL, published boolean NOT NULL DEFAULT true,
 days int[] NOT NULL, opens time NOT NULL, closes time NOT NULL CHECK(closes>opens), PRIMARY KEY(tenant_id,id)
);
CREATE TABLE closures (
 tenant_id int, resource_id int, day date, PRIMARY KEY(tenant_id,resource_id,day),
 FOREIGN KEY(tenant_id,resource_id) REFERENCES resources
);
CREATE TABLE appointments (
 tenant_id int, id serial, customer text NOT NULL, client_name text NOT NULL,
 resource_id int NOT NULL, service_id int NOT NULL, start_at timestamptz NOT NULL, end_at timestamptz NOT NULL,
 occupied tstzrange NOT NULL, hold_expires_at timestamptz NOT NULL, version int NOT NULL DEFAULT 1,
 status text NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','CONFIRMED','COMPLETED','NO_SHOW','CANCELLED','REJECTED','EXPIRED')),
 PRIMARY KEY(tenant_id,id), FOREIGN KEY(tenant_id,resource_id) REFERENCES resources,
 FOREIGN KEY(tenant_id,service_id) REFERENCES services,
 EXCLUDE USING gist(tenant_id WITH =,resource_id WITH =,occupied WITH &&) WHERE(status IN ('PENDING','CONFIRMED'))
);
CREATE INDEX holds ON appointments(tenant_id,hold_expires_at) WHERE status='PENDING';
CREATE INDEX upcoming ON appointments(tenant_id,start_at);
CREATE TABLE requests (
 tenant_id int REFERENCES tenants, subject text, operation text, key text, digest text NOT NULL, result jsonb,
 PRIMARY KEY(tenant_id,subject,operation,key)
);
CREATE TABLE contacts (
 tenant_id int REFERENCES tenants, subject text, email text, phone text, push text, PRIMARY KEY(tenant_id,subject)
);
CREATE TABLE outbox (
 tenant_id int, id uuid DEFAULT gen_random_uuid(), appointment_id int NOT NULL, version int NOT NULL,
 kind text NOT NULL, available_at timestamptz NOT NULL DEFAULT now(), published_at timestamptz,
 PRIMARY KEY(tenant_id,id), UNIQUE(tenant_id,appointment_id,version,kind),
 FOREIGN KEY(tenant_id,appointment_id) REFERENCES appointments
);
CREATE INDEX pending_events ON outbox(available_at) WHERE published_at IS NULL;
CREATE TABLE deliveries (
 tenant_id int, event_id uuid, channel text, outcome text NOT NULL, provider_id text,
 attempts int DEFAULT 1, updated_at timestamptz DEFAULT now(), PRIMARY KEY(tenant_id,event_id,channel),
 FOREIGN KEY(tenant_id,event_id) REFERENCES outbox
);
CREATE TABLE payments (
 tenant_id int REFERENCES tenants, id serial, reference text NOT NULL, amount bigint NOT NULL CHECK(amount>0),
 currency char(3) NOT NULL, created_at timestamptz DEFAULT now(), PRIMARY KEY(tenant_id,id), UNIQUE(tenant_id,reference)
);
CREATE TABLE periods (
 tenant_id int, starts date, ends date NOT NULL, charge integer NOT NULL, payment_id int NOT NULL, plan_id int REFERENCES plans,
 PRIMARY KEY(tenant_id,starts), FOREIGN KEY(tenant_id,payment_id) REFERENCES payments
);
CREATE TABLE audit (
 tenant_id int REFERENCES tenants, id bigserial, actor text NOT NULL, action text NOT NULL, detail jsonb NOT NULL,
 created_at timestamptz DEFAULT now(), PRIMARY KEY(tenant_id,id)
);
DO $$
DECLARE tab text;
BEGIN
 FOREACH tab IN ARRAY ARRAY['members','services','resources','closures','appointments','requests','contacts','outbox','deliveries','payments','periods','audit'] LOOP
   EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',tab);
   EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',tab);
   EXECUTE format('CREATE POLICY tenant_scope ON %I USING (tenant_id = nullif(current_setting(''app.tenant_id'', true),'''')::int) WITH CHECK (tenant_id = nullif(current_setting(''app.tenant_id'',true),'''')::int)',tab);
 END LOOP;
END $$;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO turno_runtime;
REVOKE UPDATE ON audit,payments,periods FROM turno_runtime;
REVOKE ALL ON schema_migrations FROM turno_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO turno_runtime;
INSERT INTO plans(name,monthly,annual,currency,max_resources) VALUES ('Esencial',14990,149900,'CLP',3),('Equipo',29990,299900,'CLP',12);
