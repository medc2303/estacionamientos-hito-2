# SIGE — Sistema Inteligente de Gestion Eficiente de Estacionamientos (Entrega Final)

[![Open in Streamlit](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://medc2303-estacionamientos-hito-2-app-lxg4yv.streamlit.app/)

Sistema integral en **Python + Streamlit** correspondiente a la **Entrega Final (Producto 3: Dashboard Dinamico + Prototipo Operacional)** del Hito Evaluativo Integrativo (*Gestion Eficiente de Estacionamientos en Edificio Residencial de Puerto Montt*).

* **Integrantes:** Claudio Gonzalez, Sebastian Aro, Martin Diaz, Matias Soto
* **Docente:** Manuel Reveco

---

## Novedades de la Entrega Final (Producto 3)

1. **Autenticacion y Cuentas por Rol en CSV (`data/usuarios.csv`):**
   * Inicio de sesion obligatorio y formulario de creacion de cuentas al inicio.
   * Separacion completa de funcionalidades segun el usuario autenticado: **`CLIENTE`**, **`PROPIETARIO`**, **`PORTERIA`** y **`ADMIN`**.
2. **Validacion Estricta de Fechas y Horas Imposibles:**
   * Verifica la hora real de Chile (`America/Santiago`) e impide con mensajes claros de error crear reservas en fechas pasadas o en horas que ya transcurrieron dentro del dia actual (ej. intentar reservar a las `20:15` siendo las `21:15`).
3. **Tickets de Ingreso con Codigo QR Real (ISO/IEC 18004) y Escaneo Optico en Porteria:**
   * Cada reserva genera un Ticket PNG descargable con un codigo QR estandar Reed-Solomon real.
   * Desde la cuenta **`PORTERIA`** (`porteria` / `porteria123`), el guardia escanea el ticket mediante camara web o archivo de imagen (`cv2.QRCodeDetector`) para ejecutar **Check-in** y **Check-out** con cobro exacto por minuto (Ley N 20.967).
4. **Dashboard Operacional y Economico Dinamico (`core/dashboard.py`):**
   * **5 KPIs formales** (Utilizacion de capacidad ofrecida, Ingresos Ley 20.967, Duracion promedio de estadias, Tasa de cancelacion y Frecuencia de contingencias) con formula, unidad, numerador, denominador y fuente.
   * **3 graficos interactivos Altair** y filtros por periodo, origen del dato (`FICTICIO_*` vs `OPERACION_VIVO`), perfil de propietario y estado.
   * **Modulo de Prueba Antes / Despues** en tiempo real con interpretacion ejecutiva automatica.
   * **Carga en caliente de otros Historiales Ficticios en CSV** (incluye 3 escenarios listos en `data/historiales_ficticios/`).

---

## Cuentas Predeterminadas para Pruebas (`data/usuarios.csv`)

| Rol | Usuario | Contrasena | Proposito |
| :--- | :--- | :--- | :--- |
| **ADMIN** | `admin` | `admin123` | Dashboard Dinamico Entrega 3, Mapa 50 lotes, Reasignacion, Sobreestadia, Theta y CSV |
| **PORTERIA** | `porteria` | `porteria123` | Escaneo optico real de Tickets QR (Camara o Imagen PNG) para Check-in / Check-out |
| **CLIENTE** | `cliente_demo` | `cli123` | Reservas con validacion horaria, descarga de Ticket QR PNG y cancelacion/liberacion |
| **PROPIETARIO** | `sebastian_e02` | `prop123` | Gestion exclusiva de `E02` (Liberar/Bloquear, Emergencia «Llegue antes», Semana mixta) |
| **PROPIETARIO** | `claudio_e01` / `martin_e03` / `matias_e04` | `prop123` | Cuentas individuales de propietarios para demostracion grupal |

---

## Ejecucion Local

```bash
pip install -r requirements.txt
streamlit run app.py
```

Para revisar los detalles metodologicos, formulas, denominadores, limitaciones y el guion de 20 minutos para la presentacion, consulta [ANEXO_TECNICO_ENTREGA_FINAL.md](./ANEXO_TECNICO_ENTREGA_FINAL.md).
