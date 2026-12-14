# Turno · Operación y verificación

## Cobros por transferencia

El superadministrador registra depósitos que ya comprobó en el banco. La aplicación no inicia transferencias, consulta cartolas ni emite facturas fiscales.

1. Abre **Superadmin → Empresas → Pagos y anticipos** en la empresa correcta. Comprueba la tarifa, la fecha de vencimiento, la deuda y los abonos anteriores.
2. Contrasta banco de origen, fecha bancaria, identificador de operación y monto contra el movimiento acreditado. Usa siempre el mismo nombre para cada banco. Omite números de cuenta, documentos de identidad y datos ajenos al cobro.
3. Registra pesos chilenos enteros y positivos. Verifica la empresa y el importe en la confirmación. El registro guarda el operador, la fecha y la asignación por período. La combinación de banco normalizado, fecha y número de operación identifica una transferencia en toda la plataforma. El texto del banco es de ingreso manual. Una variante del nombre o un error de fecha pueden impedir que se reconozca un duplicado.
4. Abre el historial. El abono se aplica al primer período incompleto y los excedentes cubren los siguientes. El vencimiento solo avanza por períodos completos. Una suscripción suspendida con deuda anterior puede seguir suspendida después de un pago. El inicio del período es inclusivo y el fin es exclusivo.
5. Si el banco, la fecha y la referencia coinciden con el depósito, pero el importe está equivocado, abre **Rectificar monto** en el último pago vigente. Indica el total correcto y el motivo. El sistema anula el registro anterior y vuelve a asignar el importe dentro de la misma transacción. Si falla una validación, el pago original queda intacto. La marca /R seguida del número de registro identifica la corrección interna. No se modifica el identificador bancario.
6. Si el depósito no corresponde, usa **Anular último pago** y explica el motivo. Se conservan las asignaciones anteriores, el operador y la fecha. La referencia de una operación anulada permanece reservada. Para gestionar un error de empresa o de referencia, concilia con soporte antes de volver a registrar el depósito. No inventes identificadores para eludir el control de duplicados.

Solo se puede rectificar o anular la última transferencia vigente de la empresa. El propietario entra en **Negocio → Mi plan** para consultar vencimiento, saldo, abonos, capacidad y hasta 24 movimientos. Puede imprimir el resumen. El personal de agenda no tiene acceso a esta sección. La vista del propietario excluye referencias bancarias, operadores y motivos internos.

Los planes son tarifas independientes. Crea otro plan para cambiar precios de nuevas suscripciones. El cambio de tarifa de empresas ya creadas y las devoluciones bancarias no están automatizados. Una cuenta nueva requiere un usuario del grupo de Cognito `superadmin` para dar de alta el primer plan, empresa y propietario.

## Acceso y disponibilidad

El cliente solo consulta sus citas. El propietario de la empresa puede añadir o revocar al personal de agenda por identificador de Cognito. El personal puede gestionar citas, sin editar servicios, horarios, archivos o accesos. La plataforma reserva los movimientos comerciales al superadministrador.

La agenda web permite buscar por nombre o servicio, filtrar por fecha local, profesional y estado, y alternar entre citas activas e historial. La web y la app consultan páginas de 20 citas. La web actualiza solo la página visible y pausa la actualización automática en pestañas ocultas. La ruta de compatibilidad GET /appointments devuelve hasta 100 citas. Para consultar todas, usa POST /appointments/search con el valor de next como cursor y conserva los mismos filtros.

Al cambiar precios se conserva el importe acordado en cada cita. Si quedan citas futuras activas, los tiempos del servicio se mantienen. Crea otro servicio si necesitas una duración distinta. Un cierre de jornada conserva las citas existentes. Revisa esas citas antes de cerrar y coordina cualquier reprogramación.

## Avisos y privacidad

