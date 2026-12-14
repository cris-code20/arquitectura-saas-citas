# SaaS de citas multiempresa · Arquitectura AWS + Amplify

**Diseño propuesto · 12 de diciembre de 2026 · No desplegado**

## 1. Decisión principal

Usar **AWS Amplify Hosting para Next.js** y componer el resto de la plataforma con servicios AWS. Amplify Hosting admite aplicaciones Next.js con renderizado en servidor; se debe fijar una versión compatible con la modalidad de hosting seleccionada.[1]

Conservar **FastAPI + PostgreSQL**. Para el backend, propongo **API Gateway HTTP API → Lambda con FastAPI y AWS Lambda Web Adapter**. El adaptador oficial incluye un ejemplo FastAPI y soporte para HTTP API.[2]

No propongo convertir el dominio a un backend GraphQL/DynamoDB generado ni introducir microservicios. API, tareas y consumidores comparten un monolito modular y su modelo de datos, aunque tengan puntos de entrada Lambda separados.

**Supuestos por validar:** operación inicial de volumen bajo o moderado; citas individuales con un empleado/recurso; sin historia clínica ni expedientes médicos; frontend único para los tres perfiles; pagos de suscripción a la plataforma separados de posibles cobros por citas. Región inicial propuesta: `us-east-1`, sujeta a requisitos de residencia, latencia y disponibilidad de servicios.

## 2. Mapa de componentes

| Capa | Componente propuesto | Responsabilidad |
|---|---|---|
| Web | Next.js en Amplify Hosting | Superadministrador, administrador del negocio y cliente; despliegue desde Git; dominio y HTTPS. |
| Móvil | React Native + Expo | Aplicación iOS/Android; usa la misma API. Su compilación y distribución son independientes de Amplify Hosting. |
| Identidad | Amazon Cognito User Pool | Registro, inicio de sesión y MFA para operadores privilegiados. |
| Entrada | API Gateway HTTP API | Rutas, CORS, límites y autorización JWT; webhooks con verificación propia. |
| Dominio | Lambda + FastAPI + Web Adapter | Servicios, empleados, agenda, reservas, empresas y facturación SaaS. |
| Datos | Amazon RDS for PostgreSQL privado | Transacciones, aislamiento por empresa, bloqueo de horarios y libro de cobros. |
| Archivos | Amazon S3 privado | Logotipos, comprobantes y documentos; autorización y URLs firmadas desde la API. |
| Tareas | EventBridge Scheduler → Lambda jobs | Revisar vencimientos de reservas, recordatorios y suscripciones; publicar la outbox. |
| Colas | Amazon SQS + DLQ | Entrega asíncrona, reintentos y recuperación de errores. |
| Consumidores | Lambda workers | Notificaciones y otras integraciones; registrar resultados y evitar efectos duplicados. |
| Correo | Amazon SES | Confirmaciones, avisos y recordatorios. |
| WhatsApp | AWS End User Messaging Social | Canal WhatsApp vinculado a una cuenta de WhatsApp Business. |
| Push | Expo Push Service → FCM/APNs | Notificaciones de la aplicación móvil; proveedor externo a AWS. |
| Cobros | Pasarela por seleccionar + webhooks | Cobrar suscripciones; alternativa inicial de transferencia y registro manual auditado. |
| Operación | CloudWatch, Secrets Manager, IAM, KMS | Observabilidad, secretos y permisos mínimos; retención y cifrado según configuración. |
| Infraestructura | AWS CDK + CI/CD | Backend, red y datos como código; pipeline web independiente en Amplify. |

Las capacidades de JWT de API Gateway, integración WhatsApp y push se sustentan respectivamente en las referencias [3], [8] y [9]. La tabla es una propuesta, no un inventario de recursos existentes.

## 3. Perfiles y módulos del monolito

### Superadministrador

- Empresas, planes y límites por plan.
- Suscripciones mensuales/anuales, vencimientos y períodos de gracia.
- Cargos, pagos, deudas y anticipos aplicados a períodos.
- Auditoría y soporte; cualquier acceso a datos de un negocio debe ser explícito y quedar registrado.

