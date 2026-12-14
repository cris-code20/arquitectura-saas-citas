import { useState, useEffect, FormEvent } from "react";
import type { Props } from "./booking";
import { api, money, demo } from "./api";

function form(e: FormEvent<HTMLFormElement>) {
  e.preventDefault();
  return Object.fromEntries(new FormData(e.currentTarget)) as Record<
    string,
    string
  >;
}
type Messages = Pick<Props, "fail" | "success">;
type Refresh = { refresh: () => Promise<unknown> };

export function Preferences({ t, fail, success }: Props) {
  const [values, load] = useState<{
    email: string | null;
    phone: string | null;
  }>();
  useEffect(() => {
    api("/companies/" + t.id + "/preferences")
      .then(load)
      .catch((e) => fail(e.message));
  }, []);
  if (!values) return <p>Consultando preferencias…</p>;
  return (
    <form
      className="panel pad"
      onSubmit={async (e) => {
        const f = form(e);
        try {
          await api("/companies/" + t.id + "/preferences", {
            email: f.email || null,
            phone: f.phone || null,
          });
          success("Preferencias guardadas");
        } catch (e) {
          fail((e as Error).message);
        }
      }}
    >
      <h2>Avisos de {t.name}</h2>
      <p>
        Autoriza avisos solo en el correo o número verificados en tu cuenta.
        Deja un campo vacío para desactivar ese canal.
      </p>
      {demo && (
        <p className="notice">
          En esta demo los avisos se registran localmente. Usa datos ficticios.
        </p>
      )}
      <label>
        Correo
        <input
          defaultValue={values.email || ""}
          name="email"
          type="email"
          placeholder="nombre@ejemplo.cl"
        />
      </label>
      <label>
        WhatsApp
        <input
          defaultValue={values.phone || ""}
          name="phone"
          type="tel"
          placeholder="+56912345678"
        />
      </label>
      <button className="primary">Guardar preferencias</button>
    </form>
  );
}

