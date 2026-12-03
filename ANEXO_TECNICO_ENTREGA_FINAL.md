# Anexo Tecnico y Guia de Demostracion — Entrega Final (Producto 3)

**Proyecto:** Sistema Inteligente de Gestion Eficiente de Estacionamientos (SIGE) — Edificio Residencial Puerto Montt  
**Asignatura:** Hito Evaluativo Integrativo (HEI ICIF 2026)  
**Integrantes:** Claudio Gonzalez, Sebastian Aro, Martin Diaz, Matias Soto  
**Docente:** Manuel Reveco  

---

## 1. Arquitectura y Mejoras respecto de las Entregas Anteriores

| Dimension | Hito 1 (Diseno Conceptual) | Hito 2 (Prototipo Base) | Entrega Final (Producto 3 Integrado) |
| :--- | :--- | :--- | :--- |
| **Control de Acceso y Roles** | Definicion teorica de actores | Pestanas abiertas sin login | **Autenticacion obligatoria con usuario y contrasena (`data/usuarios.csv`)** separando vistas de `CLIENTE`, `PROPIETARIO`, `PORTERIA` y `ADMIN`, con registro en el inicio. |
| **Validacion Temporal de Reservas** | Regla de no superposicion (`RN02`) | Solo validaba `hora_fin > hora_inicio` | **Validacion en tiempo real (zona horaria Chile `America/Santiago`)**: bloquea con mensaje de error fechas pasadas y horas imposibles/pasadas (ej. ingresar `20:15` cuando son las `21:15`). |
| **Tickets y Acceso QR** | Propuesta de QR en porteria | Patron SVG decorativo simulado | **Codigo QR Real estandar ISO/IEC 18004 (Reed-Solomon)** descargable como Ticket PNG y **escaneable opticamente** desde el usuario `PORTERIA` mediante camara web o subida de imagen (`cv2.QRCodeDetector`). |
| **Datos e Historial** | 720 observaciones empiricas (`dataset_historico_hito1.csv`) | 4 reservas semilla estaticas | **Historial ficticio completo (~165 a ~245 reservas en 20 dias habiles)** etiquetado con `origen_dato = FICTICIO_SIMULADO`, separado de `OPERACION_VIVO` y de `dataset_historico_hito1.csv`, con **carga dinamica de otros CSV ficticios** desde el Dashboard. |
| **Gestion Estrategica** | Calculo estatico en planilla | Metricas puntuales de estado | **Dashboard Operacional y Economico Dinamico** con 5 KPIs formales, 3 graficos interactivos Altair, filtros multicriterio y modulo de **Prueba Antes / Despues** con interpretacion automatica. |

---

## 2. Especificacion Tecnica de los Cinco (5) KPIs del Dashboard

1. **KPI 1 — Utilizacion de Capacidad Ofrecida (`%`)**
   * **Formula:** $\text{Utilizacion} = \frac{\sum (\text{minutos\_reales\_usados} + \text{minutos\_sobreestadia})}{D_{\text{habiles}} \times \sum_{e \in S} \text{minutos\_ofrecidos\_dia}(e, \theta)} \times 100$
   * **Denominador y Periodo:** Total de minutos habilitados bajo el umbral $\theta$ activo por los lotes confirmados ($S$) multiplicado por los dias habiles ($D_{\text{habiles}}$) dentro del rango de fechas filtrado.
   * **Fuente:** `data/reservas.csv`, `data/estacionamientos.csv` y `data/dataset_historico_hito1.csv`.

2. **KPI 2 — Ingresos Operacionales Ley N 20.967 (`CLP $`)**
   * **Formula:** $\text{Ingresos} = \sum (\text{minutos\_reales\_usados} \times \$25 + \text{minutos\_sobreestadia} \times \$125)$
   * **Denominador y Periodo:** Suma monetaria sobre todas las reservas validas (no canceladas) del periodo filtrado, distribuida en **60% Propietario**, **30% Administracion/Comunidad**, **5% Guardia** y **5% Operacion**.
   * **Fuente:** `data/reservas.csv`.

3. **KPI 3 — Duracion Promedio de Estadias Efectivas (`min/estadia`)**
   * **Formula:** $\overline{D} = \frac{\sum (\text{minutos\_reales\_usados} + \text{minutos\_sobreestadia})}{N_{\text{utilizadas}}}$
   * **Denominador y Periodo:** $N_{\text{utilizadas}}$ corresponde exclusivamente a las reservas con uso efectivo (`FINALIZADA`, `EN_CURSO`, `SOBREESTADIA`) en el periodo, excluyendo cancelaciones sin ingreso.
   * **Fuente:** `data/reservas.csv`.

4. **KPI 4 — Tasa de Cancelacion (`%`)**
   * **Formula:** $\text{Tasa Cancelacion} = \frac{N_{\text{canceladas}}}{N_{\text{reservas totales}}} \times 100$
   * **Denominador y Periodo:** Total de reservas creadas en el periodo filtrado (incluyendo cancelaciones voluntarias del cliente y cancelaciones forzadas por prioridad del propietario sin cupo de recambio).
   * **Fuente:** `data/reservas.csv` y `data/historial_eventos.csv`.