El modo local registra resultados simulados. En un entorno conectado, la API compara los contactos con los atributos verificados de [Cognito](https://docs.aws.amazon.com/cognito/latest/developerguide/userinfo-endpoint.html). Se requiere consentimiento para registrar el dispositivo. Hay un token activo por cliente y empresa. Al salir desde el móvil se solicita la revocación en todas sus empresas.

Las respuestas ambiguas se muestran al superadministrador en el panel de movimientos de la empresa. Antes de clasificar una entrega, comprueba el proveedor, la hora y el evento. El estado SENT de correo o mensajería indica aceptación por el proveedor, sin acreditar lectura. No reenvíes automáticamente los casos UNKNOWN. Revisa también la cola de errores, pues las entregas fallidas pueden agotar sus reintentos. Una interrupción tras el envío y antes de confirmar la transacción puede producir duplicados.

El trabajador consulta [recibos de Expo](https://docs.expo.dev/push-notifications/sending-notifications/) desde los 15 minutos y separa los casos sin resultado pasadas 24 horas. Los dispositivos no registrados se deshabilitan. Las pruebas locales de proveedores usan simulaciones. Para comprobar la entrega real hacen falta una compilación nativa, credenciales de plataforma y un dispositivo físico.

## Verificación reproducible

Desde la raíz del proyecto en PowerShell, con Docker Desktop activo para la prueba Linux y Chrome para los recorridos web, ejecuta

```powershell
python scripts/local.py start
python scripts/local.py test
backend/.venv/Scripts/python.exe scripts/ledger_check.py
backend/.venv/Scripts/python.exe scripts/load_check.py
python scripts/containers.py
backend/.venv/Scripts/python.exe scripts/recovery.py
Set-Location infra
npm ci
npm run synth
node verify.cjs
npm run synth -- -c stage=prod -c web=https://app.example.org -c alarmEmail=pruebas@example.org
node verify.cjs prod
```

La prueba de lectura inicia una API temporal en 127.0.0.1 con el puerto 8012 y una base de prueba propia. Genera 100 empresas y concentra 10.000 citas en una de ellas. Seis clientes alternan consultas de agenda, historial, citas propias, membresías, disponibilidad y suscripción durante un minuto. Cada cliente inicia hasta dos consultas por segundo. El informe local se guarda en `.local/load.json`. Se miden respuestas HTTP completas y se comprueba el contenido de las páginas. Esta prueba no reproduce los tiempos de red, la entrega de mensajes ni el arranque de funciones en AWS.

Los valores de ejemplo son exclusivos de la síntesis local. No despliegues con ellos. El ensayo de cobros abre una API temporal en el puerto 8011 y elimina su base de prueba al finalizar. La comprobación Docker construye las imágenes y usa PostgreSQL 17 en una red interna sin puertos publicados. El ensayo de recuperación interrumpe brevemente la demo, copia el clúster detenido y compara el número de filas y el resumen SHA-256 de cada tabla pública con la copia restaurada en el puerto 55440. Los archivos ZIP y JSON quedan en `.local/backups`. Protege esa carpeta y las contraseñas locales. El ZIP está sin cifrar y solo es apropiado para la demo con datos ficticios.

## Antes de admitir usuarios reales

- Desplegar primero en staging con dominio, región, identidad de facturación y alertas presupuestarias aprobados. Conectar la rama de Amplify, validar el retorno OAuth de web y móvil, el segundo factor y los permisos IAM con usuarios de dos empresas.
- Verificar la conexión de PostgreSQL con [validación de certificado y nombre de host](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/PostgreSQL.Concepts.General.SSL.html). La imagen fija el SHA-256 del paquete de certificados de RDS. Para renovarlo, verificar su procedencia, actualizar el hash y reconstruir las dos imágenes. Ensayar la rotación de credenciales y confirmar que las funciones usan la nueva versión.
- Confirmar la suscripción de correo a SNS, provocar una alarma controlada, revisar la cola de errores y validar reintentos y conciliación. Probar la carga y descarga privada de S3, SES, WhatsApp y las credenciales de [Expo](https://docs.expo.dev/push-notifications/push-notifications-setup/).
- Medir latencia, consumo de conexiones y retrasos de las colas con carga sostenida. El ensayo de concurrencia comprueba la exclusión de un horario, sin certificar capacidad comercial.
- Restaurar RDS a una instancia aislada, bloquear envíos durante el ensayo, comparar saldos, citas y eventos pendientes y medir el tiempo de recuperación. Verificar las migraciones antes de volver a habilitar tráfico. Si falla una versión, volver a la imagen compatible anterior y conservar las tablas de auditoría. El recurso de migración no deshace datos al eliminar el stack.
- Validar políticas de cancelación, período de prueba, gracia, precios, protección de datos y retención. Confirmar que el repositorio excluye secretos y copias, que el flujo remoto pasa y que las aplicaciones se prueban en iOS y Android.
