import { useState, useEffect, useRef } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Clock3,
  ArrowRight,
  Check,
  CalendarDays,
  Scissors,
  Palette,
  Sparkles,
  Droplets,
  Sun,
  Sunrise,
  UserRound,
  Info,
  MapPin,
} from "lucide-react";
import {
  Appointment,
  Catalog,
  Company,
  api,
  money,
  plus,
  hour,
  pretty,
  fmt,
  demo,
} from "./api";
export type Props = {
  t: Company;
  data: Catalog;
  success: (m: string) => void;
  fail: (m: string) => void;
};
const art = [Scissors, Palette, Sparkles, Droplets];
const states: Record<string, string> = {
  CONFIRMED: "Confirmada",
  PENDING: "Pendiente",
  REJECTED: "Rechazada",
  CANCELLED: "Cancelada",
  EXPIRED: "Vencida",
  COMPLETED: "Completada",
  NO_SHOW: "Sin asistencia",
};
function Step({ n, title }: { n: number; title: string }) {
  return (
    <h2>
      <b className="step">{n}</b>
      {title}
    </h2>
  );
}
function Slots({
  t,
  s,
  r,
  value,
  set,
  fail,
  revision = 0,
}: {
  t: Company;
  s: number;
  r: number;
  value: string;
  set: (x: string) => void;
  fail: Props["fail"];
  revision?: number;
}) {
  const [week, shift] = useState(0),
    [day, pick] = useState(0),
    [times, load] = useState<string[]>();
  const date = plus(t.today, day);
  useEffect(() => {
    let current = true;
    load(undefined);
    api(
      "/companies/" +
        t.id +
        "/slots?resource_id=" +
        r +
        "&service_id=" +
        s +
        "&day=" +
        date,
    )
      .then((result) => {
        if (current) load(result);
      })
      .catch((e) => {
        if (current) {
          fail(e.message);
          load([]);
        }
      });
    return () => {
      current = false;
    };
  }, [s, r, date, t.id, revision]);
  function change(n: number) {
    set("");
    pick(n);
  }
  return (
    <div className="slots">
      <div className="row">
        <strong>
          {fmt(date + "T12:00:00Z", t, { month: "long", year: "numeric" })}
        </strong>
        <div className="flex">
          <button
            aria-label="Semana anterior"
            disabled={!week}
            onClick={() => {
              shift(week - 7);
              change(week - 7);
            }}
          >
            <ChevronLeft size={17} />
          </button>
          <button
            aria-label="Semana siguiente"
            disabled={week >= 119}
            onClick={() => {
              shift(week + 7);
              change(week + 7);
            }}
          >
            <ChevronRight size={17} />
          </button>
        </div>
      </div>
      <div className="dates">
        {Array.from({ length: 7 }, (_, i) => {
          const x = week + i,
            d = plus(t.today, x);
          return (
            <button
              key={x}
              disabled={x > 120}
              aria-pressed={day === x}
              onClick={() => change(x)}
            >
              {!x
                ? "Hoy"
                : fmt(d + "T12:00:00Z", t, { weekday: "short" }).replace(
                    ".",
                    "",
                  )}
              <b>{Number(d.slice(-2))}</b>
            </button>
          );
        })}
      </div>
      {!times ? (
        <p>Buscando horarios…</p>
      ) : !times.length ? (
        <p>No quedan horas para este día. Elige otra fecha.</p>
      ) : (
        [true, false].map((am) => {
          const list = times.filter((x) => hour(x, t) < "12:00" === am);
          return list.length ? (
            <div key={String(am)}>
              <h4>
                {am ? <Sunrise size={16} /> : <Sun size={16} />}
                {am ? "Mañana" : "Tarde"}
              </h4>
              <div className="times">
                {list.map((x) => (
                  <button
                    key={x}
                    aria-pressed={value === x}
                    onClick={() => set(x)}
                  >
                    {hour(x, t)}
                  </button>
                ))}
              </div>
            </div>
          ) : null;
        })
      )}
    </div>
  );
}

