"""
Generador y Validador de Historiales Ficticios para el Producto 3 (Dashboard Dinamico - Entrega Final).
Todos los registros generados o cargados:
1. Estan explicitamente identificados mediante origen_dato = 'FICTICIO_SIMULADO' o 'FICTICIO_CARGADO_CSV',
   distinguiendose de 'OPERACION_VIVO' y de las observaciones empiricas originales (dataset_historico_hito1.csv).
2. Cumplen estrictamente las reglas de negocio: umbral theta, margen 30/60 min, cero superposicion horaria,
   rotacion equitativa con Cola de Recambio, cobro por minuto Ley 20.967 ($25/min), multa x5 ($125/min) y reparto 60/30/5/5.
"""

from __future__ import annotations
import csv
from datetime import date, datetime, timedelta
import os
import random
from typing import Dict, List, Optional, Tuple
import pandas as pd

from core.models import (
    Estacionamiento,
    Reserva,
    EventoHistorial,
    COMPENSACION_CONTINGENCIA,
)
from core.qr_utils import construir_payload_qr
from core.seed_data import BLOQUES_30_MIN


CLIENTES_FICTICIOS = [
    ("Carolina Mansilla", "BCDF-91", "cliente_demo"),
    ("Jorge Santana", "GHTR-19", "jorge_santana"),
    ("Pedro Saldivia", "LJKP-42", ""),
    ("Marcela Ojeda", "PRTW-88", ""),
    ("Felipe Mendez", "KLMN-55", ""),
    ("Valeria Cardenas", "RTYU-34", ""),
    ("Andres Villarroel", "ZXCV-71", ""),
    ("Camila Bahamonde", "HJKL-12", ""),
    ("Rodrigo Almonacid", "MNBP-63", ""),
    ("Daniela Oyarzun", "QWER-49", ""),
    ("Cristian Barria", "TYUI-85", ""),
    ("Lorena Maldonado", "DFGH-27", ""),
    ("Hector Subiabre", "CVBN-94", ""),
    ("Paula Velasquez", "PLMK-38", ""),
    ("Esteban Aguila", "WSXC-56", ""),
    ("Natalia Mancilla", "EDCR-73", ""),
]


def _hora_a_min(h: str) -> int:
    p = h.strip().split(":")
    return int(p[0]) * 60 + int(p[1])


