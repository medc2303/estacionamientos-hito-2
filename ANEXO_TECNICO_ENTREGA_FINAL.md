# Anexo Tecnico de Sistema — SIGE

**Proyecto:** Sistema Inteligente de Gestion Eficiente de Estacionamientos (SIGE)  
**Integrantes:** Claudio Gonzalez, Sebastian Aro, Martin Diaz, Matias Soto  
**Docente:** Manuel Reveco  

---

## 1. Dependencias y Ejecucion

### Dependencias (`requirements.txt`)
* `streamlit>=1.38.0`
* `pandas>=2.0.0`
* `altair>=5.0.0`
* `Pillow>=10.0.0`
* `opencv-python-headless>=4.8.0`
* `qrcode>=7.4.2`
* `tzdata>=2024.1`
* `gspread>=6.0.0`
* `google-auth>=2.28.0`

### Instrucciones de Ejecucion Local
```bash
pip install -r requirements.txt
streamlit run app.py
```

---

## 2. Estructura del Proyecto y Archivos de Datos

* `app.py`: Interfaz principal con control de sesion y separacion por roles (`CLIENTE`, `PROPIETARIO`, `PORTERIA`, `ADMIN`).
* `core/models.py`: Entidades de dominio (`Usuario`, `Estacionamiento`, `Reserva`, `EventoHistorial`).
* `core/auth.py`: Autenticacion con hash `SHA-256` y gestion de cuentas sobre `data/usuarios.csv`.
* `core/qr_utils.py`: Codificador QR estandar ISO/IEC 18004 (Reed-Solomon), generacion de Tickets PNG y decodificacion optica con `cv2.QRCodeDetector`.
* `core/engine.py`: Reglas de negocio, validacion horaria/fechas (`America/Santiago`), validacion de ingreso QR en la fecha reservada y cola de recambio.
* `core/dashboard.py`: Calculo de los 5 KPIs, filtros y 3 graficos dinamicos en Altair.
* `core/history_generator.py`: Generador y validador de historiales ficticios en CSV.
* `data/dataset_historico_hito1.csv`: Observaciones empiricas originales (720 registros, 50 estacionamientos `E01`–`E50`).
* `data/probabilidades_bloques.csv`: Probabilidades por bloque de 30 min y curva polinomial de grado 4.
* `data/estacionamientos.csv`, `data/reservas.csv`, `data/historial_eventos.csv`, `data/usuarios.csv`, `data/config_sistema.csv`: Tablas operacionales activas.
* `data/historiales_ficticios/*.csv`: Conjuntos adicionales de historial ficticio para carga externa.

---

## 3. Definicion Tecnica de los 5 KPIs

1. **Utilizacion de Capacidad Ofrecida (`%`):** `(Minutos Reales Ocupados / Minutos Totales Ofrecidos segun theta en el periodo) * 100`.
2. **Ingresos Operacionales Ley N 20.967 (`CLP $`):** `Suma(Minutos Base * $25 + Minutos Sobreestadia * $125)`, repartido en 60% propietario, 30% comunidad, 5% guardia y 5% operacion.
3. **Duracion Promedio de Estadias (`min`):** `Suma(Minutos Base + Minutos Sobreestadia) / N_Reservas_Efectivamente_Utilizadas`.
4. **Tasa de Cancelacion (`%`):** `(N_Reservas_Canceladas / N_Reservas_Totales_Creadas) * 100`.
5. **Frecuencia de Contingencias (`%`):** `(N_Reservas_Con_Reasignacion_Sobreestadia_o_Compensacion / N_Reservas_Totales_Creadas) * 100`.
