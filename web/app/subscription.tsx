import { useEffect, useState } from "react";
import { CalendarDays, Printer, UsersRound } from "lucide-react";
import { api, money, Company } from "./api";

type Summary = {
  status: string;
  plan: string;
  price: number;
  cadence: "monthly" | "annual";
  paid_until: string;
  grace_days: number;
  resources: number;
  max_resources: number;
  balance: { due: number; next_amount: number; partial: number };
  payments: {
    id: number;
    amount: number;
    paid_on: string | null;
    created_at: string;
    reversed: boolean;
    corrects: number | null;
  }[];
};
export const statuses: Record<string, string> = {
  TRIAL: "En prueba",
  ACTIVE: "Activa",
  PAST_DUE: "En gracia",
  SUSPENDED: "Suspendida",
  CANCELLED: "Cancelada",
};
const dateLabel = (day: string) =>
  new Date(day.slice(0, 10) + "T12:00:00Z").toLocaleDateString("es-CL", {
    timeZone: "UTC",
    day: "numeric",
    month: "long",
    year: "numeric",
  });

export function Subscription({ t }: { t: Company }) {
  const [report, load] = useState<Summary>();
  const [error, fail] = useState("");
  const [version, refresh] = useState(0);
  useEffect(() => {
    let active = true;
    fail("");
    api("/companies/" + t.id + "/subscription")
      .then((r) => {
        if (active) load(r);
      })
      .catch((e) => {
        if (active) fail(e.message);
      });
    return () => {
      active = false;
    };
  }, [t.id, version]);
  if (error)
    return (
      <div className="error" role="alert">
        {error}
        <button onClick={() => refresh((x) => x + 1)}>Reintentar</button>
      </div>
    );
  if (!report) return <p>Consultando tu suscripción…</p>;
  const b = report.balance;
  return (
    <div className="grid subscription">
      <div className="panel pad">
        <div className="row">
          <h2>{t.name}</h2>
          <span className={"badge " + report.status}>
            {statuses[report.status]}
          </span>
        </div>
        <p className="flex">
          <CalendarDays size={17} />
          Próximo vencimiento · {dateLabel(report.paid_until)}
        </p>
        <div className="balances">
          <div>
            Deuda vencida<strong>{money(b.due)}</strong>
          </div>
          <div>
            Abono vigente<strong>{money(b.partial)}</strong>
          </div>
          <div>
            Saldo del período<strong>{money(b.next_amount)}</strong>
          </div>
        </div>
        {report.status === "SUSPENDED" && (
          <p className="error">
            Las nuevas reservas están suspendidas. Puedes consultar y cancelar
            las citas existentes.
          </p>
        )}
        <div className="row">
          <h2>Últimas transferencias</h2>
          <button className="outline" onClick={() => window.print()}>
            <Printer size={16} />
            Imprimir
          </button>
        </div>
        <p>Hasta 24 movimientos de la suscripción, en pesos chilenos.</p>
        {!report.payments.length ? (
          <p>No hay transferencias registradas.</p>
        ) : (
          report.payments.map((p) => (
            <article key={p.id} className="row">
              <div>
                <strong>{dateLabel(p.paid_on || p.created_at)}</strong>
                <small>
                  Registro #{p.id}
                  {p.corrects ? " · Corrige #" + p.corrects : ""}
                </small>
              </div>
              <div>
                <b>{money(p.amount)}</b>
                <small>{p.reversed ? "Anulada" : "Aplicada"}</small>
              </div>
            </article>
          ))
        )}
        <p className="hint">
          Resumen interno de la suscripción. Sin validez fiscal.
        </p>
      </div>
      <div className="panel">
        <div className="ticket">
          <h2>Plan {report.plan}</h2>
          <div className="flex">
            {money(report.price)}{" "}
            {report.cadence === "annual" ? "al año" : "al mes"}
          </div>
        </div>
        <div className="summary">
          <div className="detail">
            <UsersRound />
            <div>
              Profesionales
              <strong>
                {report.resources} de {report.max_resources} en uso
              </strong>
            </div>
          </div>
          <p>Período de gracia de {report.grace_days} días.</p>
          <p>
            Los pagos se registran tras verificar la transferencia. Cada abono
            se aplica al período más antiguo.
          </p>
          <p>
            Si hay una diferencia, indica a soporte el número de registro y la
            fecha del movimiento.
          </p>
          <button className="outline" onClick={() => refresh((x) => x + 1)}>
            Actualizar saldo
          </button>
        </div>
      </div>
    </div>
  );
}
