import { useState, useEffect } from "react";
import {
  Alert,
  Image,
  Linking,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  StatusBar,
  Platform,
} from "react-native";
import * as Auth from "expo-auth-session";
import * as Browser from "expo-web-browser";
import * as Device from "expo-device";
import * as Notifications from "expo-notifications";
import { randomUUID } from "expo-crypto";

Browser.maybeCompleteAuthSession();
const demo = __DEV__ && process.env.EXPO_PUBLIC_DEMO === "1";
const url =
  process.env.EXPO_PUBLIC_API ||
  (Platform.OS === "android"
    ? "http://10.0.2.2:8010"
    : "http://127.0.0.1:8010");
const domain = process.env.EXPO_PUBLIC_DOMAIN;
const config = {
  clientId: process.env.EXPO_PUBLIC_CLIENT_ID || "local",
  redirectUri: "turnocitas://callback",
  scopes: ["openid", "email", "phone"],
  usePKCE: true,
};
const discovery = {
  authorizationEndpoint: domain + "/oauth2/authorize",
  tokenEndpoint: domain + "/oauth2/token",
};
type Company = { id: number; name: string; today: string; zone: string };
type Service = {
  revision: number;
  id: number;
  name: string;
  duration: number;
  price: number;
};
type Person = { id: number; name: string };
type Cursor = { id: number; at: string };
type Visit = {
  service_name: string;
  quoted_price: number;
  id: number;
  start_at: string;
  version: number;
  status: string;
  hold_expires_at: string;
  service_id: number;
};
const names: Record<string, string> = {
  PENDING: "Pendiente",
  CONFIRMED: "Confirmada",
  EXPIRED: "Vencida",
  CANCELLED: "Cancelada",
  REJECTED: "Rechazada",
  COMPLETED: "Completada",
  NO_SHOW: "Sin asistencia",
};