### Administrador del negocio

- Servicios, precios, duración y tiempos de preparación/descanso.
- Empleados, recursos, horarios, excepciones y disponibilidad.
- Confirmar, rechazar, cancelar o reprogramar citas.
- Permisos internos y configuración de avisos.

### Cliente

- Catálogo público limitado a servicios y perfiles publicados.
- Reservar, consultar y cancelar sus propias citas según la política del negocio.
- Notificaciones y preferencias de contacto.

Estructura lógica propuesta:

```text
backend/app/
  identity/          # usuarios, membresías y permisos
  tenants/           # empresas, sedes y configuración
  catalog/           # servicios, precios y recursos
  availability/      # horarios, excepciones y cálculo de huecos
  appointments/      # estados, reservas y reprogramación
  billing/           # planes, períodos, cargos y anticipos
  notifications/     # preferencias, plantillas y entregas
  integrations/      # pasarela, SES, WhatsApp y Expo
  audit/             # acciones sensibles
  shared/            # persistencia, outbox y utilidades comunes
```

No crear un servicio desplegado por cada carpeta.

## 4. Autenticación y aislamiento multiempresa

Propongo un User Pool compartido con clientes de aplicación para web y móvil. Usar OAuth Authorization Code + PKCE; ningún secreto de cliente en una aplicación móvil o bundle público. API Gateway valida los JWT configurando emisor, audiencia y scopes apropiados.[3]

La autorización del dominio debe resolverse en FastAPI:

1. Identificar al usuario por `sub` validado.
2. Consultar una membresía activa para la empresa seleccionada.
3. Validar permiso, estado de la suscripción y acceso al recurso concreto.
4. Para clientes, comprobar además que la cita sea propia; el catálogo público se expone mediante rutas/proyecciones limitadas.

Un usuario puede pertenecer a varias empresas. No confiar en `tenant_id` recibido por cabecera, URL o cuerpo como prueba de pertenencia.

**Datos:** todas las tablas del negocio llevan `tenant_id`; las claves foráneas y claves únicas deben incluirlo cuando corresponda, para impedir relaciones cruzadas. Agregar Row-Level Security con políticas de lectura y escritura. Los propietarios y roles `BYPASSRLS` pueden eludir RLS; por ello el rol de ejecución no debe ser propietario ni tener ese atributo y se debe aplicar `FORCE ROW LEVEL SECURITY` donde corresponda.[4]

Configurar el contexto de empresa con `set_config('app.tenant_id', ..., true)` dentro de cada transacción; nunca mantener el tenant como estado permanente de una conexión reutilizada. Separar el rol de migraciones. Jobs multiempresa deben recorrer empresas con contexto explícito o usar operaciones administrativas acotadas y auditadas; no dar un bypass global a la API ordinaria.

## 5. Reservas sin duplicados

### Estados propuestos

```text
PENDING → CONFIRMED → COMPLETED / NO_SHOW
PENDING → REJECTED / CANCELLED / EXPIRED
CONFIRMED → CANCELLED
```

Una reprogramación debe adquirir el nuevo intervalo y liberar el anterior en una sola transacción.

### Flujo

1. El cliente solicita servicio, empleado/recurso e intervalo.
2. FastAPI valida disponibilidad, duración, permisos y suscripción.
3. En transacción: expirar bloqueos vencidos del recurso relevante, comprobar restricciones y crear `PENDING` con `hold_expires_at` más un evento outbox.
4. El administrador confirma o rechaza. Confirmar exige que siga pendiente y que no haya vencido; la comprobación y el cambio son atómicos.
5. Rechazo, cancelación o expiración liberan el intervalo.
6. La outbox produce los avisos y trabajos derivados.

**Supuesto de producto:** bloqueo pendiente de 15 minutos, configurable y por confirmar contigo. Mostrar al cliente la hora de vencimiento; no es una reserva indefinida.

La defensa final debe estar en PostgreSQL, no solo en una consulta previa. PostgreSQL ofrece restricciones de exclusión para impedir intervalos solapados; `btree_gist` permite combinarlas con identificadores escalares.[5]

