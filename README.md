# Turno · SaaS de citas

Versión local de la [arquitectura propuesta](arquitectura.md). El [diagrama](diagrama.svg) y las evidencias originales se conservan. La demostración se ejecuta en Windows x64 y guarda datos en PostgreSQL local. No requiere Docker ni una cuenta AWS.

## Usar la demo

En PowerShell, desde esta carpeta, con Node 24, npm, Python 3.12 a 3.14 y uv disponibles en PATH, ejecuta

```powershell
python scripts/local.py start
```

Entra a [Turno](http://127.0.0.1:3000). El primer arranque instala dependencias e inicializa la base. La primera carga puede tardar mientras Next compila. La [API interactiva](http://127.0.0.1:8010/docs) está disponible localmente.

1. Como **Cliente**, elige Estudio Nativa, un servicio, un profesional y una hora. Usa un nombre ficticio. Solicita la reserva.
2. Cambia a **Negocio** en la esquina superior derecha. Confirma, rechaza, reprograma o cancela desde Agenda. En Configuración puedes editar servicios, profesionales y jornadas, reabrir días bloqueados y conceder o revocar acceso al personal de agenda.
3. Vuelve a **Cliente** y revisa Mis citas. Filtra por fecha, profesional, estado o texto. La agenda se actualiza cada 15 segundos mientras la pestaña está visible.
4. Como **Superadmin**, crea planes y empresas, registra abonos, aplica anticipos y revisa el historial de transferencias. Puedes rectificar el importe del último pago vigente. Como propietario, consulta **Negocio → Mi plan** para imprimir el estado de tu suscripción. Usa `negocio` como identificador de administrador para gestionarla con el mismo perfil de prueba. Casa Norte tiene otro administrador.
5. Para detener la aplicación sin borrar los datos, ejecuta `python scripts/local.py stop`. Vuelve a ejecutar `start` para abrirla otro día.

Los puertos locales son 3000, 8010 y 55439. La carpeta ignorada `.local` contiene la base, contraseñas generadas, registros y capturas. No la publiques. Los identificadores de demostración son públicos y el servidor escucha en la interfaz local. No uses datos reales ni compartas la demo por túneles. En la demo los avisos se registran en la base. No se envían mensajes ni se mueve dinero.

## Decisiones provisionales

- Zona America/Santiago, CLP, planes y precios ficticios. Prueba de 30 días y 5 días de gracia. Cada empresa permite configurar la duración de los bloqueos y la gracia al crearla.
- Una cita ocupa a un profesional. Todos los profesionales de una empresa ofrecen su catálogo completo. Los intervalos de inicio se calculan cada 15 minutos e incluyen preparación y descanso. La web ofrece hasta 120 días hacia adelante y el móvil muestra 31 fechas.
- La solicitud vence al cabo de 15 minutos por defecto o al inicio de la cita si ocurre antes. El cliente puede cancelar antes del inicio. Se bloquean nuevas reservas en suspensión y se conservan consulta y cancelación.
- La demo tiene dos planes de ejemplo. Una base nueva fuera de la demo empieza vacía. El superadministrador crea cada tarifa como un plan independiente. Se admiten abonos y anticipos, con un límite de 24 períodos por registro. No hay prorrateo ni facturación fiscal.
- Solo se registran transferencias confirmadas manualmente. No hay pasarela ni webhook. Consulta [Operación y verificación](OPERACION.md) para la conciliación y los ensayos locales.

## Código y pruebas

| Carpeta | Contenido |
|---|---|
| web | Next.js, selector de perfil local y acceso con Cognito mediante OAuth con PKCE |
| backend/app | API FastAPI, autorización, reservas, suscripciones, outbox, tareas y entregas |
| backend/migrations | SQL ordenado por nombre, con RLS forzada, claves compuestas y exclusión GiST |
| mobile | Cliente de reservas React Native con Expo |
| infra | AWS CDK, Lambda con Web Adapter y funciones de tareas, entregas y migraciones |
| scripts | Arranque, parada y recorrido automatizado en Chrome |

```powershell
python scripts/local.py test
python scripts/local.py start
Set-Location scripts
node smoke.cjs --flow
Set-Location ..
```

Las pruebas de API crean y eliminan una base temporal propia en el PostgreSQL de desarrollo. El recorrido de Chrome crea y cancela una cita de prueba en la demo y deja capturas en `.local`. Sin `--flow` solo se consulta disponibilidad. El flujo de verificación de GitHub Actions está en `.github/workflows/verify.yml`. Para compilar la web, detén el servidor de desarrollo y ejecuta `npm ci` y `npm run build` dentro de web. Los dos modos usan la carpeta .next.

Para Expo, ejecuta `npm ci` en mobile. En desarrollo con emulador Android, usa `$env:EXPO_PUBLIC_DEMO="1"` y `npm start`. El cliente usa 10.0.2.2 para alcanzar el servidor del equipo desde Android. Para una compilación con identidad real configura EXPO_PUBLIC_API, EXPO_PUBLIC_CLIENT_ID y EXPO_PUBLIC_DOMAIN, con retorno turnocitas://callback. Se requiere una compilación nativa que registre este esquema. Configura EXPO_PUBLIC_PROJECT_ID para registrar el dispositivo en Expo y reconstruye la app con expo-notifications. Las exportaciones de Expo no son instaladores.

## AWS

En infra, ejecuta `npm ci` y `npm run synth` para generar la plantilla local. La infraestructura puede generar costos al desplegarse. El contexto stage admite dev, staging y prod. La región se selecciona al desplegar. La propuesta inicial es us-east-1. La plantilla de desarrollo usa una NAT y RDS Single-AZ. Producción define dos NAT y Multi-AZ.

Antes de una puesta en marcha hay que definir el dominio HTTPS real en el contexto web, conectar Git a Amplify con la raíz web y amplify.yml, configurar alarmEmail y construir las imágenes con Docker. El recurso Schema de CDK invoca la migración antes de crear la API, el consumidor y el programador. El grupo de Cognito superadmin habilita el panel de plataforma. El pool exige segundo factor TOTP para todos los usuarios. El rol de ejecución de PostgreSQL se crea en la migración y carece de privilegios de propietario.

No actives el modo de demostración en Amplify. Las salidas de CDK proporcionan ApiUrl, WebClient, MobileClient, Issuer y LoginUrl. Para una web independiente corresponden a NEXT_PUBLIC_API, NEXT_PUBLIC_CLIENT_ID, NEXT_PUBLIC_ISSUER y NEXT_PUBLIC_DOMAIN. No hay secretos en el bundle.

Las pruebas locales no validan los servicios externos. En staging falta verificar los contactos de Cognito, habilitar los remitentes de SES, configurar WhatsApp y probar push en dispositivos físicos. Los parámetros de mensajería de CDK son email, waId, waArn, waTemplate y waVersion. También queda por validar el acceso IAM, el destino SNS, el presupuesto, la rotación de credenciales, la restauración de RDS, el comportamiento bajo carga sostenida y la distribución móvil. No se ha desplegado la plantilla ni ejecutado el flujo de CI remoto.

Referencias de implementación en [Amplify con Next.js](https://docs.aws.amazon.com/amplify/latest/userguide/ssr-amplify-support.html), [Lambda Web Adapter](https://github.com/aws/aws-lambda-web-adapter), [JWT de HTTP API](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-jwt-authorizer.html), [RLS en PostgreSQL](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) y [WhatsApp en AWS](https://docs.aws.amazon.com/social-messaging/latest/APIReference/API_SendWhatsAppMessage.html).

## Créditos de iconos

- El favicon y el icono de «Mis citas» en la app móvil usan el [calendario confirmado de O.moonstd](https://www.flaticon.es/icono-gratis/simbolo-de-verificacion-del-calendario_17434304).
- La navegación de la web usa el [calendario de O.moonstd](https://www.flaticon.es/icono-gratis/calendario_16867591).

Ambos recursos se usan con atribución según la [licencia de Flaticon](https://www.flaticon.es/legal).