export function Booking({
  t,
  data,
  success,
  fail,
  done,
}: Props & { done: () => void }) {
  const [s, service] = useState(data.services[0]),
    [r, person] = useState(data.resources[0]);
  const [at, set] = useState(""),
    [name, input] = useState(demo ? "Andrea Soto" : ""),
    [busy, lock] = useState(false),
    [revision, update] = useState(0);
  const last = useRef({ body: "", key: "" });
  if (!s || !r)
    return (
      <p>Aún no hay servicios o profesionales disponibles en esta empresa.</p>
    );
  async function submit() {
    lock(true);
    const payload = {
      service_id: s.id,
      revision: s.revision,
      resource_id: r.id,
      start_at: at,
      client_name: name.trim(),
    };
    if (JSON.stringify(payload) !== last.current.body)
      last.current = {
        body: JSON.stringify(payload),
        key: crypto.randomUUID(),
      };
    try {
      await api(
        "/companies/" + t.id + "/appointments",
        payload,
        "POST",
        last.current.key,
      );
      success("Solicitud enviada. El negocio debe confirmar tu cita.");
      done();
    } catch (e) {
      fail((e as Error).message);
      set("");
      update((x) => x + 1);
      window.scrollTo(0, 0);
    } finally {
      lock(false);
    }
  }
  return (
    <div className="grid">
      <div className="panel steps">
        <div>
          <Step n={1} title="Elige un servicio" />
          <div className="services">
            {data.services.map((item, i) => {
              const Icon = art[i % art.length];
              return (
                <button
                  key={item.id}
                  aria-pressed={item.id === s.id}
                  onClick={() => {
                    service(item);
                    set("");
                  }}
                >
                  <span className={"tile c" + (i % 4)}>
                    <Icon size={21} />
                  </span>
                  <span>
                    {item.name}
                    <small>
                      {item.duration} min <em>·</em> {money(item.price)}
                    </small>
                  </span>
                  <i>
                    {item.id === s.id && <Check size={12} strokeWidth={3} />}
                  </i>
                </button>
              );
            })}
          </div>
        </div>
        <div>
          <Step n={2} title="Elige un profesional" />
          <div className="people">
            {data.resources.map((item, i) => (
              <button
                key={item.id}
                aria-pressed={r.id === item.id}
                onClick={() => {
                  person(item);
                  set("");
                }}
              >
                <span className={"avatar c" + ((i + 1) % 4)}>
                  {item.name
                    .split(" ")
                    .slice(0, 2)
                    .map((n) => n[0])}
                </span>
                {item.name}
              </button>
            ))}
          </div>
        </div>
        <div>
          <Step n={3} title="Fecha y hora" />
          <Slots {...{ t, s: s.id, r: r.id, value: at, set, fail, revision }} />
        </div>
      </div>
      <aside className="panel">
        <div className="ticket">
          <div className="lines" aria-hidden="true">
            {Array.from({ length: 16 }, (_, i) => (
              <i key={i} style={{ transform: "rotate(" + i * 7 + "deg)" }} />
            ))}
          </div>
          <h2>Resumen de tu cita</h2>
          <div className="flex">
            <MapPin size={15} />
            {t.name}
          </div>
        </div>
        <div className="summary">
          <div className="detail">
            <Scissors />
            <div>
              Servicio
              <strong>
                {s.name} · {s.duration} min
              </strong>
            </div>
          </div>
          <div className="detail">
            <UserRound />
            <div>
              Profesional<strong>{r.name}</strong>
            </div>
          </div>
          <div className="detail">
            <CalendarDays />
            <div>
              Fecha y hora
              <strong>
                {at
                  ? pretty(at, t) + " · " + hour(at, t)
                  : "Selecciona un horario"}
              </strong>
            </div>
          </div>
          <label>
            Tu nombre
            <input
              value={name}
              maxLength={100}
              placeholder="Nombre y apellido"
              onChange={(e) => input(e.target.value)}
            />
          </label>
          <div className="row total">
            Total del servicio<b>{money(s.price)}</b>
          </div>
          <button
            className="primary"
            disabled={!at || name.trim().length < 2 || busy}
            onClick={submit}
          >
            {busy ? "Enviando…" : "Solicitar reserva"}
            <ArrowRight size={18} />
          </button>
          <p className="hint">
            <Info size={16} />
            El negocio tendrá hasta {t.hold_minutes} minutos para confirmar tu
            solicitud.
          </p>
        </div>
      </aside>
    </div>
  );
}

