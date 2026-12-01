# Asistente de Disputas: LM Sterling

Es un asistente **entre Luis y Angel**: **Angel** habla con él por **Discord** y **Luis** por **WhatsApp**. Su meta: **sacar a los clientes del rojo en la Dispute List** para que la disputer los pueda trabajar y darles resultados.

**Cómo trabaja con Angel:**
1. **En la mañana** le da su lista de tareas.
2. **Después lo deja trabajar.** Angel le va contando cómo va su día y el agente **lo anota todo**.
3. **A la 1:00 pm** hace la auditoría: solo lo que se le está pasando.
4. **A las 3:00 pm** (cuando Angel sale) hace el **cierre del día**: le confirma lo que quedó anotado, que sirve de respaldo, y le pregunta si falta algo.

Así Angel sabe qué hacer cada día sin que nadie lo esté persiguiendo, y Luis puede revisar todo lo que se hizo.

## La regla que sigue (en este orden)
1. **¿Está al día con nosotros?** El agente cruza a cada cliente en rojo con la hoja **Cobros**, pero quien **confirma** es servicio al cliente (Angel), revisando Cobros y GoHighLevel.
   - Si **debe dinero, primero se cobra**. Mientras deba, no se activa ni se trabaja.
2. **Si está al día** (pagó o se confirmó), en la **misma llamada** se resuelve lo que le falta para activarse: pagar o actualizar IdentityIQ, subir de plan, MyFreeScoreNow, documentos o un problema con IDIQ.
3. **Cuando ya no le falta nada**, Angel lo pasa de **rojo a amarillo** en la Dispute List y le manda a la disputer el **listado por WhatsApp**. El agente le arma ese listado, listo para copiar.

**Todo lo que está en rojo lo trabaja Angel**: pagos, IdentityIQ, documentos, cuentas nuevas o negativos nuevos, clientes en pausa y líneas sin motivo. **Lo único que va a Luis son los cancelados.**

## Clientes cancelados
- **Cómo se detectan:**
  - la línea de la Dispute List o la hoja Cobros dice "cancelado", o
  - Angel le dice al agente *"a Pedro le cancelamos el servicio"* (o que el cliente ya no quiere seguir).

  Cualquier línea que diga "cancelado" o "canceled" (por ejemplo *"IDIQ - SERVICES CANCELED"*) se le pregunta a Luis. Si resulta que solo era IdentityIQ cancelado, Luis responde "seguir" y se trabaja normal.
- **Qué pasa después:**
  - El cliente sale de la lista de llamadas. El agente le dice a Angel: *no lo llames, espera la decisión de Luis*.
  - El agente **le pregunta a Luis directamente** por mensaje directo en Discord (y lo etiqueta en el canal): *¿lo eliminamos de la Dispute List o lo seguimos trabajando?*
  - Luis responde *"eliminar a Pedro"* o *"seguir con Pedro"*, por mensaje directo o en el canal. Solo Luis puede tomar esa decisión: si Angel lo intenta, el agente no lo deja.
  - El agente le avisa a Angel en el canal:
    - **eliminar** → Angel lo saca de la Dispute List.
    - **seguir** → vuelve a la lista de llamadas (si debe, primero se cobra).
  - Si Luis no ha contestado, cada mañana le recuerda por mensaje directo quiénes siguen esperando.
- Para que el bot le pueda escribir a Luis, Luis debe tener activados los mensajes directos de miembros del servidor.

## Progreso
Cada reporte de la mañana empieza con **🔴 cuántos hay en rojo** y **✅ cuántos salieron del rojo en los últimos 7 días**, para ver si el rojo va bajando.

## Qué hace cada día (lunes a viernes)

**8:30 am (hora de Chicago): la lista de tareas del día (hasta 20 clientes)**
- Lee la Dispute List (quién está en rojo y por qué) y la hoja Cobros (quién debe y cuánto).
- Un mensaje corto que etiqueta a servicio al cliente, con los clientes agrupados por **por qué están en rojo** y qué hacer, una línea por cliente:
  - **💰 Primero cobrar**: cuánto debe.
  - **Activar**: IdentityIQ, upgrade, MyFreeScoreNow, documentos o un problema con IDIQ.
  - **📉 Cuenta nueva / negativo nuevo**: identificar lo nuevo, avisar al cliente y mandar el listado a la disputer.
  - **⏸️ En pausa** y **⚠️ sin motivo**: averiguar por qué y retomarlo.
