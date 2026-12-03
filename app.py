"""
Aplicacion Web SIGE — Sistema Inteligente de Gestion de Estacionamientos (Entrega Final - Hito 3)
Integra:
- Autenticacion obligatoria por cuenta y contrasena almacenada en data/usuarios.csv.
- Separacion estricta de vistas por rol: CLIENTE, PROPIETARIO, PORTERIA y ADMIN.
- Validacion horaria en tiempo real (zona horaria Chile) que bloquea fechas y horas pasadas/imposibles.
- Generacion de Ticket PNG con Codigo QR Real (ISO/IEC 18004) y escaneo optico real en Porteria (OpenCV).
- Producto 3: Dashboard Operacional y Economico Dinamico (5 KPIs, 3 graficos, filtros, prueba Antes/Despues y carga de otros historiales ficticios en CSV).
"""

from __future__ import annotations
from datetime import timedelta
import os
import pandas as pd
import streamlit as st

from core.auth import ROLES_VALIDOS
from core.dashboard import renderizar_dashboard_entrega3
from core.engine import (
    MotorSIGE,
    BLOQUES_30_MIN,
    hora_a_minutos,
)
from core.models import Usuario
from core.qr_utils import (
    generar_ticket_ingreso_png,
    decodificar_qr_desde_bytes,
)
from core.seed_data import obtener_ahora_chile

st.set_page_config(
    page_title="SIGE - Entrega Final (Dashboard y Gestion QR)",
    layout="wide",
)

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

HORAS_15_MIN = [
    f"{h:02d}:{m:02d}"
    for h in range(6, 24)
    for m in (0, 15, 30, 45)
    if not (h == 23 and m == 45)
]


def obtener_motor() -> MotorSIGE:
    if "motor_sige" not in st.session_state:
        st.session_state["motor_sige"] = MotorSIGE(DATA_DIR)
    return st.session_state["motor_sige"]


def renderizar_panel_porteria_qr(motor: MotorSIGE, prefijo_key: str = "port") -> None:
    """Interfaz del usuario de Porteria para escanear opticamente Tickets QR reales."""
    sub_p1, sub_p2, sub_p3 = st.tabs([
        "Escanear Ticket QR (Archivo de Imagen)",
        "Escanear Ticket QR (Camara en Vivo)",
        "Reservas Activas y Lector Manual",
    ])

    def _procesar_imagen_escaneada(img_bytes: bytes, fuente_key: str) -> None:
        ok_qr, payload_leido, res_id_extraido = decodificar_qr_desde_bytes(img_bytes)
        if not ok_qr:
            st.error(payload_leido)
            return

        st.success(f"Codigo QR decodificado exitosamente: `{payload_leido}`")
        res = motor.obtener_reserva(payload_leido) or motor.obtener_reserva(res_id_extraido)
        if not res:
            st.error(f"El codigo escaneado ('{res_id_extraido}') no corresponde a ninguna reserva en reservas.csv.")
            return

        c_det1, c_det2, c_det3, c_det4 = st.columns(4)
        c_det1.metric("Reserva", res.id_reserva)
        c_det2.metric("Estacionamiento", res.id_estacionamiento)
        c_det3.metric("Patente", res.patente)
        c_det4.metric("Estado Actual", res.estado)

        st.write(
            f"Cliente: **{res.cliente}** | Propietario: **{res.propietario}** | "
            f"Fecha: **{res.fecha}** | Horario reservado: **{res.hora_inicio} - {res.hora_fin}** ({res.duracion_reservada_min} min)"
        )
        if res.estacionamiento_original:
            st.info(
                f"Aviso de Contingencia: Esta reserva fue reasignada desde {res.estacionamiento_original} "
                f"al estacionamiento de recambio {res.id_estacionamiento}."
            )

        b_in, b_out = st.columns(2)
        with b_in:
            if st.button(
                f"Autorizar Check-in (Entrada a {res.id_estacionamiento})",
                type="primary",
                use_container_width=True,
                key=f"{prefijo_key}_in_{fuente_key}_{res.id_reserva}",
            ):
                ok_op, msg_op = motor.cliente_procesar_qr_porteria(res.codigo_qr, accion="CHECK_IN")
                if ok_op:
                    st.success(msg_op)
                else:
                    st.warning(msg_op)

        with b_out:
            min_estadia = st.number_input(
                "Minutos reales de estadia (Ley 20.967)",
                min_value=1,
                max_value=600,
                value=int(res.duracion_reservada_min + res.minutos_sobreestadia),
                step=5,
                key=f"{prefijo_key}_min_{fuente_key}_{res.id_reserva}",
            )
            if st.button(
                "Registrar Check-out y Liquidar Cobro",
                use_container_width=True,
                key=f"{prefijo_key}_out_{fuente_key}_{res.id_reserva}",
            ):
                ok_op, msg_op = motor.cliente_procesar_qr_porteria(
                    res.codigo_qr, accion="CHECK_OUT", minutos_reales=int(min_estadia)
                )
                if ok_op:
                    st.success(msg_op)
                else:
                    st.warning(msg_op)

    with sub_p1:
        archivo_qr = st.file_uploader(
            "Sube la imagen PNG/JPG del Ticket de Ingreso descargado por el cliente",
            type=["png", "jpg", "jpeg"],
            key=f"{prefijo_key}_file_qr",
        )
        if archivo_qr is not None:
            bytes_img = archivo_qr.getvalue()
            col_vista, col_datos = st.columns([1, 2])
            with col_vista:
                st.image(bytes_img, caption="Ticket recibido en Porteria", width=260)
            with col_datos:
                _procesar_imagen_escaneada(bytes_img, "upload")

    with sub_p2:
        activar_cam = st.checkbox("Activar camara web para escanear QR", value=False, key=f"{prefijo_key}_chk_cam")
        if activar_cam:
            foto_cam = st.camera_input("Acerca el Ticket QR del telefono o impreso a la camara", key=f"{prefijo_key}_cam")
            if foto_cam is not None:
                _procesar_imagen_escaneada(foto_cam.getvalue(), "cam")

    with sub_p3:
        res_porteria = [
            r for r in reversed(motor.reservas)
            if r.estado in ("CONFIRMADA", "EN_CURSO", "SOBREESTADIA")
        ]
        if res_porteria:
            df_port = pd.DataFrame([
                {
                    "Reserva": r.id_reserva,
                    "Lote": r.id_estacionamiento,
                    "Cliente": r.cliente,
                    "Patente": r.patente,
                    "Fecha": r.fecha,
                    "Horario": f"{r.hora_inicio}-{r.hora_fin}",
                    "Estado": r.estado,
                    "Payload QR": r.codigo_qr,
                }
                for r in res_porteria
            ])
            st.dataframe(df_port, use_container_width=True, hide_index=True)
        else:
            st.write("No hay reservas pendientes de ingreso o en curso en este momento.")

        st.divider()
        cod_manual = st.text_input(
            "Ingreso por lector laser USB o codigo de reserva (ej. RES-1001 o payload SIGE|...)",
            key=f"{prefijo_key}_txt_manual",
        )
        if cod_manual.strip():
            res_m = motor.obtener_reserva(cod_manual.strip())
            if res_m:
                st.write(
                    f"Reserva encontrada: **{res_m.id_reserva}** | Lote **{res_m.id_estacionamiento}** | "
                    f"Cliente **{res_m.cliente}** ({res_m.patente}) | Estado **{res_m.estado}**"
                )
                m_c1, m_c2 = st.columns(2)
                with m_c1:
                    if st.button("Ejecutar Check-in", key=f"{prefijo_key}_man_in"):
                        ok_m, msg_m = motor.cliente_procesar_qr_porteria(res_m.codigo_qr, accion="CHECK_IN")
                        if ok_m:
                            st.success(msg_m)
                        else:
                            st.warning(msg_m)
                with m_c2:
                    min_m = st.number_input(
                        "Minutos reales usados",
                        min_value=1,
                        max_value=600,
                        value=int(res_m.duracion_reservada_min),
                        step=5,
                        key=f"{prefijo_key}_man_min",
                    )
                    if st.button("Ejecutar Check-out", key=f"{prefijo_key}_man_out"):
                        ok_m, msg_m = motor.cliente_procesar_qr_porteria(
                            res_m.codigo_qr, accion="CHECK_OUT", minutos_reales=int(min_m)
                        )
                        if ok_m:
                            st.success(msg_m)
                        else:
                            st.warning(msg_m)
            else:
                st.error("Codigo no encontrado en reservas.csv.")