export function Agenda({
  t,
  data,
  manage,
  fail,
  success,
}: Props & { manage: boolean }) {
  const path = "/companies/" + t.id + "/appointments";

  type Cursor = { at: string; id: number };
  type Results = { items: Appointment[]; next: Cursor | null };
  const [results, load] = useState<Results>(),
    [editing, edit] = useState(0),
    [at, set] = useState("");
  const [filter, view] = useState<"active" | "history">("active");
  const [text, input] = useState(""),
    [query, search] = useState(""),
    [day, pick] = useState(""),
    [rid, professional] = useState(""),
    [state, status] = useState("");
  const [pages, move] = useState<Cursor[]>([]),
    [version, reload] = useState(0);
  const [issue, problem] = useState("");
  const current = pages[pages.length - 1];
  function reset() {
    move([]);
    edit(0);
    set("");
  }
  function clear() {
    input("");
    search("");
    pick("");
    professional("");
    status("");
    reset();
  }
  useEffect(() => {
    const timer = setTimeout(() => {
      if (query !== text.trim()) {
        search(text.trim());
        reset();
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [text, query]);
  useEffect(() => {
    let active = true,
      running = false;
    load(undefined);
    problem("");
    async function fetchPage() {
      if (!active || running || document.hidden) return;
      running = true;
      try {
        const response: Results = await api(path + "/search", {
          manage,
          section: filter,
          day: day || null,
          state: state || null,
          resource_id: rid ? +rid : null,
          text: query,
          cursor: current,
        });
        if (!active) return;
        if (!response.items.length && current) {
          move((x) => x.slice(0, -1));
          return;
        }
        problem("");
        load(response);
      } catch (e) {
        if (active) {
          load(undefined);
          problem((e as Error).message);
        }
      } finally {
        running = false;
      }
    }
    fetchPage();
    const timer = setInterval(fetchPage, 15000);
    document.addEventListener("visibilitychange", fetchPage);
    return () => {
      active = false;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", fetchPage);
    };
  }, [path, manage, filter, day, state, rid, query, current, version]);
  const shown = results?.items;
  const options =
    filter === "active"
      ? ["PENDING", "CONFIRMED"]
      : ["COMPLETED", "NO_SHOW", "REJECTED", "CANCELLED", "EXPIRED"];

  async function change(a: Appointment, action: string) {
    try {
      await api(
        path + "/" + a.id,
        {
          action,
          version: a.version,
          start_at: action === "RESCHEDULE" ? at : null,
        },
        "PATCH",
      );
      success(action === "RESCHEDULE" ? "Cita reprogramada" : states[action]);
      edit(0);
    } catch (e) {
      fail((e as Error).message);
    }
    reload((v) => v + 1);
  }
  return (
    <div className="panel pad agenda">
      <div className="row">
        <h2>{filter === "active" ? "Citas activas" : "Historial"}</h2>
        <button
          className="outline"
          onClick={() => {
            view(filter === "active" ? "history" : "active");
            status("");
            reset();
          }}
        >
          {filter === "active" ? "Ver historial" : "Ver activas"}
        </button>
      </div>
      <div className="filters">
        <label>
          Buscar
          <input
            type="search"
            maxLength={80}
            value={text}
            placeholder="Nombre o servicio"
            onChange={(e) => input(e.target.value)}
          />
        </label>
        <label>
          Fecha de la cita
          <input
            type="date"
            value={day}
            min="1900-01-01"
            max="9998-12-31"
            onChange={(e) => {
              pick(e.target.value);
              reset();
            }}
          />
        </label>
        <label>
          Profesional
          <select
            value={rid}
            onChange={(e) => {
              professional(e.target.value);
              reset();
            }}
          >
            <option value="">Todos</option>
            {data.resources.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Estado
          <select
            value={state}
            onChange={(e) => {
              status(e.target.value);
              reset();
            }}
          >
            <option value="">Todos</option>
            {options.map((x) => (
              <option value={x} key={x}>
                {states[x]}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="row">
        <div className="flex">
          <button
            className="outline"
            aria-pressed={day === t.today}
            onClick={() => {
              pick(t.today);
              reset();
            }}
          >
            Hoy
          </button>
          <button
            className="outline"
            aria-pressed={day === plus(t.today, 1)}
            onClick={() => {
              pick(plus(t.today, 1));
              reset();
            }}
          >
            Mañana
          </button>
          {(text || rid || state || day) && (
            <button onClick={clear}>Limpiar filtros</button>
          )}
        </div>
        <small>Hora local · {t.zone.replaceAll("_", " ")}</small>
      </div>
      {issue ? (
        <p role="alert">
          {issue}
          <button onClick={() => reload((v) => v + 1)}>Reintentar</button>
        </p>
      ) : !results ? (
        <p>Actualizando…</p>
      ) : !shown?.length ? (
        <p>No hay citas en esta sección.</p>
      ) : (
        shown.map((a) => (
          <article key={a.id}>
            <div className="row">
              <h3>
                {a.client_name + " · "}
                {a.service_name} · {money(a.quoted_price)}
              </h3>
              <span className={"badge " + a.status}>{states[a.status]}</span>
            </div>
            <p className="flex">
              <Clock3 size={16} />
              {pretty(a.start_at, t)} · {hour(a.start_at, t)} ·{" "}
              {data.resources.find((r) => r.id === a.resource_id)?.name}
            </p>
            {a.status === "PENDING" && (
              <p>
                Pendiente de confirmación hasta las {hour(a.hold_expires_at, t)}
              </p>
            )}
            {filter === "active" && (
              <div className="flex actions">
                {manage && a.status === "PENDING" && (
                  <>
                    <button
                      className="primary"
                      onClick={() => change(a, "CONFIRMED")}
                    >
                      Confirmar
                    </button>
                    <button onClick={() => change(a, "REJECTED")}>
                      Rechazar
                    </button>
                  </>
                )}
                {manage && (
                  <button
                    onClick={() => {
                      edit(editing === a.id ? 0 : a.id);
                      set("");
                    }}
                  >
                    Reprogramar
                  </button>
                )}
                {manage &&
                  a.status === "CONFIRMED" &&
                  Date.parse(a.start_at) <= Date.now() && (
                    <>
                      <button onClick={() => change(a, "COMPLETED")}>
                        Completar
                      </button>
                      <button onClick={() => change(a, "NO_SHOW")}>
                        No asistió
                      </button>
                    </>
                  )}
                {(manage || Date.parse(a.start_at) > Date.now()) && (
                  <button
                    className="danger"
                    onClick={() => {
                      if (confirm("¿Cancelar esta cita?"))
                        change(a, "CANCELLED");
                    }}
                  >
                    Cancelar cita
                  </button>
                )}
              </div>
            )}
            {editing === a.id && (
              <>
                <Slots
                  t={t}
                  s={a.service_id}
                  r={a.resource_id}
                  value={at}
                  set={set}
                  fail={fail}
                />
                <button
                  className="primary"
                  disabled={!at}
                  onClick={() => change(a, "RESCHEDULE")}
                >
                  Guardar horario
                </button>
              </>
            )}
          </article>
        ))
      )}
      {results && (pages.length > 0 || results.next) && (
        <div className="row pager">
          <button
            className="outline"
            disabled={!pages.length}
            onClick={() => {
              move((x) => x.slice(0, -1));
              edit(0);
              window.scrollTo(0, 0);
            }}
          >
            Anterior
          </button>
          <span>Página {pages.length + 1}</span>
          <button
            className="outline"
            disabled={!results.next}
            onClick={() => {
              if (results.next) move([...pages, results.next]);
              edit(0);
              window.scrollTo(0, 0);
            }}
          >
            Siguiente
          </button>
        </div>
      )}
    </div>
  );
}