Propuesta: restringir por `(tenant_id, resource_id, tstzrange(start_at, end_at, '[)'))` para estados `PENDING` y `CONFIRMED`. Incluir los márgenes del servicio en el intervalo ocupado. No usar `now()` para hacer que la restricción expire sola: cambiar el estado explícitamente al vencer. El proceso periódico limpia atrasos, y el camino transaccional limpia vencimientos relevantes antes de reservar.

Usar actualizaciones condicionales o bloqueo de fila para resolver carreras entre confirmar, cancelar y expirar. Si dos solicitudes compiten, una debe recibir conflicto `409`, no dos confirmaciones. Agregar `Idempotency-Key` con almacenamiento del resultado y alcance por usuario/empresa/operación.

Persistir instantes en UTC y la zona IANA del negocio para mostrar horarios y calcular jornadas. Las citas con capacidad grupal o varios recursos simultáneos necesitan una extensión de este modelo y no se dan por resueltas aquí.

## 6. Notificaciones y tareas confiables

**Patrón propuesto:** guardar el cambio de cita y su evento outbox en la misma transacción. Una Lambda jobs publica eventos pendientes en SQS y los marca tras el envío. Un fallo entre ambos pasos puede repetir un mensaje: los consumidores deben deduplicar por `event_id` y versión de cita.

Lambda con SQS puede procesar mensajes más de una vez. Implementar consumidores idempotentes, respuestas parciales de lote y DLQ con alertas.[6]

Para el MVP, propongo un barrido periódico de jobs sobre índices de vencimientos, outbox y recordatorios. EventBridge Scheduler admite programaciones recurrentes y únicas, con precisión de 60 segundos, por lo que no debe ser la única barrera para confirmar un hold vencido.[7]

- Antes de un recordatorio, releer estado y versión de cita: no enviar avisos de una reserva cancelada o reprogramada.
- Registrar intento, proveedor, identificador de entrega y resultado. Si el proveedor no admite idempotencia, contemplar el estado ambiguo de un timeout; no prometer entrega exactamente una vez.
- SES: preparar dominio remitente y salida del sandbox; dentro del sandbox los destinatarios están restringidos a identidades verificadas.[10]
- WhatsApp: AWS End User Messaging Social integra WhatsApp y vincula una WABA; preparar cuenta, número y plantillas aplicables antes de habilitar el canal.[8]
- Expo Push: requiere integración con los servicios FCM/APNs y credenciales de las plataformas; contemplar permisos del usuario y tokens inválidos.[9]

## 7. Suscripciones, deudas y anticipos

Diseño propuesto del libro de cobros:

- `plans`, `plan_prices`, `subscriptions`, `billing_periods`.
- `charges`, `payments`, `payment_allocations`, `credits` y auditoría.
- Registrar importes en unidades monetarias menores y moneda explícita; no usar flotantes.
- Un anticipo es un pago/crédito aplicado a períodos definidos, no simplemente cambiar `expires_at` sin trazabilidad.
- Calcular vencimientos por períodos de calendario con reglas explícitas para fin de mes y anualidades.
- Estados comerciales propuestos: `TRIAL`, `ACTIVE`, `PAST_DUE`, `SUSPENDED`, `CANCELLED`, con período de gracia configurable.
- Un webhook debe verificar firma sobre el cuerpo original, impedir repeticiones por ID del proveedor y aplicar el movimiento en transacción. No activar una suscripción por el retorno del navegador.
- Webhooks de la pasarela sin JWT de Cognito, pero con autenticación/verificación propia y límites; resto de rutas privadas con JWT.
- Al suspender: bloquear nuevas reservas y cambios comerciales; conservar consulta y cancelación de citas existentes según la política acordada.

La pasarela queda pendiente de elegir según país de la entidad vendedora, moneda y compatibilidad con recurrencia. No se supone disponibilidad de una marca concreta. Diferenciar comprobante interno de factura fiscal; esta propuesta no define obligaciones tributarias.

## 8. Red, seguridad y operación