- Cada cliente dice si sale **💚 al día**, **💰 debe $X** o **❔ confirmar que esté al día**.
- Orden de prioridad:
  1. Los que prometieron una fecha que ya llegó.
  2. **Todos los de IdentityIQ** (no han pagado o actualizado, upgrade, MyFreeScoreNow, problema con la cuenta), aunque primero haya que cobrarles. Empieza por los que llevan más días en rojo.
  3. Lo demás que se puede destrabar hoy (documentos, negativos nuevos…).
  4. Los que están en pausa o sin motivo.
- A estos clientes ya se les ha escrito: **la instrucción es llamarlos**. Si no contestan, se vuelve a llamar a otra hora y se deja mensaje de voz. El texto es solo un apoyo.
- Al final pone, solo con nombres, los que no contestan después de 3 intentos y los que están en verde o amarillo pero deben según Cobros.

**Durante el día:** Angel le va escribiendo lo que pasa con cada cliente. El agente lo guarda y no lo interrumpe.

**1:00 pm: la auditoría (una sola vez al día).** Vuelve a leer la Dispute List y la hoja Cobros, compara con lo que Angel anotó y le dice **solo lo que se le está pasando**:
- ⏳ clientes sin reporte
- 📵 los que no contestaron, para volver a llamarlos esa tarde
- 💰 los que pagaron pero falta activarlos
- 🟥 los que quedaron listos pero siguen en rojo en la Dispute List
- 📲 el listado de la disputer que todavía no ha mandado

Si no se le pasó nada, se lo dice en una línea.

## El listado para la disputer (lo decide Angel)
- Cuando un cliente queda listo, el agente lo agrega al listado. **Angel tiene la última palabra:**
  - *"Pedro no va en el listado"* → lo saca.
  - *"Vamos a someter a Ana y a Carlos"* → los agrega.
  - *"A María le salió una collection de Midland, esa NO se trabaja todavía"* → en el listado queda **⛔ NO trabajar por ahora: Midland**. Cuando sí se vaya a trabajar, Angel lo dice y queda en **✅ Trabajar**.
- *"Dame el listado"* → el texto listo para copiar a WhatsApp.
- *"Listado enviado"* → lo marca como mandado. Lo que no se haya mandado sigue apareciendo al día siguiente, para que no se pierda.

## Lo demás que hace

**Pasos con cada cliente en rojo:**
1. Llamarlo.
2. Si no contesta, escribirle por **WhatsApp** con un **mensaje súper corto** (dos frases).
3. En **GoHighLevel**: si el problema es la tarjeta o el pago de IdentityIQ (también upgrade o MyFreeScoreNow), mover la oportunidad a «Client IDIQ card Update». Cuando sube los documentos que faltaban, a «Ready to dispute». Lo demás va por round y el agente no lo toca (`GHL_STAGE` en `playbook.py`).
4. Contarle al agente cómo le fue.

**Refresh y resultados:**
- Cada mañana le dice a Angel a quién le toca refresh, para sacarle resultados y entregárselos.
- Angel le cuenta qué salió (*"a Pedro se le borraron 2 collections"*). El agente lo anota y le da el mensaje corto para el cliente.

**Seguimiento de la disputer:** después de *"listado enviado"*, el agente vigila la Dispute List:
- 🟢 avisa cuando la disputer los pone en **verde**;
- 📬 **al día siguiente**, si alguno todavía no salió en verde, se lo dice a Angel en la mañana para que se comunique con la disputer.

**Pagos (agente de emails):** otro agente, aparte, lee los emails de madrugada y anota cada pago en una hoja **Pagos** con estas columnas: `Fecha | Cliente | Monto | Método | Estado | Nota`.
- El reporte de la mañana dice quién pagó y por qué método (Zelle, Stripe, tarjeta…) y quién **no** pudo pagar, para llamarlo.
- El agente no marca a nadie como "al día" solo, porque un pago puede ser una cuota: Angel lo confirma.

**Resumen del viernes (3:00 pm), con la agenda para el lunes:** le llega a Luis por WhatsApp y también sale en el canal.
- **El resumen de la semana:**
  - cómo bajó el rojo
  - quiénes quedaron listos
  - los pagos
  - los resultados entregados
  - qué porcentaje de lo asignado reportó Angel
