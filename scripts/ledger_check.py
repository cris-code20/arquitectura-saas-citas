"""Recorrido de administración contra una base efímera separada de la demo."""

import psycopg
from local import live, root, run
from temporary_api import temporary_api

if not live(3000):
    raise RuntimeError("Inicia primero la web local en el puerto 3000")

with temporary_api(8011) as url:
    with psycopg.connect(url) as c:
        c.execute("select set_config('app.tenant_id','1',true)")
        c.execute("""insert into appointments(tenant_id,customer,client_name,resource_id,service_id,start_at,end_at,
            occupied,hold_expires_at,status,service_name,quoted_price)
            select 1,'cliente','Persona '||n,1,1,at,at+interval '45 minutes',
            tstzrange(at,at+interval '45 minutes'),at-interval '1 hour','CONFIRMED','Corte',18000
            from (select n,((now() at time zone 'America/Santiago')::date+n+time '11:00') at time zone 'America/Santiago' as at from generate_series(1,21) n) sample""")
    run(["node", "ledger.cjs"], cwd=root / "scripts")