Diseño de red: Lambda API/jobs/workers con interfaces en subredes privadas y RDS sin acceso público. El grupo de seguridad de PostgreSQL solo admite el grupo autorizado del backend. Los servicios administrados como Amplify, API Gateway, SQS, S3 y SES no se dibujan como máquinas dentro de esas subredes.

Para salida IPv4 a Expo y otros proveedores públicos, contemplar NAT Gateway en subred pública, Internet Gateway y rutas privadas. Conectar Lambda a una subred pública no le da acceso a Internet.[11]

La NAT y los endpoints privados tienen consecuencias de costo y disponibilidad. No se incluye una cifra sin dimensionamiento. Para alta disponibilidad, evaluar salida por zona; una sola NAT inicial debe tratarse como compromiso explícito. El esquema es lógico y omite el detalle de tablas de rutas y AZ.

- Secrets Manager para credenciales y secretos; nunca incluirlos en variables públicas de Next.js.
- IAM de mínimo privilegio por función; TLS, cifrado y backups según configuración declarada.
- Limitar concurrencia de Lambda y el pool por instancia. Evaluar RDS Proxy para compartir conexiones; su pooling está documentado, pero no lo incluyo como requisito gratuito.[12]
- MFA para superadministración, auditoría de cambios sensibles y segregación de permisos.
- Logs estructurados con `request_id`, `tenant_id` y `event_id`, evitando tokens y datos sensibles.
- Alarmas por errores API, cola acumulada, DLQ, antigüedad de outbox, fallos de notificación y conexiones/almacenamiento de BD.
- Backups y recuperación a un instante según retención configurada; ensayar restauración antes de operar comercialmente.
- Separar desarrollo, staging y producción; no conectar previews de Amplify a la base productiva.

## 9. Secuencia de implementación

1. **Base:** CDK, red/datos, Cognito, API y frontend; migraciones y pruebas de aislamiento.
2. **Agenda:** servicios, empleados, disponibilidad, reservas y pruebas concurrentes.
3. **Comercial:** empresas, planes, libro de cobros y pagos manuales auditados o pasarela seleccionada.
4. **Mensajería:** outbox, jobs, SQS/DLQ, SES; después WhatsApp y push.
5. **Salida a producción:** restauración ensayada, alarmas, pruebas de carga y presupuesto.

Para una beta económica propongo web responsive primero, RDS Single-AZ solo si se acepta su disponibilidad y copias configuradas; para producción comercial, evaluar Multi-AZ. No añadir inicialmente Kubernetes, Redis, OpenSearch, una BD por empresa o microservicios.

## 10. Aceptación y límites de esta entrega

Antes de desplegar debe verificarse: dos reservas simultáneas no se solapan; un usuario no accede a otra empresa ni con identificadores manipulados; una confirmación tardía falla; webhooks repetidos no duplican pagos; recordatorios obsoletos se descartan; reintentos de outbox no pierden eventos; una restauración recupera datos y colas se reconcilian.

**Esta entrega contiene un diseño y un diagrama, no infraestructura ejecutada ni una aplicación probada.** Pendientes de tu aprobación: duración del hold, política de cancelación/gracia, capacidad por recurso, volumen esperado, región y pasarela. Sin esos datos no se afirma un costo mensual ni capacidad garantizada.

## Sources

[1] https://docs.aws.amazon.com/amplify/hosting/userguide/ssr-amplify-support.html
[2] https://github.com/aws/aws-lambda-web-adapter
[3] https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-jwt-authorizer.html
[4] https://www.postgresql.org/docs/current/ddl-rowsecurity.html
[5] https://www.postgresql.org/docs/current/rangetypes.html
[6] https://docs.aws.amazon.com/lambda/latest/dg/with-sqs.html
[7] https://docs.aws.amazon.com/scheduler/latest/UserGuide/schedule-types.html
[8] https://docs.aws.amazon.com/social-messaging/latest/userguide/what-is-service.html
[9] https://docs.expo.dev/push-notifications/overview
[10] https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html
[11] https://docs.aws.amazon.com/lambda/latest/dg/configuration-vpc-internet.html
[12] https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/rds-proxy.html