# =============================================================================
# INICIALIZACION DEL MOTOR Y CONTROL DE SESION DE USUARIO
# =============================================================================
motor = obtener_motor()
ahora_chile = obtener_ahora_chile()

if "usuario_activo" not in st.session_state:
    st.session_state["usuario_activo"] = None

usuario_actual: Usuario | None = st.session_state["usuario_activo"]

# =============================================================================
# PANTALLA DE ACCESO: LOGIN Y CREACION DE CUENTAS (ALMACENADAS EN usuarios.csv)
# =============================================================================
if usuario_actual is None:
    st.title("Sistema de Gestion Eficiente de Estacionamientos (SIGE)")
    st.write(f"Hora actual del sistema (Chile): **{ahora_chile.strftime('%Y-%m-%d %H:%M')}**")

    tab_login, tab_registro = st.tabs([
        "Iniciar Sesion",
        "Registro de Nuevo Cliente",
    ])

    with tab_login:
        col_l1, col_l2 = st.columns([1, 1.2])
        with col_l1:
            with st.form("form_login"):
                in_user = st.text_input("Usuario")
                in_pass = st.text_input("Contrasena", type="password")
                enviado = st.form_submit_button("Ingresar al Sistema", type="primary", use_container_width=True)
                if enviado:
                    ok_auth, msg_auth, usr_obj = motor.autenticar_usuario(in_user, in_pass)
                    if ok_auth and usr_obj:
                        st.session_state["usuario_activo"] = usr_obj
                        st.rerun()
                    else:
                        st.error(msg_auth)

        with col_l2:
            with st.expander("Cuentas iniciales registradas en data/usuarios.csv (para pruebas y presentacion)", expanded=True):
                df_cuentas_demo = pd.DataFrame([
                    {"Rol": "ADMIN", "Usuario": "admin", "Contrasena": "admin123", "Detalle": "Dashboard Entrega 3, Mapa y Gestion Total"},
                    {"Rol": "PORTERIA", "Usuario": "porteria", "Contrasena": "porteria123", "Detalle": "Escaneo Optico de Ticket QR (Check-in / Check-out)"},
                    {"Rol": "CLIENTE", "Usuario": "cliente_demo", "Contrasena": "cli123", "Detalle": "Carolina Mansilla (Patente BCDF-91)"},
                    {"Rol": "CLIENTE", "Usuario": "jorge_santana", "Contrasena": "cli123", "Detalle": "Jorge Santana (Patente GHTR-19)"},
                    {"Rol": "PROPIETARIO", "Usuario": "claudio_e01", "Contrasena": "prop123", "Detalle": "Claudio Gonzalez (Estacionamiento E01)"},
                    {"Rol": "PROPIETARIO", "Usuario": "sebastian_e02", "Contrasena": "prop123", "Detalle": "Sebastian Aro (Estacionamiento E02)"},
                    {"Rol": "PROPIETARIO", "Usuario": "martin_e03", "Contrasena": "prop123", "Detalle": "Martin Diaz (Estacionamiento E03)"},
                    {"Rol": "PROPIETARIO", "Usuario": "matias_e04", "Contrasena": "prop123", "Detalle": "Matias Soto (Estacionamiento E04)"},
                ])
                st.dataframe(df_cuentas_demo, use_container_width=True, hide_index=True)

    with tab_registro:
        st.caption(
            "Por seguridad del edificio, el registro publico inicial esta habilitado exclusivamente para cuentas de CLIENTE. "
            "Las cuentas de PROPIETARIO, PORTERIA y ADMIN son creadas unicamente por la Administracion."
        )
        r_col1, r_col2 = st.columns(2)
        with r_col1:
            reg_nombre = st.text_input("Nombre Completo del Cliente", key="reg_nom")
            reg_user = st.text_input("Nombre de Usuario (sin espacios)", key="reg_usr")
        with r_col2:
            reg_pass = st.text_input("Contrasena (minimo 4 caracteres)", type="password", key="reg_pwd")
            reg_patente = st.text_input("Patente del Vehiculo (ej. ABCD-12)", value="", key="reg_pat")

        if st.button("Registrar Cuenta de Cliente e Iniciar Sesion", type="primary", use_container_width=True, key="btn_crear_cuenta"):
            ok_reg, msg_reg, nuevo_usr = motor.registrar_cuenta_usuario(
                username=reg_user,
                password=reg_pass,
                rol="CLIENTE",
                nombre_completo=reg_nombre,
                id_estacionamiento="-",
                patente_vehiculo=reg_patente,
                creado_por_admin=False,
            )
            if ok_reg and nuevo_usr:
                st.session_state["usuario_activo"] = nuevo_usr
                st.success(msg_reg)
                st.rerun()
            else:
                st.error(msg_reg)

    st.stop()


