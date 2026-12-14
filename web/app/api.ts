import { UserManager } from "oidc-client-ts";
export const demo =
  process.env.NODE_ENV === "development" &&
  process.env.NEXT_PUBLIC_DEMO === "1";
export const base = process.env.NEXT_PUBLIC_API || "http://127.0.0.1:8010";
let token = "";
export function choose(role: string) {
  if (demo) token = role;
}
let manager: UserManager;
export async function session() {
  if (demo) return;
  const domain = process.env.NEXT_PUBLIC_DOMAIN;
  const issuer = process.env.NEXT_PUBLIC_ISSUER!;
  manager = new UserManager({
    authority: issuer,
    client_id: process.env.NEXT_PUBLIC_CLIENT_ID!,
    redirect_uri: location.origin + "/",
    response_type: "code",
    scope: "openid email phone",
    automaticSilentRenew: true,
    metadata: {
      issuer,
      authorization_endpoint: domain + "/oauth2/authorize",
      token_endpoint: domain + "/oauth2/token",
      jwks_uri: issuer + "/.well-known/jwks.json",
      userinfo_endpoint: domain + "/oauth2/userInfo",
    },
  });
  manager.events.addUserLoaded((user) => {
    token = user.access_token;
  });
  manager.events.addAccessTokenExpired(() => {
    token = "";
    location.replace("/");
  });
  if (location.search.includes("code=")) {
    await manager.signinRedirectCallback();
    history.replaceState({}, "", "/");
  }
  const user = await manager.getUser();
  if (user && !user.expired) token = user.access_token;
  return !!token;
}
export const login = () => manager.signinRedirect();
export async function logout() {
  await manager.removeUser();
  location.href =
    process.env.NEXT_PUBLIC_DOMAIN +
    "/logout?client_id=" +
    process.env.NEXT_PUBLIC_CLIENT_ID +
    "&logout_uri=" +
    encodeURIComponent(location.origin + "/");
}
export async function api(
  path: string,
  data?: unknown,
  method = "POST",
  key = crypto.randomUUID() as string,
  credential = token,
) {
  const headers: Record<string, string> = {};
  if (credential) headers.Authorization = "Bearer " + credential;
  if (data) {
    headers["Content-Type"] = "application/json";
    headers["Idempotency-Key"] = key;
  }
  const res = await fetch(base + path, {
    method: data ? method : "GET",
    headers,
    body: data ? JSON.stringify(data) : undefined,
    cache: "no-store",
  });
  if (res.status === 401 && !demo) {
    token = "";
    await manager.removeUser();
    location.replace("/");
    throw Error("Inicia sesión de nuevo");
  }
  const json = await res.json();
  if (!res.ok)
    throw Error(
      typeof json.detail === "string"
        ? json.detail
        : "Revisa los datos e inténtalo nuevamente",
    );
  return json;
}
export type Company = {
  id: number;
  name: string;
  zone: string;
  today: string;
  hold_minutes: number;
};
export type Service = {
  revision: number;
  id: number;
  name: string;
  price: number;
  duration: number;
  rest: number;
  prep: number;
};
export type Resource = {
  revision: number;
  id: number;
  name: string;
  opens: string;
  closes: string;
  days: number[];
};
export type Catalog = { services: Service[]; resources: Resource[] };
export type Appointment = {
  service_name: string;
  quoted_price: number;
  id: number;
  service_id: number;
  resource_id: number;
  start_at: string;
  status: string;
  hold_expires_at: string;
  client_name: string;
  version: number;
};
export const money = (n: number) => "$" + n.toLocaleString("es-CL");
export const fmt = (
  at: string,
  t: Company,
  options: Intl.DateTimeFormatOptions,
) => new Date(at).toLocaleString("es-CL", { timeZone: t.zone, ...options });
export const hour = (at: string, t: Company) =>
  fmt(at, t, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
export const pretty = (at: string, t: Company) =>
  fmt(at, t, { weekday: "short", day: "numeric", month: "short" });
export function plus(day: string, n: number) {
  const d = new Date(day + "T12:00:00Z");
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