- **📋 "Para tu reunión del lunes con Angel":** los temas concretos para hablar con él. Por ejemplo:
  - si dejó muchos clientes sin reporte
  - quiénes no contestan
  - listos que no pasó a amarillo
  - mandados a la disputer que no salen en verde
  - cancelados por decidir
  - líneas sin motivo
  - clientes que deben y se siguen trabajando

También se puede pedir con `!semana`.

## Luis habla con el agente por WhatsApp
- Luis le escribe al número de WhatsApp del agente, por ejemplo:
  - *"¿Cómo va Angel hoy?"*
  - *"¿Qué pasó con María?"*
  - *"eliminar a Pedro"*
  - *"dile a Angel que hoy priorice los de IdentityIQ"*

  El agente le contesta ahí mismo.
- Lo que Luis pide pasarle a Angel, el agente se lo manda en el canal de Discord como **📣 Mensaje de Luis**.
- Al WhatsApp de Luis llegan las preguntas de cancelados, los recordatorios y el resumen del viernes.
- Solo acepta mensajes del número de Luis.

**Configurar WhatsApp (Twilio):**
1. Crea una cuenta en https://www.twilio.com. En la consola copia el **Account SID** y el **Auth Token**.
2. Para probar: **Messaging → Try it out → Send a WhatsApp message**.
   - Desde tu WhatsApp, manda el código "join …" al número sandbox de Twilio.
   - Ese número es `TWILIO_WHATSAPP_FROM`.
3. En Railway:
   - En **Settings → Networking → Generate Domain** del servicio, copia la dirección. Esa dirección es `PUBLIC_URL`.
4. En Twilio, en el sandbox, en **"When a message comes in"**, pon `PUBLIC_URL/whatsapp` (método POST).
5. Pon en Railway las variables `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM`, `LUIS_WHATSAPP` (tu número, con `whatsapp:+1…`) y `PUBLIC_URL`.
6. Para usarlo de forma permanente, Twilio pide registrar un número de WhatsApp Business. Ese registro toma unos días.

**Regla de WhatsApp:** el agente solo puede escribirte por su cuenta si tú le escribiste en las últimas 24 horas. Si un aviso no sale por WhatsApp, te llega por mensaje directo de Discord. Para que el resumen del viernes llegue siempre, escríbele algo al agente durante la semana (por ejemplo, "¿cómo va Angel?").

## Recordatorios a cualquier hora
- Luis o Angel le dicen al agente, por Discord o WhatsApp:
  - *"recuérdale a Angel en 30 minutos que llame a María"*
  - *"a las 3:30 dile a Angel que mande el listado"*
  - *"recuérdame mañana a las 9 revisar los cancelados"*

  El agente lo manda **solo** a esa hora, cualquier día, aunque nadie le escriba. A Angel le llega en el canal y a Luis por WhatsApp o por mensaje directo.
- *"¿qué recordatorios hay?"* y *"cancela el recordatorio 2"* también funcionan.

## El agente trabaja solo durante el día
- **Llamadas de seguimiento:** si Angel le dice *"María me dijo que la llame a las 3"*, el agente le escribe a las 3: *"Toca llamar a María ahora, como quedaron"*. Si un cliente **no contesta**, le recuerda volver a intentar unas 2 horas después, siempre que todavía esté en su horario.
- **Avance para Luis cada 2 horas** (11:00, 1:00 y 3:00, hora RD), por WhatsApp o mensaje directo. Trae:
  - cuántos clientes reportó Angel de los asignados
  - cuántos quedaron listos, pagaron, quedaron en fecha o no contestaron
  - su último reporte

  Si Angel todavía no ha reportado nada, el aviso lo dice.
- **Toque a Angel:** si lleva 2 horas sin contarle nada al agente, el agente le escribe una vez: *"¿Cómo vas? Tus próximos: …"*. Si Angel está activo, no le escribe.

## Notas de voz (opcional)
- Si pones la variable `OPENAI_API_KEY`, Angel y Luis le pueden mandar **audios** al agente, por Discord o por WhatsApp.
- El agente los pasa a texto, muestra *"🎙️ Escuché: …"* y los trata igual que un mensaje escrito.
- Sin esa llave, el agente avisa que todavía no puede escuchar audios.
- La llave se saca en https://platform.openai.com/api-keys. Hay que cargar un poco de crédito, y cada minuto de audio cuesta centavos.

