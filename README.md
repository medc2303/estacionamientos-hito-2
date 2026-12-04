# SIGE — Sistema Inteligente de Gestion Eficiente de Estacionamientos

[![Open in Streamlit](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://medc2303-estacionamientos-hito-2-app-lxg4yv.streamlit.app/)

Sistema web en **Python + Streamlit** para la gestion operacional, control de acceso mediante Tickets QR reales y monitoreo economico de estacionamientos residenciales.

* **Integrantes:** Claudio Gonzalez, Sebastian Aro, Martin Diaz, Matias Soto
* **Docente:** Manuel Reveco

---

## Modulos Principales

1. **Autenticacion y Seguridad por Rol (`data/usuarios.csv`):**
   * Registro publico exclusivo para `CLIENTE`; creacion de cuentas internas (`PROPIETARIO`, `PORTERIA`, `ADMIN`) restringida a `ADMIN`.
2. **Validacion Temporal y Control QR ISO/IEC 18004:**
   * Validacion en zona horaria `America/Santiago` que impide reservar o bloquear en fechas/horas pasadas.
   * Emision de Ticket PNG con Codigo QR real y lectura optica en `PORTERIA` (`cv2.QRCodeDetector`), permitiendo Check-in unicamente en la fecha reservada.
3. **Dashboard Operacional y Economico (`core/dashboard.py`):**
   * 5 KPIs, 3 graficos dinamicos Altair, filtros multicriterio, comparacion Antes/Despues y carga de otros historiales ficticios en CSV.

---

## Ejecucion Local

```bash
pip install -r requirements.txt
streamlit run app.py
```

Detalles tecnicos adicionales en [ANEXO_TECNICO_ENTREGA_FINAL.md](./ANEXO_TECNICO_ENTREGA_FINAL.md).
