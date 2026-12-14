"use client";
import { useState, useEffect } from "react";
import Image from "next/image";
import {
  CalendarDays,
  Check,
  ChevronDown,
  Bell,
  CalendarPlus,
  Store,
  Settings2,
  LogOut,
  Building2,
  ShieldCheck,
  UserRound,
  WalletCards,
} from "lucide-react";
import {
  api,
  session,
  login,
  logout,
  demo,
  choose,
  Company,
  Catalog,
} from "./api";
import { Subscription } from "./subscription";
import { Booking, Agenda } from "./booking";
import { Commercial, Settings, Preferences } from "./management";

const roles = ["cliente", "negocio", "super"];
const labels = ["Cliente", "Negocio", "Superadmin"];
const menus = [
  ["Reservar", "Mis citas", "Avisos"],
  ["Agenda", "Configuración", "Mi plan"],
  ["Empresas"],
];
const icons = [
  [CalendarPlus, null, Bell],
  [null, Settings2, WalletCards],
  [Building2],
];
const profiles = [UserRound, Store, ShieldCheck];
export default function Home() {
  const [companies, setCompanies] = useState<Company[]>([]),
    [data, setData] = useState<Catalog>();
  const [id, setId] = useState(0),
    [mode, setMode] = useState(0),
    [page, setPage] = useState(0);
  const [owned, setOwned] = useState<number[]>([]);
  const [allowed, setAllowed] = useState<number[]>([]),
    [admin, setAdmin] = useState(false);
  const [ready, setReady] = useState(false),
    [error, fail] = useState(""),
    [notice, flash] = useState("");
  const t = companies.find((c) => c.id === id);
  const Profile = profiles[mode];
  const reload = async () => {
    const list: Company[] = await api("/companies");
    setCompanies(list);
    if (!id && list.length) setId(list[0].id);
    const who = await api(
      "/me",
      undefined,
      undefined,
      undefined,
      demo ? "negocio" : undefined,
    );
    setOwned(who.owned);
    setAllowed(who.companies);
    setAdmin(demo || who.super);
    return list;
  };
  function select(value: number) {
    setData(undefined);
    setId(value);
    if (mode === 1) setPage(0);
    fail("");
    flash("");
  }
  function role(i: number) {
    if (i === mode) return;
    choose(roles[i]);
    setPage(0);
    setMode(i);
    flash("");
    fail("");
    const first = companies.find((c) => i !== 1 || allowed.includes(c.id));
    if (first && first.id !== id) select(first.id);
  }
  useEffect(() => {
    (async () => {
      choose("cliente");
      if (!demo && !(await session())) return;
      const list = await reload();

      setId(list[0]?.id || 0);
      setReady(true);
    })().catch((e) => fail(e.message));
  }, []);
  useEffect(() => {
    let valid = true;
    if (id)
      api("/companies/" + id + "/catalog")
        .then((d) => {
          if (valid) setData(d);
        })
        .catch((e) => fail(e.message));
    return () => {
      valid = false;
    };
  }, [id]);
  function success(msg: string) {
    fail("");
    flash(msg);
  }
  const props = t && data ? { t, data, success, fail } : null;
  return (
    <>
      <header>
        <div className="wrap bar">
          <div className="brand">
            <span>
              <CalendarDays size={24} />
              <Check size={15} />
            </span>
            turno
          </div>
          {ready && (
            <>
              <nav>
                {menus[mode].map((name, i) => {
                  if (mode === 1 && i > 0 && !owned.includes(id)) return null;
                  const Icon = icons[mode][i];
                  return (
                    <button
                      key={name}
                      className={i === page ? "active" : ""}
                      onClick={() => {
                        setPage(i);
                        flash("");
                        fail("");
                      }}
                    >
                      {Icon ? (
                        <Icon size={17} />
                      ) : (
                        <Image
                          className="nav-calendar"
                          src="/icons/calendario.png"
                          width={17}
                          height={17}
                          alt=""
                        />
                      )}
                      {name}
                    </button>
                  );
                })}
              </nav>
              <div className="account">
                {demo && <small>DEMO</small>}
                <label className="selector">
                  <Profile size={17} />
                  <select
                    aria-label="Perfil"
                    value={mode}
                    onChange={(e) => role(+e.target.value)}
                  >
                    {labels.map((x, i) =>
                      i === 0 || (i === 1 ? allowed.length : admin) ? (
                        <option value={i} key={x}>
                          {x}
                        </option>
                      ) : null,
                    )}
                  </select>
                  <ChevronDown size={15} />
                </label>
                {!demo && (
                  <button aria-label="Salir" onClick={logout}>
                    <LogOut size={17} />
                  </button>
                )}
              </div>
            </>
          )}
        </div>
      </header>
      <main className="wrap">
        {error && (
          <div role="alert" className="error">
            {error}
            <button onClick={() => fail("")}>Cerrar</button>
          </div>
        )}
        {!ready && !demo ? (
          <button className="primary" onClick={login}>
            Iniciar sesión
          </button>
        ) : !ready ? (
          <p>Conectando con la agenda…</p>
        ) : (
          <>
            <div className="intro">
              <div>
                <div className="kicker">
                  {mode === 0
                    ? "PORTAL CLIENTE"
                    : mode === 1
                      ? "PANEL DEL NEGOCIO"
                      : "ADMINISTRACIÓN"}
                </div>
                <h1>
                  {mode === 0 && page === 0
                    ? "Reserva tu cita"
                    : menus[mode][page]}
                </h1>
              </div>
              {mode !== 2 && t && (
                <label className="selector business">
                  <Store size={18} />
                  <select
                    aria-label="Empresa"
                    value={id}
                    onChange={(e) => select(+e.target.value)}
                  >
                    {companies
                      .filter((c) => mode !== 1 || allowed.includes(c.id))
                      .map((c) => (
                        <option value={c.id} key={c.id}>
                          {c.name}
                        </option>
                      ))}
                  </select>
                  <ChevronDown size={16} />
                </label>
              )}
            </div>
            {notice && (
              <div className="notice" role="status">
                <Check size={18} />
                {notice}
                <button onClick={() => flash("")}>Cerrar</button>
              </div>
            )}
            {mode === 2 ? (
              <Commercial success={success} fail={fail} refresh={reload} />
            ) : !t ? (
              <p>No hay empresas publicadas.</p>
            ) : !props ? (
              <p>Cargando…</p>
            ) : (
              <section key={id + "-" + mode + "-" + page}>
                {mode === 0 && page === 0 ? (
                  <Booking
                    {...props}
                    done={() => {
                      setPage(1);
                      window.scrollTo(0, 0);
                    }}
                  />
                ) : mode === 0 && page === 2 ? (
                  <Preferences {...props} />
                ) : mode === 1 && page === 2 && owned.includes(id) ? (
                  <Subscription t={t} />
                ) : mode === 1 && page === 1 && owned.includes(id) ? (
                  <Settings
                    {...props}
                    refresh={() =>
                      api("/companies/" + id + "/catalog").then(setData)
                    }
                  />
                ) : (
                  <Agenda {...props} manage={mode === 1} />
                )}
              </section>
            )}
          </>
        )}
      </main>
    </>
  );
}