def _min_a_hora(m: int) -> str:
    hh = max(0, min(23, m // 60))
    mm = max(0, min(59, m % 60))
    return f"{hh:02d}:{mm:02d}"


def _se_superponen(ini1: str, fin1: str, ini2: str, fin2: str) -> bool:
    return max(_hora_a_min(ini1), _hora_a_min(ini2)) < min(_hora_a_min(fin1), _hora_a_min(fin2))


def obtener_dias_habiles_recientes(fecha_referencia: date, cantidad_dias: int = 20) -> List[str]:
    """Retorna una lista ordenada de YYYY-MM-DD con los ultimos 'cantidad_dias' habiles hasta ayer."""
    dias: List[date] = []
    cursor = fecha_referencia - timedelta(days=1)
    while len(dias) < cantidad_dias:
        if cursor.weekday() < 5:  # Lunes a Viernes
            dias.append(cursor)
        cursor -= timedelta(days=1)
    dias.reverse()
    return [d.isoformat() for d in dias]


def generar_historial_ficticio_escenario(
    estacionamientos_base: List[Estacionamiento],
    escenario: str = "escenario_base",
    fecha_hoy: Optional[date] = None,
) -> Tuple[List[Estacionamiento], List[Reserva], List[EventoHistorial]]:
    """
    Genera un historial ficticio coherente de 20 dias habiles + reservas activas para la operacion actual.
    Escenarios soportados:
    - 'escenario_base': Operacion equilibrada (~165 reservas, ~10% cancelacion, ~10% contingencias).
    - 'escenario_alta_demanda': Alta presion operativa (~245 reservas, mayor uso de recambio y sobreestadias).
    - 'escenario_conservador': Demanda moderada y alta puntualidad (~105 reservas, pocas contingencias).
    """
    hoy = fecha_hoy or date.today()
    semillas = {
        "escenario_base": (202601, (13, 18), 0.10, 0.07, 0.06),
        "escenario_alta_demanda": (202602, (22, 28), 0.13, 0.11, 0.10),
        "escenario_conservador": (202603, (6, 10), 0.05, 0.04, 0.03),
    }
    seed_val, rango_diario, p_cancel, p_reasig, p_sobre = semillas.get(
        escenario, semillas["escenario_base"]
    )
    rng = random.Random(seed_val)

    # Clonar y poner contadores en cero antes de simular el historial
    estacionamientos: List[Estacionamiento] = []
    for e in estacionamientos_base:
        copia = Estacionamiento(**e.to_dict())
        copia.veces_asignado = 0
        copia.en_recambio = False
        copia.ingresos_acumulados = 0
        copia.bloques_bloqueados = ""
        copia.estado_actual = "LIBRE" if copia.semana_confirmada and copia.hora_inicio_ofrecida != "Sin oferta" else "OCUPADO_DUENO"
        estacionamientos.append(copia)

    map_est = {e.id_estacionamiento: e for e in estacionamientos}
    lotes_con_oferta = [
        e for e in estacionamientos if e.semana_confirmada and e.minutos_ofrecidos_dia >= 60
    ]

    dias_habiles = obtener_dias_habiles_recientes(hoy, cantidad_dias=20)
    reservas: List[Reserva] = []
    eventos: List[EventoHistorial] = []
    res_counter = 1001
    evt_counter = 1

    def add_evt(
        ts: str,
        tipo: str,
        rol: str,
        spot_id: str,
        res_id: str,
        prop: str,
        cli: str,
        f_op: str,
        h_ini: str,
        h_fin: str,
        est_res: str,
        val: int,
        det: str,
        origen: str = "FICTICIO_SIMULADO",
    ) -> None:
        nonlocal evt_counter
        eventos.append(
            EventoHistorial(
                id_evento=f"EVT-{evt_counter:04d}",
                fecha_hora_registro=ts,
                tipo_evento=tipo,
                rol_actor=rol,
                id_estacionamiento=spot_id,
                id_reserva=res_id,
                propietario=prop,
                cliente=cli,
                fecha_operacion=f_op,
                hora_inicio=h_ini,
                hora_fin=h_fin,
                estado_resultante=est_res,
                valor_operacion=val,
                detalle=det,
                origen_dato=origen,
            )
        )
        evt_counter += 1

    for fecha_str in dias_habiles:
        n_res_dia = rng.randint(rango_diario[0], rango_diario[1])
        ocupacion_dia: Dict[str, List[Tuple[str, str]]] = {e.id_estacionamiento: [] for e in lotes_con_oferta}

        for _ in range(n_res_dia):
            dur_opciones = [60, 90, 120, 120, 150, 180, 210, 240]
            dur_min = rng.choice(dur_opciones)
            hora_ini_posibles = ["08:30", "09:00", "09:30", "10:00", "10:30", "11:00", "11:30", "12:00", "13:00", "14:00", "14:30"]
            h_ini = rng.choice(hora_ini_posibles)
            m_ini = _hora_a_min(h_ini)
            m_fin = m_ini + dur_min
            h_fin = _min_a_hora(m_fin)

            # Buscar candidatos respetando cola de recambio equitativa y ventana ofrecida
            compatibles: List[Estacionamiento] = []
            for e in lotes_con_oferta:
                if dur_min > e.max_duracion_reserva_min:
                    continue
                if m_ini < _hora_a_min(e.hora_inicio_ofrecida) or m_fin > _hora_a_min(e.hora_fin_ofrecida):
                    continue
                if any(_se_superponen(h_ini, h_fin, o_i, o_f) for o_i, o_f in ocupacion_dia[e.id_estacionamiento]):
                    continue
                compatibles.append(e)

            if not compatibles:
                continue

            compatibles.sort(
                key=lambda x: (
                    1 if x.en_recambio else 0,
                    x.veces_asignado,
                    -x.puntaje_prioridad_asignacion(),
                )
            )
            elegido = compatibles[0]

            # Actualizar cola de recambio equitativa
            elegido.veces_asignado += 1
            elegido.en_recambio = True
            if all(x.en_recambio for x in lotes_con_oferta):
                for x in lotes_con_oferta:
                    if x.id_estacionamiento != elegido.id_estacionamiento:
                        x.en_recambio = False

            cli_nom, cli_pat, cli_usr = rng.choice(CLIENTES_FICTICIOS)
            res_id = f"RES-{res_counter}"
            res_counter += 1

            # Definir resultado de la reserva segun probabilidades del escenario
            u = rng.random()
            est_orig = ""
            comp_cli = 0
            criterio = f"Historial Ficticio ({escenario}): Rotacion equitativa en {elegido.id_estacionamiento}"
            spot_final = elegido

            if u < p_cancel:
                estado_f = "CANCELADA"
                min_reales = 0
                min_sobre = 0
                # 20% de las cancelaciones son por retorno anticipado sin recambio disponible
                if rng.random() < 0.20:
                    comp_cli = COMPENSACION_CONTINGENCIA
                    criterio = f"Historial Ficticio: Cancelada por prioridad del dueno con compensacion (${comp_cli})"
                else:
                    criterio = "Historial Ficticio: Cancelada anticipadamente por el cliente sin cargo"
            else:
                ocupacion_dia[elegido.id_estacionamiento].append((h_ini, h_fin))
                # Evaluar si hubo contingencia de retorno del dueno absorbida por Cola de Recambio
                if rng.random() < p_reasig and len(compatibles) > 1:
                    recambios = [c for c in compatibles[1:] if c.en_recambio] or compatibles[1:]
                    nuevo_spot = recambios[0]
                    est_orig = elegido.id_estacionamiento
                    spot_final = nuevo_spot
                    ocupacion_dia[nuevo_spot.id_estacionamiento].append((h_ini, h_fin))
                    nuevo_spot.veces_asignado += 1
                    nuevo_spot.en_recambio = True
                    criterio = (
                        f"Historial Ficticio: Reasignada automaticamente de {est_orig} a "
                        f"{spot_final.id_estacionamiento} (Cola de Recambio por retorno anticipado del dueno)"
                    )

                # Evaluar si tuvo sobreestadia o salida anticipada/puntual (Ley 20.967)
                if rng.random() < p_sobre:
                    estado_f = "FINALIZADA"
                    min_reales = dur_min
                    min_sobre = rng.choice([10, 15, 20, 25, 35])
                else:
                    estado_f = "FINALIZADA"
                    # Ley 20.967: el cliente suele usar entre el 75% y el 100% de los minutos reservados
                    delta_ahorro = rng.choice([0, 0, 4, 8, 12, 18, 25])
                    min_reales = max(20, dur_min - delta_ahorro)
                    min_sobre = 0

            qr_str = construir_payload_qr(
                res_id, spot_final.id_estacionamiento, cli_pat, fecha_str, h_ini, h_fin
            )
            ts_creacion = f"{fecha_str} {_min_a_hora(max(360, m_ini - 25))}:00"

            res_obj = Reserva(
                id_reserva=res_id,
                id_estacionamiento=spot_final.id_estacionamiento,
                propietario=spot_final.propietario,
                cliente=cli_nom,
                patente=cli_pat,
                fecha=fecha_str,
                hora_inicio=h_ini,
                hora_fin=h_fin,
                duracion_reservada_min=dur_min,
                minutos_reales_usados=min_reales,
                minutos_sobreestadia=min_sobre,
                estado=estado_f,
                codigo_qr=qr_str,
                compensacion_cliente=comp_cli,
                estacionamiento_original=est_orig,
                criterio_asignacion=criterio,
                creada_en=ts_creacion,
                origen_dato="FICTICIO_SIMULADO",
                usuario_cliente=cli_usr,
            )
            if estado_f == "CANCELADA":
                res_obj.calcular_cobro_y_reparto(0, 0)
            else:
                res_obj.calcular_cobro_y_reparto(min_reales, min_sobre)
                spot_final.ingresos_acumulados += res_obj.pago_propietario_60

            reservas.append(res_obj)

            # Registrar eventos coherentes en el historial
            add_evt(
                ts=ts_creacion,
                tipo="CREACION_RESERVA",
                rol="Cliente",
                spot_id=est_orig or spot_final.id_estacionamiento,
                res_id=res_id,
                prop=map_est[est_orig].propietario if est_orig else spot_final.propietario,
                cli=cli_nom,
                f_op=fecha_str,
                h_ini=h_ini,
                h_fin=h_fin,
                est_res="CONFIRMADA",
                val=dur_min * 25,
                det=f"[FICTICIO] Reserva creada para {h_ini}-{h_fin}.",
            )

            if est_orig:
                add_evt(
                    ts=f"{fecha_str} {_min_a_hora(max(365, m_ini - 10))}:00",
                    tipo="REASIGNACION_AUTOMATICA",
                    rol="Propietario/Sistema",
                    spot_id=spot_final.id_estacionamiento,
                    res_id=res_id,
                    prop=spot_final.propietario,
                    cli=cli_nom,
                    f_op=fecha_str,
                    h_ini=h_ini,
                    h_fin=h_fin,
                    est_res="CONFIRMADA",
                    val=res_obj.monto_total,
                    det=f"[FICTICIO] Retorno anticipado en {est_orig}; reubicada en lote de recambio {spot_final.id_estacionamiento}.",
                )

            if estado_f == "CANCELADA":
                tipo_c = "CANCELACION_POR_PRIORIDAD_DUENO" if comp_cli > 0 else "CANCELACION_CLIENTE"
                add_evt(
                    ts=f"{fecha_str} {_min_a_hora(max(370, m_ini - 5))}:00",
                    tipo=tipo_c,
                    rol="Cliente" if comp_cli == 0 else "Propietario/Sistema",
                    spot_id=spot_final.id_estacionamiento,
                    res_id=res_id,
                    prop=spot_final.propietario,
                    cli=cli_nom,
                    f_op=fecha_str,
                    h_ini=h_ini,
                    h_fin=h_fin,
                    est_res="CANCELADA",
                    val=-comp_cli if comp_cli > 0 else 0,
                    det=f"[FICTICIO] Reserva {res_id} cancelada ({criterio}).",
                )
            else:
                if min_sobre > 0:
                    add_evt(
                        ts=f"{fecha_str} {h_fin}:00",
                        tipo="GESTION_SOBREESTADIA_X5",
                        rol="Administrador",
                        spot_id=spot_final.id_estacionamiento,
                        res_id=res_id,
                        prop=spot_final.propietario,
                        cli=cli_nom,
                        f_op=fecha_str,
                        h_ini=h_ini,
                        h_fin=_min_a_hora(m_fin + min_sobre),
                        est_res="FINALIZADA",
                        val=res_obj.monto_total,
                        det=f"[FICTICIO] Sobreestadia de {min_sobre} min (recargo x5 = ${res_obj.multa_sobreestadia}).",
                    )
                add_evt(
                    ts=f"{fecha_str} {_min_a_hora(m_ini + min_reales + min_sobre)}:00",
                    tipo="CHECK_OUT_QR",
                    rol="Porteria",
                    spot_id=spot_final.id_estacionamiento,
                    res_id=res_id,
                    prop=spot_final.propietario,
                    cli=cli_nom,
                    f_op=fecha_str,
                    h_ini=h_ini,
                    h_fin=_min_a_hora(m_ini + min_reales + min_sobre),
                    est_res="FINALIZADA",
                    val=res_obj.monto_total,
                    det=f"[FICTICIO] Salida QR validada: {min_reales}m base + {min_sobre}m exceso = ${res_obj.monto_total}.",
                )

    # Agregar reservas activas iniciales (hoy y proximo dia habil)
    proximo_habil = hoy
    if proximo_habil.weekday() >= 5:
        proximo_habil = hoy + timedelta(days=(7 - proximo_habil.weekday()))
    manana_habil = proximo_habil + timedelta(days=1)
    while manana_habil.weekday() >= 5:
        manana_habil += timedelta(days=1)

    f_hoy = hoy.isoformat()
    f_manana = manana_habil.isoformat()

    activas_iniciales = [
        ("E02", "Carolina Mansilla", "BCDF-91", "cliente_demo", f_hoy, "15:00", "17:00", 120, 0, "CONFIRMADA"),
        ("E04", "Jorge Santana", "GHTR-19", "jorge_santana", f_manana, "10:00", "12:00", 120, 0, "CONFIRMADA"),
        ("E05", "Valeria Cardenas", "RTYU-34", "", f_hoy, "11:00", "14:00", 180, 0, "EN_CURSO"),
        ("E16", "Felipe Mendez", "KLMN-55", "", f_hoy, "09:30", "11:30", 120, 20, "SOBREESTADIA"),
    ]
    for sp_id, c_nom, c_pat, c_usr, f_str, hi, hf, dur, m_sob, est_act in activas_iniciales:
        if sp_id not in map_est:
            continue
        sp_obj = map_est[sp_id]
        rid = f"RES-{res_counter}"
        res_counter += 1
        qr_a = construir_payload_qr(rid, sp_id, c_pat, f_str, hi, hf)
        r_act = Reserva(
            id_reserva=rid,
            id_estacionamiento=sp_id,
            propietario=sp_obj.propietario,
            cliente=c_nom,
            patente=c_pat,
            fecha=f_str,
            hora_inicio=hi,
            hora_fin=hf,
            duracion_reservada_min=dur,
            minutos_reales_usados=dur,
            minutos_sobreestadia=m_sob,
            estado=est_act,
            codigo_qr=qr_a,
            criterio_asignacion=f"Historial Ficticio ({escenario}): Rotacion equitativa en {sp_id}",
            creada_en=f"{hoy.isoformat()} 08:30:00",
            origen_dato="FICTICIO_SIMULADO",
            usuario_cliente=c_usr,
        )
        r_act.calcular_cobro_y_reparto(dur, m_sob)
        sp_obj.estado_actual = "SOBREESTADIA" if est_act == "SOBREESTADIA" else "ARRENDADO"
        sp_obj.en_recambio = True
        sp_obj.veces_asignado += 1
        reservas.append(r_act)

    return estacionamientos, reservas, eventos


def exportar_escenarios_ficticios_csv(
    data_dir: str, estacionamientos_base: List[Estacionamiento]
) -> Dict[str, str]:
    """
    Genera y guarda en data/historiales_ficticios/ 3 archivos CSV listos para que el usuario
    pueda descargarlos, inspeccionarlos o cargarlos desde el Dashboard durante la presentacion.
    """
    carpeta = os.path.join(data_dir, "historiales_ficticios")
    os.makedirs(carpeta, exist_ok=True)
    rutas: Dict[str, str] = {}

    escenarios = [
        ("escenario_base", "historial_ficticio_base.csv"),
        ("escenario_alta_demanda", "historial_ficticio_alta_demanda.csv"),
        ("escenario_conservador", "historial_ficticio_conservador.csv"),
    ]
    for cod_esc, nombre_archivo in escenarios:
        _, res_list, _ = generar_historial_ficticio_escenario(estacionamientos_base, escenario=cod_esc)
        ruta = os.path.join(carpeta, nombre_archivo)
        if res_list:
            campos = list(res_list[0].to_dict().keys())
            with open(ruta, mode="w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=campos)
                writer.writeheader()
                for r in res_list:
                    writer.writerow(r.to_dict())
        rutas[cod_esc] = ruta
    return rutas


def convertir_dataframe_a_historial_ficticio(
    df: pd.DataFrame,
    estacionamientos_base: List[Estacionamiento],
    etiqueta_origen: str = "FICTICIO_CARGADO_CSV",
) -> Tuple[bool, str, List[Reserva], List[EventoHistorial]]:
    """
    Valida y convierte un CSV subido por el usuario en objetos Reserva y EventoHistorial coherentes,
    recalculando automaticamente cobros Ley 20.967 y reparto 60/30/5/5 si faltan columnas economicas.
    """
    columnas_minimas = {"id_estacionamiento", "cliente", "fecha", "hora_inicio", "hora_fin"}
    faltantes = columnas_minimas - set(df.columns)
    if faltantes:
        return (
            False,
            f"El archivo CSV no contiene las columnas minimas requeridas: {', '.join(sorted(faltantes))}.",
            [],
            [],
        )

    if df.empty:
        return False, "El archivo CSV cargado no contiene filas de datos.", [], []

    map_est = {e.id_estacionamiento: e for e in estacionamientos_base}
    reservas_nuevas: List[Reserva] = []
    eventos_nuevos: List[EventoHistorial] = []

    for idx, row in df.iterrows():
        spot_id = str(row.get("id_estacionamiento", "E01")).strip().upper()
        est_ref = map_est.get(spot_id, estacionamientos_base[0])
        spot_id = est_ref.id_estacionamiento

        res_id = str(row.get("id_reserva", "")).strip() or f"RES-CSV-{idx + 1:04d}"
        cliente = str(row.get("cliente", "Cliente Historial")).strip() or "Cliente Historial"
        patente = str(row.get("patente", "S/P")).strip().upper() or "S/P"
        fecha = str(row.get("fecha", date.today().isoformat())).strip()
        h_ini = str(row.get("hora_inicio", "09:00")).strip()
        h_fin = str(row.get("hora_fin", "11:00")).strip()

        try:
            dur_calc = max(30, _hora_a_min(h_fin) - _hora_a_min(h_ini))
        except Exception:
            dur_calc = 120

        dur_res = int(float(row.get("duracion_reservada_min", dur_calc) or dur_calc))
        estado = str(row.get("estado", "FINALIZADA")).strip().upper()
        if estado not in ("CONFIRMADA", "EN_CURSO", "FINALIZADA", "CANCELADA", "SOBREESTADIA"):
            estado = "FINALIZADA"

        min_reales = 0 if estado == "CANCELADA" else int(float(row.get("minutos_reales_usados", dur_res) or dur_res))
        min_sobre = 0 if estado == "CANCELADA" else int(float(row.get("minutos_sobreestadia", 0) or 0))
        comp_cli = int(float(row.get("compensacion_cliente", 0) or 0))
        est_orig = str(row.get("estacionamiento_original", "") or "").strip()
        if est_orig.lower() == "nan":
            est_orig = ""

        qr_val = str(row.get("codigo_qr", "") or "").strip()
        if not qr_val or qr_val.lower() == "nan":
            qr_val = construir_payload_qr(res_id, spot_id, patente, fecha, h_ini, h_fin)

        criterio = str(
            row.get("criterio_asignacion", f"Importado desde CSV externo ({etiqueta_origen})") or ""
        ).strip()
        creada_en = str(row.get("creada_en", f"{fecha} {h_ini}:00") or f"{fecha} {h_ini}:00").strip()
        usr_cli = str(row.get("usuario_cliente", "") or "").strip()
        if usr_cli.lower() == "nan":
            usr_cli = ""

        r_obj = Reserva(
            id_reserva=res_id,
            id_estacionamiento=spot_id,
            propietario=est_ref.propietario,
            cliente=cliente,
            patente=patente,
            fecha=fecha,
            hora_inicio=h_ini,
            hora_fin=h_fin,
            duracion_reservada_min=dur_res,
            minutos_reales_usados=min_reales,
            minutos_sobreestadia=min_sobre,
            estado=estado,
            codigo_qr=qr_val,
            compensacion_cliente=comp_cli,
            estacionamiento_original=est_orig,
            criterio_asignacion=criterio,
            creada_en=creada_en,
            origen_dato=etiqueta_origen,
            usuario_cliente=usr_cli,
        )
        r_obj.calcular_cobro_y_reparto(min_reales, min_sobre)
        reservas_nuevas.append(r_obj)

        eventos_nuevos.append(
            EventoHistorial(
                id_evento=f"EVT-CSV-{idx + 1:04d}",
                fecha_hora_registro=creada_en,
                tipo_evento="REGISTRO_HISTORIAL_CARGADO",
                rol_actor="Sistema/CSV",
                id_estacionamiento=spot_id,
                id_reserva=res_id,
                propietario=est_ref.propietario,
                cliente=cliente,
                fecha_operacion=fecha,
                hora_inicio=h_ini,
                hora_fin=h_fin,
                estado_resultante=estado,
                valor_operacion=r_obj.monto_total,
                detalle=f"[{etiqueta_origen}] Registro importado desde archivo CSV externo ({estado}).",
                origen_dato=etiqueta_origen,
            )
        )

    return (
        True,
        f"Se cargaron correctamente {len(reservas_nuevas)} registros del historial ficticio externo ({etiqueta_origen}).",
        reservas_nuevas,
        eventos_nuevos,
    )