## Cobros de todos los clientes
- Cada mañana, el reporte trae la hoja **Cobros** completa, no solo los clientes de la Dispute List:
  - a quién le toca pagar **hoy**
  - quién paga **esta semana**
  - los **atrasados**
- Le pueden preguntar: *"¿quién paga esta semana?"*, *"cobros atrasados"*, *"¿cuánto debe María?"*. El agente lee la hoja en ese momento.

## Para que Luis revise
Luis le puede preguntar en cualquier momento, por mensaje directo o en el canal: *"¿qué hizo Angel hoy?"* o *"¿qué se hizo el 1 de diciembre?"*. El agente le da cliente por cliente lo que se reportó, a qué hora y quién lo mandó a la disputer.

**En cualquier momento, Angel le escribe en el canal**
- *"guion de María"* → el guion de llamada ya personalizado: nombre, cuánto debe y desde cuándo está detenido.
- *"María pagó $200"* → la marca al día y le dice qué sigue en la misma llamada.
- *"Juan está al día"* → igual, para cuando Cobros no está actualizado.
- *"Carlos paga $300 el viernes"* → no lo vuelve a asignar hasta el viernes.
- *"Ana ya activó IdentityIQ"* / *"Pedro ya quedó listo"* → le dice que lo pase a amarillo y lo agrega al listado de la disputer. Si no se ha confirmado el pago, se lo advierte.
- *"Dame el listado para la disputer"* → el listado pendiente, listo para WhatsApp.
- *"A Pedro le cancelamos el servicio"* → lo saca de las llamadas y le pregunta a Luis qué hacer.
- *"Pedro no contestó"* → lo guarda (intento #2 mañana) y le da el mensaje de texto listo para mandar.

**Todos los guiones y mensajes** dejan claro, con respeto, que la reparación de crédito es un proceso y que, mientras el cliente se atrasa, su proceso se detiene y nosotros como compañía también.

**Lo que NO hace**
- No edita la Dispute List ni la hoja Cobros: solo las lee y le recuerda a Angel actualizarlas.
- No llama ni le escribe a los clientes.
- No decide las disputas.
- Nunca pide ni escribe números de tarjeta: los pagos van por el link o la factura de GoHighLevel.

## Reglas para el equipo
- **Toda línea en rojo lleva escrito el motivo**, por ejemplo "He must pay IDIQ" o "NOS DEBE".
- **Mantener la hoja Cobros al día** (Estado y Saldo). El agente se guía por ella.
- Para que el agente reconozca a cada cliente en Cobros, **usa el mismo nombre y apellido que en la Dispute List**. Con solo el primer nombre ("Rosmerys", "Duvernoy"), el agente pide confirmar.

## Cómo cambiar el entrenamiento
Todo está en `playbook.py`:
- `COBRO_SCRIPT`: el guion de cobro.
- `NEGATIVO_SCRIPT`: el guion de las cuentas nuevas y los negativos nuevos.
- `PASO_FINAL`: pasar a amarillo y mandar el listado a la disputer.
- `PAGO_IDIQ_SCRIPT`: el guion para activar IdentityIQ.
- Los mensajes de texto, las palabras que reconoce y a quién le toca cada caso.

---

## Instalación (una sola vez, unos 30 minutos)

### 1. Crear el bot en Discord
1. Entra a https://discord.com/developers/applications → **New Application** → ponle de nombre *Asistente de Disputas*.
2. En el menú izquierdo entra a **Bot**:
   - Dale a **Reset Token** y copia el token. Ese valor es `DISCORD_BOT_TOKEN`.
   - Activa **MESSAGE CONTENT INTENT** y guarda.
3. Entra a **OAuth2 → URL Generator**:
   - En *Scopes* marca **bot**.
   - En *Permissions* marca **View Channels, Send Messages, Embed Links, Read Message History y Mention Everyone**.
   - Abre el link que aparece abajo e invita el bot a tu servidor.
4. Crea un canal solo para esto (por ejemplo **#dispute-list**) y un rol **@servicio-al-cliente** para Angel.
5. Saca los IDs:
   - Ve a Ajustes de usuario → Avanzado → activa **Modo desarrollador**.
   - Clic derecho en el canal → Copiar ID. Ese valor es `DISCORD_CHANNEL_ID`.
   - Clic derecho en el rol → Copiar ID. Ese valor es `CS_ROLE_ID`.
   - Clic derecho en tu nombre → Copiar ID. Ese valor es `LUIS_USER_ID`.

### 2. Permiso de lectura en Google (Dispute List + Cobros)
1. Entra a https://console.cloud.google.com → crea un proyecto llamado *lm-sterling-agente*.
2. Habilita **Google Docs API** y **Google Sheets API**.
3. Ve a **IAM y administración → Cuentas de servicio → Crear**. Ponle *dispute-agent*; no hace falta asignarle roles.
4. Abre la cuenta → **Claves → Agregar clave → JSON**. Se descarga un archivo. **Es una llave: no la compartas ni la subas a GitHub.**
5. Copia el email de la cuenta (termina en `...iam.gserviceaccount.com`) y compártele, con permiso de **Lector**:
   - el documento **DISPUTE LIST**
   - la hoja **Sales** (la que tiene la pestaña Cobros)

### 3. API key de la IA (Anthropic)
1. Entra a https://console.anthropic.com → **API Keys → Create Key**. Ese valor es `ANTHROPIC_API_KEY`.
2. En **Billing**, carga crédito y pon un **límite de gasto mensual**.

### 4. Subirlo a Railway
1. Crea un repositorio **privado** nuevo en GitHub (por ejemplo `dispute-agent`) y sube estos archivos.
2. En Railway, entra a tu proyecto → **New → GitHub Repo** → elige `dispute-agent`.
3. En **Variables**, pega las de `.env.example` con tus valores. En `GOOGLE_SERVICE_ACCOUNT_JSON` va **todo** el contenido del archivo `.json`.
4. En **Settings → Volumes**, agrega un volumen montado en `/data`.
5. Haz Deploy. En el canal escribe `!reporte` para probarlo.

## Variables que puedes ajustar
| Variable | Para qué | Valor actual |
|---|---|---|
| `REPORT_TIMES` | 1ª hora: lista del día · horas del medio: auditoría · última: cierre del día | `08:30,13:00,15:00` |
| `DAILY_CALLS` | Cuántos clientes asigna por día (`0` = todos) | `20` |
| `FOCUS_CATEGORIES` | Solo trabajar ciertos casos (ej. `cobro,pago_idiq`). Vacío = todos | vacío |
| `SHOW_OTHERS` | Mostrar los clientes en verde o amarillo que deben | `true` |
| `COBROS_SHEET_ID` / `COBROS_TAB` | La hoja y la pestaña de cobros | Sales / `Cobros` |
| `IDIQ_SIGNUP_LINK` | Tu link para crear la cuenta de IdentityIQ (sale en el guion) | vacío |
| `WORKDAYS` | Días de trabajo (0 = lunes) | `0,1,2,3,4` |
| `RESPOND_TO_ALL` | `true`: responde todo en el canal. `false`: solo si lo mencionan | `true` |

## Privacidad
- El agente solo lee la Dispute List y la hoja Cobros (nombre, estado, saldo y notas), más lo que el equipo le escribe en el canal.
- Para conversar, ese texto pasa por la IA de Anthropic.
- No pide ni guarda datos de tarjetas, SSN ni contraseñas.
- Las llaves viven en las variables de Railway, nunca en el código.

## Archivos
- `agent.py`: el bot de Discord y el horario.
- `doc_reader.py`: lee la Dispute List y sus colores.
- `cobros.py`: lee la hoja Cobros y la cruza con cada cliente.
- `triage.py`: **la regla**: primero cobrar, después activar.
- `playbook.py`: **el entrenamiento** (guiones, mensajes, motivos).
- `report.py`: los reportes (mañana, auditoría, semanal).
- `pagos.py`: lee los pagos que anota el agente de emails.
- `whatsapp.py`: el WhatsApp de Luis (Twilio).
- `brain.py`: la IA (conversa y entiende notas nuevas).
- `store.py`: la memoria (SQLite en `/data`).
- `tests/`: pruebas con nombres inventados (`python tests/test_agent.py`).
