ALTER TABLE contacts ADD COLUMN push_registered_at timestamptz NOT NULL DEFAULT now();
CREATE INDEX push_tickets ON deliveries(tenant_id,updated_at) WHERE outcome='TICKET';