5. **KPI 5 — Frecuencia de Contingencias Operativas (`%`)**
   * **Formula:** $\text{Frecuencia Contingencias} = \frac{N_{\text{reservas con reasignacion, sobreestadia o compensacion}}}{N_{\text{reservas totales}}} \times 100$
   * **Denominador y Periodo:** Total de reservas creadas en el periodo filtrado. Permite auditar cuantas contingencias fueron resueltas sin friccion gracias a la **Cola de Recambio**.
   * **Fuente:** `data/reservas.csv` y `data/historial_eventos.csv`.

---

## 3. Instrucciones de Ejecucion, Dependencias y Estructura de Datos

### Dependencias (`requirements.txt`)
* `streamlit>=1.38.0`, `pandas>=2.0.0`, `altair>=5.0.0`, `Pillow>=10.0.0`, `opencv-python-headless>=4.8.0`, `qrcode>=7.4.2`, `tzdata>=2024.1`, `gspread>=6.0.0`, `google-auth>=2.28.0`.

### Ejecucion Local
```bash
pip install -r requirements.txt
streamlit run app.py
```
*(En Windows tambien se puede ejecutar directamente con doble clic sobre `iniciar.bat`).*

### Archivos de Datos (`data/` — Producto C)
* `dataset_historico_hito1.csv`: **Observaciones originales** del Hito 1 (720 registros empiricos, 50 estacionamientos `E01`–`E50`).
* `probabilidades_bloques.csv`: Archivo de analisis con probabilidades por bloque y curva polinomial de grado 4.
* `usuarios.csv`: Cuentas y contrasenas hasheadas (`SHA-256`) por rol (`CLIENTE`, `PROPIETARIO`, `PORTERIA`, `ADMIN`).
* `estacionamientos.csv`: Estado operativo de los 50 estacionamientos, margen 30/60 min, cola de recambio e ingresos acumulados.
* `reservas.csv` e `historial_eventos.csv`: Registros operacionales con columna `origen_dato` (`FICTICIO_SIMULADO`, `FICTICIO_CARGADO_CSV` u `OPERACION_VIVO`).
* `historiales_ficticios/historial_ficticio_base.csv`, `historial_ficticio_alta_demanda.csv` y `historial_ficticio_conservador.csv`: Tres conjuntos de historial ficticio listos para cargar y probar en vivo desde el Dashboard.

---

## 4. Limitaciones Reconocidas del Prototipo
1. **Persistencia en CSV / Google Sheets frente a concurrencia alta:** El almacenamiento en CSV local + sincronizacion con Google Sheets es ideal y auditable para un edificio de 50 lotes, pero ante cientos de transacciones simultaneas por segundo requeriria migrar a un motor transaccional ACID (ej. PostgreSQL) para evitar condiciones de carrera.
2. **Estimacion probabilistica estatica por bloque:** Las probabilidades historicas provienen de 4 semanas observadas en agosto; en produccion real deberian recalcularse con ventana movil estacional (invierno vs. verano en Puerto Montt).
3. **Integracion de hardware fisico:** El lector QR valida opticamente tickets reales mediante camara/imagen, pero aun no acciona un rele fisico de barrera vehicular ni pasarela bancaria real (Webpay).

---

## 5. Guion Sugerido de Demostracion Funcional (20 Minutos — 4 Integrantes)

1. **Integrante 1 (5 min — Contexto, Cuentas y Reserva con Validacion + Ticket QR Real):**
   * Mostrar inicio de sesion y crear una cuenta nueva de `CLIENTE` en vivo (verificar que queda guardada en `usuarios.csv`).
   * Intentar reservar hoy en una **hora pasada** (ej. una hora anterior al reloj actual) para demostrar el mensaje de error de validacion temporal.
   * Crear una reserva valida, mostrar el **Ticket PNG con QR Real** generado y descargarlo.
2. **Integrante 2 (5 min — Porteria con Escaneo Optico QR y Contingencia del Propietario):**
   * Ingresar con cuenta `porteria` (`porteria123`), subir o mostrar a camara el `Ticket_RES-XXXX.png` recien descargado y ejecutar el **Check-in QR real**.
   * Ingresar con el usuario `PROPIETARIO` del lote asignado y activar **«Llegue antes»**: demostrar como la reserva se reasigna automaticamente a un **Estacionamiento de Recambio** respetando `RN01`.
3. **Integrante 3 (5 min — Administracion y Dashboard Dinamico Producto 3):**
   * Ingresar con `admin` (`admin123`), abrir **Dashboard Dinamico (Entrega 3)**, explicar el objetivo, la separacion entre datos originales Hito 1 vs. `FICTICIO_SIMULADO` vs. `OPERACION_VIVO`, los **5 KPIs** (formulas y denominadores) y los **3 graficos interactivos** aplicando filtros por fecha y origen.
4. **Integrante 4 (5 min — Prueba Antes/Despues, Carga de Otro Historial CSV y Cierre Critico):**
   * En la pestana **Prueba Antes / Despues**, presionar *«1. Capturar Valores Iniciales (ANTES)»*, ejecutar una liquidacion con sobreestadia $\times 5$ o ajuste de $\theta$, y analizar la tabla automatica **ANTES vs. DESPUES** junto con su utilidad para decidir.
   * En **Cargar o Cambiar Historial Ficticio**, subir `historial_ficticio_alta_demanda.csv` y mostrar la actualizacion instantanea de KPIs y graficos, cerrando con las limitaciones reconocidas.