function Pick({
  label,
  onPress,
  active = false,
  disabled = false,
}: {
  label: string;
  onPress: () => void;
  active?: boolean;
  disabled?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected: active, disabled }}
      disabled={disabled}
      onPress={onPress}
      style={[s.chip, active && s.green, disabled && { opacity: 0.45 }]}
    >
      <Text style={[s.bold, active && s.white]}>{label}</Text>
    </Pressable>
  );
}
export default function App() {
  const [req, res, prompt] = Auth.useAuthRequest(config, discovery);
  const [token, login] = useState(demo ? "cliente" : "");
  const [list, companies] = useState<Company[]>([]),
    [t, business] = useState<Company>();
  const [services, catalog] = useState<Service[]>([]),
    [people, team] = useState<Person[]>([]);
  const [service, choose] = useState(0),
    [person, select] = useState(0),
    [day, change] = useState("");
  const [times, slots] = useState<string[]>([]),
    [time, pick] = useState(""),
    [name, input] = useState("");
  const [push, enable] = useState(false);
  const [history, archive] = useState(false);
  const [pages, move] = useState<Cursor[]>([]),
    [next, advance] = useState<Cursor | null>(null);
  const cursor = pages[pages.length - 1];
  const [items, visits] = useState<Visit[]>([]),
    [rev, reload] = useState(0),
    [busy, lock] = useState(false);
  const path = "/companies/" + t?.id;
  function error(e: Error) {
    Alert.alert("Turno", e.message);
  }
  async function api(path: string, body?: object, method = "POST") {
    const response = await fetch(url + path, {
      method: body ? method : "GET",
      headers: {
        Authorization: "Bearer " + token,
        "Content-Type": "application/json",
        "Idempotency-Key": randomUUID(),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (response.status === 401) {
      login("");
      business(undefined);
      visits([]);
      input("");
      enable(false);
      throw Error("Sesión vencida");
    }
    const data = await response.json();
    if (!response.ok)
      throw Error(
        typeof data.detail === "string" ? data.detail : "Revisa los datos",
      );
    return data;
  }
  useEffect(() => {
    if (res?.type === "success" && req?.codeVerifier)
      Auth.exchangeCodeAsync(
        {
          clientId: config.clientId,
          redirectUri: config.redirectUri,
          code: res.params.code,
          extraParams: { code_verifier: req.codeVerifier },
        },
        discovery,
      )
        .then((x) => login(x.accessToken))
        .catch(error);
  }, [res]);
  useEffect(() => {
    if (token)
      api("/companies")
        .then((l: Company[]) => {
          companies(l);
          business(l[0]);
        })
        .catch(error);
  }, [token]);
  useEffect(() => {
    if (!t) return;
    let valid = true;
    enable(false);
    api(path + "/preferences")
      .then((p) => {
        if (valid) enable(p.push_enabled);
      })
      .catch(error);
    archive(false);
    move([]);
    advance(null);
    change(t.today);
    choose(0);
    select(0);
    team([]);
    catalog([]);
    visits([]);
    api(path + "/catalog")
      .then((c) => {
        if (valid) {
          catalog(c.services);
          team(c.resources);
          choose(c.services[0]?.id || 0);
          select(c.resources[0]?.id || 0);
        }
      })
      .catch(error);
    return () => {
      valid = false;
    };
  }, [t]);
  useEffect(() => {
    let valid = true;
    visits([]);
    advance(null);
    if (t)
      api(path + "/appointments/search", {
        section: history ? "history" : "active",
        cursor,
      })
        .then((page) => {
          if (!valid) return;
          if (!page.items.length && cursor) {
            move((old) => old.slice(0, -1));
            return;
          }
          visits(page.items);
          advance(page.next);
        })
        .catch((e) => {
          if (valid) error(e);
        });
    return () => {
      valid = false;
    };
  }, [t, rev, history, cursor]);
  useEffect(() => {
    let valid = true;
    slots([]);
    pick("");
    if (t && day && person && service)
      api(
        path +
          "/slots?day=" +
          day +
          "&service_id=" +
          service +
          "&resource_id=" +
          person,
      )
        .then((rows) => {
          if (valid) slots(rows);
        })
        .catch(error);
    return () => {
      valid = false;
    };
  }, [t, day, service, person, rev]);
  function fmt(at: string, withDate = false) {
    return new Date(at).toLocaleString("es-CL", {
      timeZone: t?.zone,
      hour: "2-digit",
      minute: "2-digit",
      ...(withDate ? { month: "short", day: "numeric" } : {}),
    });
  }
  async function togglePush() {
    try {
      let deviceToken: string | null = null;
      if (!push) {
        if (!Device.isDevice)
          throw Error("Usa un dispositivo físico para habilitar avisos.");
        const projectId = process.env.EXPO_PUBLIC_PROJECT_ID;
        if (!projectId) throw Error("Falta configurar el proyecto Expo.");
        if (Platform.OS === "android")
          await Notifications.setNotificationChannelAsync("default", {
            name: "Citas",
            importance: Notifications.AndroidImportance.HIGH,
          });
        const permission = await Notifications.requestPermissionsAsync();
        if (!permission.granted)
          throw Error(
            "Autoriza las notificaciones en los ajustes del teléfono.",
          );
        deviceToken = (await Notifications.getExpoPushTokenAsync({ projectId }))
          .data;
      }
      await api(path + "/push", { token: deviceToken });
      enable(Boolean(deviceToken));
    } catch (e) {
      error(e as Error);
    }
  }
  async function save(a?: Visit) {
    lock(true);
    try {
      if (a)
        await api(
          path + "/appointments/" + a.id,
          { action: "CANCELLED", version: a.version },
          "PATCH",
        );
      else
        await api(path + "/appointments", {
          service_id: service,
          revision: services.find((x) => x.id === service)?.revision,
          resource_id: person,
          start_at: time,
          client_name: name.trim(),
        });
      archive(Boolean(a));
      move([]);
      Alert.alert(a ? "Cita cancelada" : "Solicitud enviada");
    } catch (e) {
      error(e as Error);
    } finally {
      reload((x) => x + 1);
      lock(false);
    }
  }
  return (
    <ScrollView style={s.body} contentContainerStyle={s.content}>
      <StatusBar barStyle="dark-content" />
      <Text style={s.logo}>turno</Text>
      {!token ? (
        <Pick
          label="Iniciar sesión"
          active
          disabled={!req || !domain}
          onPress={() => prompt()}
        />
      ) : (
        <>
          <Text style={s.heading}>Reserva tu cita</Text>
          <View style={s.row}>
            {list.map((x) => (
              <Pick
                key={x.id}
                label={x.name}
                active={x.id === t?.id}
                onPress={() => business(x)}
              />
            ))}
          </View>
          <Text style={s.heading}>Servicio</Text>
          {services.map((x) => (
            <Pick
              key={x.id}
              label={
                x.name +
                " · " +
                x.duration +
                " min · $" +
                x.price.toLocaleString("es-CL")
              }
              active={service === x.id}
              onPress={() => choose(x.id)}
            />
          ))}
          <Text style={s.heading}>Profesional</Text>
          <View style={s.row}>
            {people.map((x) => (
              <Pick
                key={x.id}
                label={x.name}
                active={person === x.id}
                onPress={() => select(x.id)}
              />
            ))}
          </View>
          <Text style={s.heading}>Fecha y hora</Text>
          <ScrollView horizontal>
            {t &&
              Array.from({ length: 31 }, (_, i) => {
                const d = new Date(t.today + "T12:00:00Z");
                d.setUTCDate(d.getUTCDate() + i);
                const str = d.toISOString().slice(0, 10);
                return (
                  <Pick
                    key={str}
                    label={d.toLocaleDateString("es-CL", {
                      day: "numeric",
                      month: "short",
                    })}
                    active={day === str}
                    onPress={() => change(str)}
                  />
                );
              })}
          </ScrollView>
          <View style={s.row}>
            {times.length ? (
              times.map((x) => (
                <Pick
                  key={x}
                  label={fmt(x)}
                  active={time === x}
                  onPress={() => pick(x)}
                />
              ))
            ) : (
              <Text>Sin horas disponibles</Text>
            )}
          </View>
          <TextInput
            style={s.chip}
            value={name}
            onChangeText={input}
            accessibilityLabel="Tu nombre"
            placeholder="Nombre y apellido"
          />
          <Pick
            label="Solicitar reserva"
            disabled={!time || name.trim().length < 2 || busy}
            onPress={() => save()}
            active
          />
          <View style={s.headingRow}>
            <Image
              source={require("./assets/calendario-confirmado.png")}
              style={s.calendar}
              accessible={false}
            />
            <Text style={s.heading}>Mis citas</Text>
          </View>
          <View style={s.row}>
            <Pick
              label="Activas"
              active={!history}
              onPress={() => {
                archive(false);
                move([]);
              }}
            />
            <Pick
              label="Historial"
              active={history}
              onPress={() => {
                archive(true);
                move([]);
              }}
            />
            <Pick label="Actualizar" onPress={() => reload((x) => x + 1)} />
          </View>
          {items.map((x) => (
            <View style={s.chip} key={x.id}>
              <Text style={s.bold}>
                {x.service_name} · ${x.quoted_price.toLocaleString("es-CL")} ·{" "}
                {fmt(x.start_at, true)}
              </Text>
              <Text>
                {names[x.status]}{" "}
                {x.status === "PENDING"
                  ? "hasta " + fmt(x.hold_expires_at)
                  : ""}
              </Text>
              {["PENDING", "CONFIRMED"].includes(x.status) &&
                Date.parse(x.start_at) > Date.now() && (
                  <Pick
                    disabled={busy}
                    label="Cancelar cita"
                    onPress={() =>
                      Alert.alert("¿Cancelar cita?", fmt(x.start_at, true), [
                        { text: "Volver" },
                        { text: "Sí", onPress: () => save(x) },
                      ])
                    }
                  />
                )}
            </View>
          ))}
          {(pages.length > 0 || next) && (
            <View style={s.row}>
              <Pick
                label="Página anterior"
                disabled={!pages.length}
                onPress={() => move((p) => p.slice(0, -1))}
              />
              <Pick
                label="Siguiente"
                disabled={!next}
                onPress={() => {
                  if (next) move((p) => [...p, next]);
                }}
              />
            </View>
          )}
          {!demo && t && (
            <Pick
              label={
                push
                  ? "Desactivar avisos en esta empresa"
                  : "Activar avisos en esta empresa"
              }
              onPress={togglePush}
            />
          )}
          {!demo && (
            <Pick
              label="Salir"
              onPress={async () => {
                try {
                  await api("/me/unregister", {});
                } catch {
                  Alert.alert(
                    "No se pudo revocar el dispositivo. Revisa tus preferencias al volver a entrar.",
                  );
                }
                login("");
                input("");
                enable(false);
                if (domain)
                  Browser.openAuthSessionAsync(
                    domain +
                      "/logout?client_id=" +
                      config.clientId +
                      "&logout_uri=" +
                      encodeURIComponent(config.redirectUri),
                    config.redirectUri,
                  ).catch(error);
                business(undefined);
                visits([]);
              }}
            />
          )}
        </>
      )}
      <Text
        accessibilityRole="link"
        style={s.credits}
        onPress={() =>
          Linking.openURL(
            "https://www.flaticon.es/icono-gratis/simbolo-de-verificacion-del-calendario_17434304",
          ).catch(error)
        }
      >
        Icono de O.moonstd en Flaticon
      </Text>
    </ScrollView>
  );
}
const s = StyleSheet.create({
  body: { backgroundColor: "#f5f9f7" },
  content: { padding: 20, paddingTop: 66, paddingBottom: 70 },
  logo: { color: "#087964", fontSize: 34, fontWeight: "900" },
  heading: {
    fontSize: 21,
    fontWeight: "800",
    color: "#123f38",
    marginVertical: 18,
  },
  row: { flexDirection: "row", flexWrap: "wrap" },
  headingRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  calendar: { width: 22, height: 22 },
  credits: {
    color: "#526761",
    textAlign: "center",
    marginTop: 24,
    textDecorationLine: "underline",
  },
  chip: {
    backgroundColor: "white",
    padding: 14,
    borderRadius: 13,
    borderColor: "#d5e6df",
    borderWidth: 1,
    margin: 4,
  },
  green: { backgroundColor: "#087964" },
  bold: { fontWeight: "700", color: "#173933" },
  white: { color: "white" },
});