# =============================================================================
# ENCABEZADO DE SESION AUTENTICADA (COMUN A TODOS LOS ROLES)
# =============================================================================
motor.recargar()
top_c1, top_c2, top_c3, top_c4 = st.columns([2.4, 1.4, 1.0, 0.9])
with top_c1:
    extra_rol = f" | Lote {usuario_actual.id_estacionamiento}" if usuario_actual.rol == "PROPIETARIO" else ""
    st.markdown(f"### SIGE — Sesion: {usuario_actual.nombre_completo} (`{usuario_actual.rol}`{extra_rol})")
with top_c2:
    st.write(f"Reloj sistema (Chile): **{ahora_chile.strftime('%Y-%m-%d %H:%M')}**")
with top_c3:
    if st.button("Actualizar en Vivo", use_container_width=True, key="btn_top_refresh"):
        motor.recargar()
        st.rerun()
with top_c4:
    if st.button("Cerrar Sesion", use_container_width=True, key="btn_top_logout"):
        st.session_state["usuario_activo"] = None
        st.rerun()

st.divider()


# =============================================================================
# VISTA EXCLUSIVA ROL 1: CLIENTE
# =============================================================================
if usuario_actual.rol == "CLIENTE":
    tab_c1, tab_c2, tab_c3 = st.tabs([
        "Reservar Estacionamiento",
        "Mis Tickets QR de Ingreso",
        "Cancelar o Liberar Reserva",
    ])

    with tab_c1:
        # Proponer horario futuro valido por defecto; si ya paso el horario diurno de hoy, sugerir el proximo dia habil
        min_ahora = ahora_chile.hour * 60 + ahora_chile.minute
        if min_ahora < 16 * 60 and ahora_chile.weekday() < 5:
            fecha_sugerida = ahora_chile.date()
            prox_bloque_m = ((min_ahora // 30) + 1) * 30
            prox_bloque_m = max(8 * 60 + 30, prox_bloque_m)
            h_ini_sug = f"{prox_bloque_m // 60:02d}:{prox_bloque_m % 60:02d}"
            fin_sug_m = min(17 * 60 + 30, prox_bloque_m + 120)
            h_fin_sug = f"{fin_sug_m // 60:02d}:{fin_sug_m % 60:02d}"
        else:
            fecha_sugerida = ahora_chile.date() + timedelta(days=1)
            while fecha_sugerida.weekday() >= 5:
                fecha_sugerida += timedelta(days=1)
            h_ini_sug = "10:00"
            h_fin_sug = "12:00"

        idx_ini_sug = HORAS_15_MIN.index(h_ini_sug) if h_ini_sug in HORAS_15_MIN else 16
        idx_fin_sug = HORAS_15_MIN.index(h_fin_sug) if h_fin_sug in HORAS_15_MIN else 24

        f_col1, f_col2, f_col3 = st.columns(3)
        with f_col1:
            nom_cli_in = st.text_input("Cliente", value=usuario_actual.nombre_completo, key="cli_nom_in")
            pat_default = "" if usuario_actual.patente_vehiculo == "-" else usuario_actual.patente_vehiculo
            pat_cli_in = st.text_input("Patente del vehiculo", value=pat_default or "BCDF-91", key="cli_pat_in")
        with f_col2:
            fecha_res_in = st.date_input(
                "Fecha de la reserva",
                value=fecha_sugerida,
                key="cli_fecha_in",
            )
            st.caption(f"Hora actual verificada: {ahora_chile.strftime('%Y-%m-%d %H:%M')}")
        with f_col3:
            h_llegada_in = st.selectbox("Hora de llegada", HORAS_15_MIN, index=idx_ini_sug, key="cli_h_ini")
            h_salida_in = st.selectbox("Hora de salida", HORAS_15_MIN, index=idx_fin_sug, key="cli_h_fin")

        dur_est = hora_a_minutos(h_salida_in) - hora_a_minutos(h_llegada_in)
        if dur_est > 0:
            st.write(f"Duracion solicitada: **{dur_est} min** | Tarifa base estimada (Ley 20.967): **${dur_est * 25:,}** ($25/min)")
        else:
            st.warning("La hora de salida debe ser posterior a la hora de llegada.")

        if st.button("Confirmar Reserva y Generar Ticket QR Real", type="primary", key="btn_cli_reservar"):
            ok_r, msg_r, nueva_res = motor.cliente_crear_reserva(
                cliente=nom_cli_in,
                patente=pat_cli_in,
                fecha=fecha_res_in.isoformat(),
                hora_inicio=h_llegada_in,
                hora_fin=h_salida_in,
                usuario_cliente=usuario_actual.username,
            )
            if ok_r and nueva_res:
                st.session_state["ultimo_ticket_cliente"] = nueva_res.id_reserva
                st.success(msg_r)
            else:
                st.error(msg_r)

        if "ultimo_ticket_cliente" in st.session_state:
            r_recien = motor.obtener_reserva(st.session_state["ultimo_ticket_cliente"])
            if r_recien:
                st.divider()
                st.markdown(f"#### Ticket Emitido: {r_recien.id_reserva} (Estacionamiento {r_recien.id_estacionamiento})")
                png_bytes = generar_ticket_ingreso_png(
                    id_reserva=r_recien.id_reserva,
                    codigo_qr=r_recien.codigo_qr,
                    cliente=r_recien.cliente,
                    patente=r_recien.patente,
                    id_estacionamiento=r_recien.id_estacionamiento,
                    propietario=r_recien.propietario,
                    fecha=r_recien.fecha,
                    hora_inicio=r_recien.hora_inicio,
                    hora_fin=r_recien.hora_fin,
                    estado=r_recien.estado,
                )
                t_c1, t_c2 = st.columns([1, 1.5])
                with t_c1:
                    st.image(png_bytes, width=320)
                with t_c2:
                    st.download_button(
                        f"Descargar Ticket_{r_recien.id_reserva}.png (Para escanear en Porteria)",
                        data=png_bytes,
                        file_name=f"Ticket_{r_recien.id_reserva}.png",
                        mime="image/png",
                        type="primary",
                        key=f"dl_recien_{r_recien.id_reserva}",
                    )
                    st.write(f"Payload QR real: `{r_recien.codigo_qr}`")

    with tab_c2:
        mis_reservas = [
            r for r in reversed(motor.reservas)
            if r.usuario_cliente == usuario_actual.username
            or r.cliente.lower() == usuario_actual.nombre_completo.lower()
        ]
        if not mis_reservas:
            st.write("Aun no tienes reservas asociadas a tu cuenta.")
        else:
            opciones_mis = [
                f"{r.id_reserva} | Lote {r.id_estacionamiento} | {r.fecha} ({r.hora_inicio}-{r.hora_fin}) [{r.estado}]"
                for r in mis_reservas
            ]
            sel_mi_qr = st.selectbox("Selecciona una reserva para ver o descargar su Ticket QR", opciones_mis, key="sel_mi_ticket")
            id_mi_qr = sel_mi_qr.split(" | ")[0]
            r_sel_qr = motor.obtener_reserva(id_mi_qr)
            if r_sel_qr:
                png_ticket = generar_ticket_ingreso_png(
                    id_reserva=r_sel_qr.id_reserva,
                    codigo_qr=r_sel_qr.codigo_qr,
                    cliente=r_sel_qr.cliente,
                    patente=r_sel_qr.patente,
                    id_estacionamiento=r_sel_qr.id_estacionamiento,
                    propietario=r_sel_qr.propietario,
                    fecha=r_sel_qr.fecha,
                    hora_inicio=r_sel_qr.hora_inicio,
                    hora_fin=r_sel_qr.hora_fin,
                    estado=r_sel_qr.estado,
                )
                q_c1, q_c2 = st.columns([1, 1.5])
                with q_c1:
                    st.image(png_ticket, width=330)
                with q_c2:
                    st.write(f"Reserva: **{r_sel_qr.id_reserva}**")
                    st.write(f"Estacionamiento asignado: **{r_sel_qr.id_estacionamiento}** ({r_sel_qr.propietario})")
                    st.write(f"Fecha y horario: **{r_sel_qr.fecha} | {r_sel_qr.hora_inicio} a {r_sel_qr.hora_fin}**")
                    st.write(f"Estado actual: **{r_sel_qr.estado}** | Monto: **${r_sel_qr.monto_total:,}**")
                    st.write(f"Codigo QR ISO/IEC 18004: `{r_sel_qr.codigo_qr}`")
                    st.download_button(
                        f"Descargar Ticket_{r_sel_qr.id_reserva}.png",
                        data=png_ticket,
                        file_name=f"Ticket_{r_sel_qr.id_reserva}.png",
                        mime="image/png",
                        type="primary",
                        key=f"dl_hist_{r_sel_qr.id_reserva}",
                    )

    with tab_c3:
        mis_activas = [
            r for r in motor.reservas
            if r.estado in ("CONFIRMADA", "EN_CURSO")
            and (
                r.usuario_cliente == usuario_actual.username
                or r.cliente.lower() == usuario_actual.nombre_completo.lower()
            )
        ]
        if not mis_activas:
            st.write("No tienes reservas en estado CONFIRMADA o EN_CURSO para cancelar o liberar.")
        else:
            op_act = [
                f"{r.id_reserva} | {r.id_estacionamiento} | {r.fecha} ({r.hora_inicio}-{r.hora_fin}) [{r.estado}]"
                for r in mis_activas
            ]
            sel_act = st.selectbox("Reserva activa", op_act, key="sel_cli_act")
            r_act_obj = motor.obtener_reserva(sel_act.split(" | ")[0])
            if r_act_obj:
                cc1, cc2 = st.columns(2)
                with cc1:
                    if st.button("Cancelar reserva sin costo", use_container_width=True, key="btn_cli_canc"):
                        ok_c, msg_c = motor.cliente_cancelar_o_liberar_reserva(r_act_obj.id_reserva, None)
                        if ok_c:
                            st.success(msg_c)
                        else:
                            st.warning(msg_c)
                with cc2:
                    min_uso_ant = st.number_input(
                        "Minutos efectivos usados",
                        min_value=5,
                        max_value=max(10, r_act_obj.duracion_reservada_min),
                        value=max(15, r_act_obj.duracion_reservada_min // 2),
                        step=5,
                        key="num_cli_lib_ant",
                    )
                    if st.button("Liberar anticipadamente (Cobro al minuto)", use_container_width=True, key="btn_cli_lib"):
                        ok_l, msg_l = motor.cliente_cancelar_o_liberar_reserva(
                            r_act_obj.id_reserva, minutos_usados_si_anticipada=int(min_uso_ant)
                        )
                        if ok_l:
                            st.success(msg_l)
                        else:
                            st.warning(msg_l)


# =============================================================================
# VISTA EXCLUSIVA ROL 2: PORTERIA (INGRESO Y ESCANEO QR REAL)
# =============================================================================
elif usuario_actual.rol == "PORTERIA":
    st.subheader("Control de Acceso en Porteria — Lector de Tickets QR")
    renderizar_panel_porteria_qr(motor, prefijo_key="porteria_rol")


# =============================================================================
# VISTA EXCLUSIVA ROL 3: PROPIETARIO
# =============================================================================
elif usuario_actual.rol == "PROPIETARIO":
    spot_prop_id = usuario_actual.id_estacionamiento if usuario_actual.id_estacionamiento != "-" else "E01"
    est_prop = motor.obtener_estacionamiento(spot_prop_id) or motor.estacionamientos[0]

    p_m1, p_m2, p_m3, p_m4, p_m5 = st.columns(5)
    p_m1.metric("Mi Estacionamiento", f"{est_prop.id_estacionamiento} ({est_prop.departamento})")
    p_m2.metric("Estado Actual", est_prop.estado_actual)
    p_m3.metric("Horario Ofrecido", f"{est_prop.hora_inicio_ofrecida} - {est_prop.hora_fin_ofrecida}")
    p_m4.metric("Cola Rotacion", "En Recambio" if est_prop.en_recambio else "Prioridad Principal")
    p_m5.metric("Mis Ingresos (60%)", f"${est_prop.ingresos_acumulados:,}")

    if "prop_flash_ok" in st.session_state:
        st.success(st.session_state.pop("prop_flash_ok"))

    tab_pr1, tab_pr2, tab_pr3, tab_pr4 = st.tabs([
        "Liberar o Bloquear Horario",
        "Emergencia Llegue Antes",
        "Confirmar Semana y Perfil",
        "Historial de Uso de Mi Lote",
    ])

    with tab_pr1:
        if est_prop.bloques_bloqueados:
            st.info(f"Bloqueos activos en {est_prop.id_estacionamiento}: {est_prop.bloques_bloqueados}")

        if st.button("Liberar y habilitar mi estacionamiento", key="btn_prop_lib"):
            ok_p, msg_p = motor.propietario_liberar_estacionamiento(est_prop.id_estacionamiento, limpiar_bloqueos=True)
            if ok_p:
                st.session_state["prop_flash_ok"] = msg_p
                st.rerun()
            else:
                st.error(msg_p)

        st.divider()
        min_ahora_p = ahora_chile.hour * 60 + ahora_chile.minute
        if min_ahora_p < 22 * 60:
            fecha_bloq_def = ahora_chile.date()
            prox_b_m = min(22 * 60 + 30, ((min_ahora_p // 30) + 1) * 30)
            h_ini_b_def = f"{prox_b_m // 60:02d}:{prox_b_m % 60:02d}"
            fin_b_m = min(23 * 60 + 30, prox_b_m + 60)
            h_fin_b_def = f"{fin_b_m // 60:02d}:{fin_b_m % 60:02d}"
        else:
            fecha_bloq_def = ahora_chile.date() + timedelta(days=1)
            h_ini_b_def = "10:00"
            h_fin_b_def = "13:00"

        idx_bi = BLOQUES_30_MIN.index(h_ini_b_def) if h_ini_b_def in BLOQUES_30_MIN else 8
        idx_bf = BLOQUES_30_MIN.index(h_fin_b_def) if h_fin_b_def in BLOQUES_30_MIN else 14

        b_c1, b_c2, b_c3 = st.columns(3)
        with b_c1:
            f_bloq = st.date_input("Fecha a bloquear", value=fecha_bloq_def, key="prop_f_bloq")
            st.caption(f"Hora actual verificada: {ahora_chile.strftime('%Y-%m-%d %H:%M')}")
        with b_c2:
            h_ini_b = st.selectbox("Hora inicio bloqueo", BLOQUES_30_MIN, index=idx_bi, key="prop_hi_bloq")
        with b_c3:
            h_fin_b = st.selectbox("Hora termino bloqueo", BLOQUES_30_MIN, index=idx_bf, key="prop_hf_bloq")

        if st.button("Aplicar bloqueo horario", key="btn_prop_bloq"):
            ok_b, msg_b = motor.propietario_bloquear_o_llegue_antes(
                spot_id=est_prop.id_estacionamiento,
                fecha=f_bloq.isoformat(),
                hora_inicio_bloqueo=h_ini_b,
                hora_fin_bloqueo=h_fin_b,
                es_emergencia_llegue_antes=False,
            )
            if ok_b:
                st.session_state["prop_flash_ok"] = msg_b
                st.rerun()
            else:
                st.error(msg_b)

    with tab_pr2:
        res_en_mi_lote = [
            r for r in motor.reservas
            if r.id_estacionamiento == est_prop.id_estacionamiento
            and r.estado in ("CONFIRMADA", "EN_CURSO", "SOBREESTADIA")
        ]
        if res_en_mi_lote:
            st.dataframe(pd.DataFrame([r.to_dict() for r in res_en_mi_lote]), use_container_width=True, hide_index=True)
        else:
            st.write("Actualmente no hay reservas activas ocupando tu estacionamiento.")

        if st.button("Llegue antes (Recuperar mi estacionamiento de inmediato)", type="primary", key="btn_prop_emerg"):
            ok_e, msg_e = motor.propietario_bloquear_o_llegue_antes(
                spot_id=est_prop.id_estacionamiento,
                fecha=ahora_chile.date().isoformat(),
                hora_inicio_bloqueo="06:00",
                hora_fin_bloqueo="23:30",
                es_emergencia_llegue_antes=True,
            )
            if ok_e:
                st.session_state["prop_flash_ok"] = msg_e
                st.rerun()
            else:
                st.error(msg_e)

    with tab_pr3:
        nuevo_perf = st.selectbox(
            "Perfil de regularidad y margen de seguridad",
            ["PUNTUAL", "IRREGULAR"],
            index=0 if est_prop.perfil_regularidad == "PUNTUAL" else 1,
            key="sel_prop_perf",
        )
        if st.button("Confirmar disponibilidad semanal", type="primary", key="btn_prop_sem"):
            ok_s, msg_s = motor.propietario_confirmar_semana_mixta(est_prop.id_estacionamiento, nuevo_perfil=nuevo_perf)
            if ok_s:
                st.session_state["prop_flash_ok"] = msg_s
                st.rerun()
            else:
                st.warning(msg_s)

    with tab_pr4:
        hist_mi_lote = [
            r.to_dict() for r in reversed(motor.reservas)
            if r.id_estacionamiento == est_prop.id_estacionamiento
            or r.estacionamiento_original == est_prop.id_estacionamiento
        ]
        if hist_mi_lote:
            st.dataframe(pd.DataFrame(hist_mi_lote), use_container_width=True, hide_index=True)
        else:
            st.write("Sin registros historicos en este estacionamiento.")


# =============================================================================
# VISTA EXCLUSIVA ROL 4: ADMINISTRACION (DASHBOARD ENTREGA 3 + GESTION TOTAL)
# =============================================================================
elif usuario_actual.rol == "ADMIN":
    tab_d3, tab_mapa, tab_reasig, tab_sobre, tab_port_adm, tab_csv, tab_anexo = st.tabs([
        "Dashboard Dinamico (Entrega 3)",
        "Mapa de Ocupacion",
        "Asignar y Reasignar",
        "Sobreestadia y Umbral Theta",
        "Porteria QR",
        "Usuarios, CSV y Bot Google",
        "Anexo Tecnico y Guia Demo",
    ])

    with tab_d3:
        renderizar_dashboard_entrega3(motor)

    with tab_mapa:
        kpis_vivos = motor.obtener_resumen_kpis()
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Libres", f"{kpis_vivos['libres']} / 50")
        m2.metric("Arrendados", f"{kpis_vivos['arrendados']}")
        m3.metric("En Cola Recambio", f"{kpis_vivos['en_recambio']}")
        m4.metric("Sobreestadia", f"{kpis_vivos['sobreestadia']}")
        m5.metric("Recaudacion Acumulada", f"${kpis_vivos['ingreso_bruto']:,}")

        celdas = []
        for e in motor.estacionamientos:
            rec_txt = "RECAMBIO" if e.en_recambio else "PRIORIDAD"
            bg = "#f8fafc"
            if e.estado_actual == "LIBRE":
                bg = "#dcfce7"
            elif e.estado_actual == "ARRENDADO":
                bg = "#dbeafe"
            elif e.estado_actual == "SOBREESTADIA":
                bg = "#fee2e2"
            elif e.estado_actual == "BLOQUEADO":
                bg = "#fef3c7"
            celdas.append(
                f'<div style="border:1px solid #94a3b8;background:{bg};padding:5px;font-size:11px;text-align:center;">'
                f'<b>{e.id_estacionamiento}</b><br>{e.estado_actual}<br>{rec_txt}</div>'
            )
        st.markdown(
            '<div style="display:grid;grid-template-columns:repeat(10,1fr);gap:4px;margin:10px 0;">'
            + "".join(celdas)
            + "</div>",
            unsafe_allow_html=True,
        )
        st.dataframe(pd.DataFrame([e.to_dict() for e in motor.estacionamientos]), use_container_width=True, height=340, hide_index=True)

    with tab_reasig:
        res_reasignables = [
            r for r in motor.reservas if r.estado in ("CONFIRMADA", "EN_CURSO", "SOBREESTADIA")
        ]
        if res_reasignables:
            op_r = [
                f"{r.id_reserva} | Lote: {r.id_estacionamiento} | {r.cliente} | {r.fecha} ({r.hora_inicio}-{r.hora_fin}) [{r.estado}]"
                for r in res_reasignables
            ]
            sel_r_adm = st.selectbox("Reserva activa a reasignar", op_r, key="adm_sel_res")
            res_obj_adm = motor.obtener_reserva(sel_r_adm.split(" | ")[0])
            if res_obj_adm:
                compatibles_adm = motor.buscar_candidatos_ordenados(
                    fecha=res_obj_adm.fecha,
                    hora_inicio=res_obj_adm.hora_inicio,
                    hora_fin=res_obj_adm.hora_fin,
                    ignorar_reserva_id=res_obj_adm.id_reserva,
                    excluir_estacionamientos=[res_obj_adm.id_estacionamiento],
                    preferir_pool_recambio=True,
                )
                ids_comp = {e.id_estacionamiento for e, _ in compatibles_adm}
                op_destinos = []
                for e in motor.estacionamientos:
                    if e.id_estacionamiento == res_obj_adm.id_estacionamiento:
                        continue
                    t_comp = "Compatible" if e.id_estacionamiento in ids_comp else "No disponible/Conflicto"
                    t_rec = "Recambio" if e.en_recambio else "Prioridad Principal"
                    op_destinos.append(
                        f"{e.id_estacionamiento} - {e.propietario} [{t_rec} | {t_comp} | {e.estado_actual}]"
                    )
                sel_dest = st.selectbox("Estacionamiento destino", op_destinos, key="adm_sel_dest")
                nuevo_spot = sel_dest.split(" - ")[0]
                motivo_in = st.text_input("Motivo de reasignacion", value="Reubicacion operativa por Administracion", key="adm_mot")
                if st.button("Ejecutar Reasignacion", type="primary", key="btn_adm_reasig"):
                    ok_ra, msg_ra = motor.admin_reasignar_reserva(res_obj_adm.id_reserva, nuevo_spot, motivo=motivo_in)
                    if ok_ra:
                        st.success(msg_ra)
                    else:
                        st.error(msg_ra)
        else:
            st.write("No hay reservas activas para reasignar.")

    with tab_sobre:
        s_col1, s_col2 = st.columns(2)
        with s_col1:
            st.markdown("#### Gestion de Sobreestadia (Tarifa x5 = $125/min)")
            res_alerta = [
                r for r in motor.reservas if r.estado in ("EN_CURSO", "SOBREESTADIA", "CONFIRMADA")
            ]
            if res_alerta:
                op_al = [
                    f"{r.id_reserva} | {r.id_estacionamiento} | {r.cliente} (Fin: {r.hora_fin} | Exceso: {r.minutos_sobreestadia}m) [{r.estado}]"
                    for r in res_alerta
                ]
                sel_al = st.selectbox("Reserva", op_al, key="adm_sel_sobre")
                id_al = sel_al.split(" | ")[0]
                min_exc = st.number_input("Minutos de exceso", min_value=5, max_value=240, value=25, step=5, key="adm_min_exc")
                b_s1, b_s2 = st.columns(2)
                with b_s1:
                    if st.button("Declarar Alerta Sobreestadia", use_container_width=True, key="btn_adm_decl_sob"):
                        ok_s1, msg_s1 = motor.admin_declarar_o_resolver_sobreestadia(id_al, int(min_exc), finalizar_ahora=False)
                        if ok_s1:
                            st.warning(msg_s1)
                        else:
                            st.error(msg_s1)
                with b_s2:
                    if st.button("Liquidar Multa x5 y Liberar", use_container_width=True, key="btn_adm_liq_sob"):
                        ok_s2, msg_s2 = motor.admin_declarar_o_resolver_sobreestadia(id_al, int(min_exc), finalizar_ahora=True)
                        if ok_s2:
                            st.success(msg_s2)
                        else:
                            st.error(msg_s2)
            else:
                st.write("No hay reservas activas.")

        with s_col2:
            st.markdown("#### Calibracion de Umbral Theta y Cola de Recambio")
            opciones_theta = [0.60, 0.70, 0.80, 0.90, 0.95]
            idx_th = opciones_theta.index(motor.theta) if motor.theta in opciones_theta else 2
            nuevo_th = st.select_slider("Umbral theta", options=opciones_theta, value=opciones_theta[idx_th], key="adm_sl_theta")
            if st.button("Aplicar Umbral Theta a los 50 Estacionamientos", key="btn_adm_theta"):
                ok_th, msg_th = motor.admin_actualizar_umbral_theta(float(nuevo_th))
                if ok_th:
                    st.success(msg_th)
                else:
                    st.error(msg_th)

            st.divider()
            if st.button("Reiniciar Ciclo de Cola de Recambio", key="btn_adm_reset_rec"):
                ok_rc, msg_rc = motor.admin_reiniciar_ciclo_recambio()
                if ok_rc:
                    st.success(msg_rc)

    with tab_port_adm:
        renderizar_panel_porteria_qr(motor, prefijo_key="admin_port")

    with tab_csv:
        sub_d1, sub_d2, sub_d3, sub_d4, sub_d5 = st.tabs([
            "Gestion de Usuarios (usuarios.csv)",
            "reservas.csv",
            "historial_eventos.csv",
            "estacionamientos.csv y Hito 1",
            "Bot Google Cloud",
        ])

        with sub_d1:
            st.markdown("#### Crear Nueva Cuenta Autorizada (Propietario, Porteria, Admin o Cliente)")
            if "adm_usr_flash" in st.session_state:
                st.success(st.session_state.pop("adm_usr_flash"))

            au_c1, au_c2 = st.columns(2)
            with au_c1:
                adm_rol_new = st.selectbox(
                    "Rol a asignar",
                    ["PROPIETARIO", "PORTERIA", "ADMIN", "CLIENTE"],
                    key="adm_new_rol",
                )
                adm_nom_new = st.text_input("Nombre Completo", key="adm_new_nom")
                adm_usr_new = st.text_input("Nombre de Usuario (sin espacios)", key="adm_new_usr")
            with au_c2:
                adm_pwd_new = st.text_input("Contrasena inicial (minimo 4 caracteres)", type="password", key="adm_new_pwd")
                if adm_rol_new == "PROPIETARIO":
                    op_lotes_adm = [
                        f"{e.id_estacionamiento} - {e.departamento} (Actual: {e.propietario})"
                        for e in motor.estacionamientos
                    ]
                    sel_lote_adm = st.selectbox("Estacionamiento asignado", op_lotes_adm, key="adm_new_spot")
                    adm_spot_new = sel_lote_adm.split(" - ")[0]
                    adm_pat_new = "-"
                elif adm_rol_new == "CLIENTE":
                    adm_pat_new = st.text_input("Patente del Vehiculo", value="", key="adm_new_pat")
                    adm_spot_new = "-"
                else:
                    st.write(f"Acceso interno autorizado con rol **{adm_rol_new}**.")
                    adm_spot_new = "-"
                    adm_pat_new = "-"

            if st.button("Crear Cuenta y Guardar en usuarios.csv", type="primary", key="btn_adm_create_usr"):
                ok_nu, msg_nu, _ = motor.registrar_cuenta_usuario(
                    username=adm_usr_new,
                    password=adm_pwd_new,
                    rol=adm_rol_new,
                    nombre_completo=adm_nom_new,
                    id_estacionamiento=adm_spot_new,
                    patente_vehiculo=adm_pat_new,
                    creado_por_admin=True,
                )
                if ok_nu:
                    st.session_state["adm_usr_flash"] = msg_nu
                    st.rerun()
                else:
                    st.error(msg_nu)

            st.divider()
            st.markdown("#### Cuentas Registradas en `data/usuarios.csv`")
            df_u = pd.read_csv(motor.gestor_usuarios.usuarios_csv)
            st.dataframe(df_u, use_container_width=True, hide_index=True)
            with open(motor.gestor_usuarios.usuarios_csv, "rb") as f:
                st.download_button("Descargar usuarios.csv", data=f, file_name="usuarios.csv", mime="text/csv")

        with sub_d2:
            df_r = pd.read_csv(motor.persistencia.res_csv)
            st.dataframe(df_r, use_container_width=True, height=380, hide_index=True)
            with open(motor.persistencia.res_csv, "rb") as f:
                st.download_button("Descargar reservas.csv", data=f, file_name="reservas.csv", mime="text/csv")

        with sub_d3:
            df_ev = pd.read_csv(motor.persistencia.evt_csv)
            st.dataframe(df_ev, use_container_width=True, height=380, hide_index=True)
            with open(motor.persistencia.evt_csv, "rb") as f:
                st.download_button("Descargar historial_eventos.csv", data=f, file_name="historial_eventos.csv", mime="text/csv")

        with sub_d4:
            df_es = pd.read_csv(motor.persistencia.est_csv)
            st.dataframe(df_es, use_container_width=True, height=300, hide_index=True)
            with open(motor.persistencia.est_csv, "rb") as f:
                st.download_button("Descargar estacionamientos.csv", data=f, file_name="estacionamientos.csv", mime="text/csv")

            ruta_h1 = os.path.join(DATA_DIR, "dataset_historico_hito1.csv")
            if os.path.exists(ruta_h1):
                with open(ruta_h1, "rb") as fh1:
                    st.download_button(
                        "Descargar dataset_historico_hito1.csv (720 registros originales Hito 1)",
                        data=fh1,
                        file_name="dataset_historico_hito1.csv",
                        mime="text/csv",
                    )

        with sub_d5:
            bot = motor.persistencia.bot_google
            st.write(f"Estado actual: **{bot.ultimo_estado}**")
            bc1, bc2, bc3, bc4 = st.columns(4)
            with bc1:
                if st.button("Subir CSV a Google Sheets", key="adm_bot_up"):
                    ok_b, msg_b = bot.sincronizar_csv_a_sheets(motor.persistencia.ARCHIVOS_OPERACIONALES)
                    if ok_b:
                        st.success(msg_b)
                    else:
                        st.warning(msg_b)
            with bc2:
                if st.button("Restaurar desde Google Sheets", key="adm_bot_down"):
                    ok_b, msg_b = bot.restaurar_sheets_a_csv(motor.persistencia.ARCHIVOS_OPERACIONALES)
                    if ok_b:
                        motor.recargar()
                        st.success(msg_b)
                    else:
                        st.warning(msg_b)
            with bc3:
                if st.button("Desvincular Bot", key="adm_bot_off"):
                    bot.desconectar_bot()
                    st.rerun()
            with bc4:
                if st.button("Restaurar Semilla Completa", key="adm_seed_all"):
                    motor.persistencia.inicializar_si_no_existe(forzar_reinicio=True)
                    motor.recargar()
                    st.success("Datos iniciales restaurados.")
                    st.rerun()

            st.divider()
            sh_in = st.text_input("URL o ID de Google Sheet (AUTO para deteccion automatica)", value=bot.sheet_url or "AUTO", key="adm_sh_url")
            js_in = st.text_area("JSON Cuenta de Servicio Google Cloud", height=110, key="adm_js_in")
            if st.button("Guardar y Conectar Cuenta de Servicio", key="adm_btn_conn"):
                ok_c, msg_c = bot.configurar_bot(js_in, sh_in)
                if ok_c:
                    bot.sincronizar_csv_a_sheets(motor.persistencia.ARCHIVOS_OPERACIONALES)
                    st.success(msg_c)
                else:
                    st.error(msg_c)

    with tab_anexo:
        ruta_anexo = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ANEXO_TECNICO_ENTREGA_FINAL.md")
        if os.path.exists(ruta_anexo):
            with open(ruta_anexo, "r", encoding="utf-8") as fa:
                st.markdown(fa.read())
        else:
            st.write("Archivo ANEXO_TECNICO_ENTREGA_FINAL.md disponible en la raiz del proyecto.")