export function Settings({ t, data, success, fail, refresh }: Props & Refresh) {
  const [sid, service] = useState(0),
    [rid, person] = useState(0);
  const [extra, show] = useState<{
    staff: { subject: string }[];
    closures: { resource_id: number; day: string }[];
  }>();
  const s = data.services.find((x) => x.id === sid),
    r = data.resources.find((x) => x.id === rid);
  const path = "/companies/" + t.id + "/";
  const read = () => api(path + "settings").then(show);
  useEffect(() => {
    read().catch((e) => fail(e.message));
  }, []);
  async function save(route: string, body: unknown, method = "POST") {
    try {
      await api(path + route, body, method);
      await Promise.all([refresh(), read()]);
      success("Configuración guardada");
      if (route.startsWith("services")) service(0);
      if (route.startsWith("resources")) person(0);
    } catch (e) {
      fail((e as Error).message);
    }
    window.scrollTo(0, 0);
  }
  return (
    <div className="double">
      <div>
        <form
          key={"s" + sid}
          className="panel pad"
          onSubmit={(e) =>
            save(
              s ? "services/" + sid : "services",
              { ...form(e), revision: s?.revision },
              s ? "PATCH" : "POST",
            )
          }
        >
          <h2>Servicios</h2>
          <label>
            Selecciona un servicio
            <select value={sid} onChange={(e) => service(+e.target.value)}>
              <option value={0}>Crear servicio</option>
              {data.services.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name} · {money(x.price)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Nombre del servicio
            <input name="name" required defaultValue={s?.name} />
          </label>
          <label>
            Precio en CLP
            <input
              name="price"
              type="number"
              min={0}
              required
              defaultValue={s?.price}
            />
          </label>
          <label>
            Duración en minutos
            <input
              name="duration"
              type="number"
              min={5}
              required
              defaultValue={s?.duration}
            />
          </label>
          <label>
            Preparación en minutos
            <input
              name="prep"
              type="number"
              min={0}
              defaultValue={s?.prep ?? 0}
            />
          </label>
          <label>
            Descanso en minutos
            <input
              name="rest"
              type="number"
              min={0}
              defaultValue={s?.rest ?? 0}
            />
          </label>
          <button className="primary">
            {s ? "Actualizar servicio" : "Agregar servicio"}
          </button>
        </form>
        <form
          className="panel pad"
          onSubmit={(e) => save("staff", { ...form(e), active: true })}
        >
          <h2>Acceso a la agenda</h2>
          <p>
            Estas personas pueden gestionar citas. La configuración queda
            reservada al propietario.
          </p>
          {extra?.staff.map((x) => (
            <div className="row" key={x.subject}>
              {x.subject}
              <button
                type="button"
                className="danger"
                onClick={() => save("staff", { ...x, active: false })}
              >
                Revocar
              </button>
            </div>
          ))}
          <label>
            Identificador de Cognito
            <input name="subject" required minLength={2} />
          </label>
          <button className="primary">Dar acceso</button>
        </form>
      </div>
      <div>
        <form
          key={"r" + rid}
          className="panel pad"
          onSubmit={(e) => {
            const f = form(e);
            save(
              r ? "resources/" + rid : "resources",
              {
                ...f,
                revision: r?.revision,
                days: new FormData(e.currentTarget).getAll("days"),
              },
              r ? "PATCH" : "POST",
            );
          }}
        >
          <h2>Profesionales</h2>
          <label>
            Selecciona un profesional
            <select value={rid} onChange={(e) => person(+e.target.value)}>
              <option value={0}>Crear profesional</option>
              {data.resources.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Nombre del profesional
            <input name="name" required defaultValue={r?.name} />
          </label>
          <div className="flex">
            {["Lu", "Ma", "Mi", "Ju", "Vi", "Sá", "Do"].map((day, i) => (
              <label key={day}>
                {day}
                <input
                  type="checkbox"
                  name="days"
                  value={i}
                  defaultChecked={r ? r.days.includes(i) : i < 5}
                />
              </label>
            ))}
          </div>
          <div className="double">
            <label>
              Inicio
              <input
                type="time"
                name="opens"
                defaultValue={r?.opens.slice(0, 5) || "09:00"}
                required
              />
            </label>
            <label>
              Fin
              <input
                type="time"
                name="closes"
                defaultValue={r?.closes.slice(0, 5) || "18:00"}
                required
              />
            </label>
          </div>
          <p>El nuevo horario conserva las citas existentes.</p>
          <button className="primary">
            {r ? "Actualizar profesional" : "Agregar profesional"}
          </button>
        </form>
        {data.resources.length > 0 && (
          <form
            className="panel pad"
            onSubmit={(e) => {
              const f = form(e);
              save("closures?resource_id=" + f.id + "&day=" + f.day, {});
            }}
          >
            <h2>Bloquear un día</h2>
            <select name="id" aria-label="Profesional">
              {data.resources.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
            <input
              aria-label="Día"
              name="day"
              type="date"
              min={t.today}
              required
            />
            <button className="primary">Bloquear</button>
            {extra?.closures.map((x) => (
              <div key={x.day + "-" + x.resource_id} className="row">
                <p>
                  {x.day} ·{" "}
                  {data.resources.find((y) => y.id === x.resource_id)?.name}
                </p>
                <button
                  type="button"
                  className="outline"
                  onClick={() =>
                    save(
                      "reopen?resource_id=" + x.resource_id + "&day=" + x.day,
                      {},
                    )
                  }
                >
                  Reabrir
                </button>
              </div>
            ))}
          </form>
        )}
      </div>
    </div>
  );
}

type Plan = {
  id: number;
  name: string;
  monthly: number;
  annual: number;
  max_resources: number;
};
type Customer = {
  id: number;
  name: string;
  plan_id: number;
  cadence: "monthly" | "annual";
  status: string;
  paid_until: string;
  today: string;
};

type Payment = {
  id: number;
  reference: string;
  amount: number;
  actor: string;
  reason?: string;
  reversed_by?: string;
  created_at: string;
  previous_until?: string;
  corrects?: number;
};
type Ledger = {
  payments: Payment[];
  balance: { due: number; partial: number; next_amount: number };
  periods: {
    payment_id: number;
    starts: string;
    ends: string;
    amount: number;
  }[];
};
type Review = {
  event_id: string;
  channel: string;
  outcome: string;
  updated_at: string;
};
import { statuses } from "./subscription";
function TransferPanel({
  c,
  success,
  fail,
  refresh,
}: Messages & Refresh & { c: Customer }) {
  const [report, load] = useState<Ledger>();
  const [busy, saving] = useState(false);
  const [reviews, show] = useState<Review[]>([]);
  const path = "/admin/" + c.id;
  async function read() {
    const [ledger, results] = await Promise.all([
      api(path + "/ledger"),
      api(path + "/deliveries"),
    ]);
    load(ledger);
    show(results);
  }
  useEffect(() => {
    read().catch((e) => fail(e.message));
  }, []);
  async function save(route: string, value: unknown, action: string) {
    if (busy || !confirm(action)) return;
    saving(true);
    try {
      await api(path + "/" + route, value);
      await Promise.all([read(), refresh()]);
      success("Movimiento registrado en la auditoría");
    } catch (e) {
      fail((e as Error).message);
    } finally {
      saving(false);
      window.scrollTo(0, 0);
    }
  }
  if (!report) return <p>Consultando movimientos…</p>;
  const active = report.payments.find((x) => !x.reason);
  return (
    <div className="transfer">
      <div className="double">
        <p>
          Deuda vencida<strong>{money(report.balance.due)}</strong>
        </p>
        <p>
          Para completar el período
          <strong>{money(report.balance.next_amount)}</strong>
        </p>
      </div>
      {report.balance.partial > 0 && (
        <p>Abono ya aplicado de {money(report.balance.partial)}</p>
      )}
      <form
        key={report.payments.length + "-" + active?.id}
        onSubmit={(e) => {
          const f = form(e);
          save(
            "payments",
            { ...f, amount: Number(f.amount) },
            "¿Confirmas que recibiste " +
              money(Number(f.amount)) +
              " de " +
              c.name +
              " en la operación " +
              f.reference +
              "?",
          );
        }}
      >
        <h3>Registrar transferencia recibida</h3>
        <div className="double">
          <label>
            Banco de origen
            <input required name="bank" minLength={2} maxLength={60} />
          </label>
          <label>
            N.º de operación
            <input
              required
              name="reference"
              minLength={3}
              maxLength={80}
              pattern="[a-zA-Z0-9_\-]+"
            />
          </label>
          <label>
            Fecha bancaria
            <input
              type="date"
              name="paid_on"
              required
              defaultValue={c.today}
              max={c.today}
            />
          </label>
          <label>
            Monto recibido en CLP
            <input
              type="number"
              name="amount"
              required
              min="1"
              defaultValue={report.balance.next_amount}
            />
          </label>
        </div>
        <p>
          Se aplica al período más antiguo. El excedente queda como anticipo.
        </p>
        <button disabled={busy} className="primary">
          Confirmar registro
        </button>
      </form>
      <h3>Historial de transferencias</h3>
      {!report.payments.length && <p>Aún no hay transferencias.</p>}
      {report.payments.map((p) => (
        <details key={p.id}>
          <summary>
            #{p.id} · {money(p.amount)} · {p.reference}{" "}
            {p.reason ? "· Anulada" : ""}
          </summary>
          <p>
            {p.corrects ? "Rectifica el registro #" + p.corrects + " · " : ""}{" "}
            Registrada por {p.actor || "operador anterior"} el{" "}
            {new Date(p.created_at).toLocaleString("es-CL")}
          </p>
          {report.periods
            .filter((x) => x.payment_id === p.id)
            .map((x) => (
              <p key={x.starts}>
                {x.starts} → {x.ends} · {money(x.amount)}
              </p>
            ))}
          {p.reason ? (
            <p>
              Anulada por {p.reversed_by} · {p.reason}
            </p>
          ) : (
            active?.id === p.id &&
            p.previous_until && (
              <div className="payment-actions">
                <form
                  onSubmit={(e) => {
                    const f = form(e);
                    save(
                      "payments/" + p.id + "/correct",
                      { reason: f.reason, amount: Number(f.amount) },
                      "¿Sustituir " +
                        money(p.amount) +
                        " por " +
                        money(Number(f.amount)) +
                        " en el registro #" +
                        p.id +
                        "? Se conservará el original.",
                    );
                  }}
                >
                  <h3>Rectificar monto</h3>
                  <p>
                    Usa esta opción si el depósito es correcto y el monto
                    registrado está equivocado.
                  </p>
                  <label>
                    Monto correcto en CLP
                    <input type="number" name="amount" min={1} required />
                  </label>
                  <label>
                    Motivo de rectificación
                    <input
                      name="reason"
                      minLength={8}
                      maxLength={250}
                      required
                    />
                  </label>
                  <button disabled={busy} className="outline">
                    Guardar rectificación
                  </button>
                </form>
                <form
                  onSubmit={(e) =>
                    save(
                      "payments/" + p.id + "/reverse",
                      form(e),
                      "¿Anular esta transferencia y restablecer el vencimiento anterior?",
                    )
                  }
                >
                  <label>
                    Motivo de anulación
                    <input
                      name="reason"
                      required
                      minLength={8}
                      maxLength={250}
                    />
                  </label>
                  <button disabled={busy} className="danger">
                    Anular último pago
                  </button>
                </form>
              </div>
            )
          )}
        </details>
      ))}
      {reviews.length > 0 && (
        <>
          <h3>Entregas por conciliar</h3>
          {reviews.map((r) => (
            <div key={r.event_id + r.channel}>
              <p>
                {r.channel} · {r.event_id} ·{" "}
                {new Date(r.updated_at).toLocaleString("es-CL")}
              </p>
              <div className="actions flex">
                {["SENT", "SKIPPED"].map((decision) => (
                  <button
                    key={decision}
                    disabled={busy}
                    onClick={() =>
                      save(
                        "deliveries",
                        { event_id: r.event_id, channel: r.channel, decision },
                        "¿Ya verificaste este resultado con el proveedor?",
                      )
                    }
                  >
                    {decision === "SENT" ? "Entregada" : "Descartar"}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </>
      )}
    </div>
  );
}

export function Commercial({ success, fail, refresh }: Messages & Refresh) {
  const [report, show] = useState<{ plans: Plan[]; companies: Customer[] }>();
  const [editing, edit] = useState(0),
    [plan, plans] = useState(false),
    [busy, lock] = useState(false);
  const reload = async () => {
    show(await api("/admin"));
  };
  useEffect(() => {
    reload().catch((e) => fail(e.message));
  }, []);
  async function create(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const el = e.currentTarget;
    const data = form(e);
    lock(true);
    try {
      await api(plan ? "/admin/plans" : "/admin/companies", data);
      el.reset();
      await reload();
      await refresh();
      success(plan ? "Plan creado" : "Empresa creada");
      plans(false);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
      window.scrollTo(0, 0);
    }
  }
  if (!report) return <p>Cargando…</p>;
  return (
    <div className="grid">
      <div className="panel pad">
        <h2>Suscripciones</h2>
        {!report.companies.length && (
          <p>Crea la primera empresa para gestionar su suscripción.</p>
        )}
        {report.companies.map((c) => {
          const p = report.plans.find((x) => x.id === c.plan_id)!;
          return (
            <article key={c.id}>
              <div className="row">
                <h3>{c.name}</h3>
                <span className="badge">{statuses[c.status]}</span>
              </div>
              <p>
                {p.name} · {money(p[c.cadence])}{" "}
                {c.cadence === "monthly" ? "al mes" : "al año"} · Vence el{" "}
                {c.paid_until}
              </p>
              <button
                className="outline"
                aria-expanded={editing === c.id}
                onClick={() => edit(editing === c.id ? 0 : c.id)}
              >
                {editing === c.id ? "Cerrar movimientos" : "Pagos y anticipos"}
              </button>
              {editing === c.id && (
                <TransferPanel {...{ c, success, fail }} refresh={reload} />
              )}
            </article>
          );
        })}
      </div>
      <form key={String(plan)} className="panel pad" onSubmit={create}>
        <h2>{plan ? "Nuevo plan" : "Nueva empresa"}</h2>
        <label>
          Nombre
          <input name="name" required minLength={2} />
        </label>
        {plan ? (
          <>
            <label>
              Mensualidad en CLP
              <input name="monthly" type="number" required min={1} />
            </label>
            <label>
              Anualidad en CLP
              <input name="annual" type="number" required min={1} />
            </label>
            <label>
              Máximo de profesionales
              <input
                name="max_resources"
                type="number"
                required
                min={1}
                max={1000}
              />
            </label>
            <p>
              Los precios de planes existentes se conservan para respetar las
              suscripciones anteriores.
            </p>
          </>
        ) : (
          <>
            <label>
              Identificador del administrador
              <input
                name="admin"
                placeholder="sub de Cognito"
                defaultValue={demo ? "negocio" : ""}
                required
              />
            </label>
            <label>
              Plan
              <select name="plan_id">
                {report.plans.map((p) => (
                  <option value={p.id} key={p.id}>
                    {p.name} · Hasta {p.max_resources} profesionales
                  </option>
                ))}
              </select>
            </label>
            <label>
              Frecuencia
              <select name="cadence">
                <option value="monthly">Mensual</option>
                <option value="annual">Anual</option>
              </select>
            </label>
            <label>
              Reserva provisional en minutos
              <input
                name="hold_minutes"
                type="number"
                min={1}
                max={1440}
                defaultValue={15}
              />
            </label>
            <label>
              Días de gracia
              <input
                name="grace_days"
                type="number"
                min={0}
                max={30}
                defaultValue={5}
              />
            </label>
          </>
        )}
        <button className="primary" disabled={busy}>
          {plan ? "Crear plan" : "Crear empresa"}
        </button>
        <button type="button" onClick={() => plans(!plan)}>
          {plan ? "Volver a empresas" : "Crear otro plan"}
        </button>
      </form>
    </div>
  );
}
