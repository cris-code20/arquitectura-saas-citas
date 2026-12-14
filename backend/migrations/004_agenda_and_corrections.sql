-- Solo /me establece app.subject y solo dentro de su transacción de lectura.
CREATE POLICY own_memberships ON members FOR SELECT TO turno_runtime
 USING (nullif(current_setting('app.tenant_id', true),'') IS NULL
        AND subject = nullif(current_setting('app.subject',true),''));
CREATE INDEX active_memberships ON members(subject,tenant_id) WHERE active;
CREATE INDEX agenda_by_date ON appointments(tenant_id,start_at,id);
CREATE INDEX agenda_by_resource ON appointments(tenant_id,resource_id,start_at,id);
CREATE INDEX client_by_date ON appointments(tenant_id,customer,start_at,id);
ALTER TABLE payments ADD COLUMN corrects int,
 ADD CONSTRAINT corrected_payment FOREIGN KEY(tenant_id,corrects) REFERENCES payments(tenant_id,id),
 ADD CONSTRAINT one_correction UNIQUE(tenant_id,corrects),
 ADD CONSTRAINT correction_source CHECK(corrects IS NULL OR (corrects <> id AND operation IS NULL));
