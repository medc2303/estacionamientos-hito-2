"""
Modulo del Producto 3 (Entrega Final): Dashboard Operacional y Economico Dinamico integrado a SIGE.
Cumple todos los requisitos de la pauta:
1. Objetivo explicito y distincion entre Observaciones Originales (Hito 1), Historial Ficticio y Operaciones en Vivo.
2. Cinco (5) KPIs con formula exacta, unidad, numerador, denominador, periodo y fuente CSV.
3. Tres (3) graficos interactivos pertinentes (Altair) y filtros dinamicos por periodo, origen de dato, perfil y estado.
4. Actualizacion automatica en tiempo real ante operaciones del sistema o carga de otro historial ficticio CSV.
5. Modulo de Prueba Antes / Despues con tabla comparativa de variaciones e interpretacion ejecutiva para decisiones.
"""

from __future__ import annotations
from datetime import date, datetime, timedelta
import os
from typing import Dict, List, Any, Tuple
import altair as alt
import pandas as pd
import streamlit as st

from core.engine import MotorSIGE, BLOQUES_30_MIN, bloques_en_rango
from core.seed_data import obtener_ahora_chile


def contar_dias_habiles(fecha_ini: date, fecha_fin: date) -> int:
    if fecha_fin < fecha_ini:
        return 1
    dias = 0
    cur = fecha_ini
    while cur <= fecha_fin:
        if cur.weekday() < 5:
            dias += 1
        cur += timedelta(days=1)
    return max(1, dias)


def calcular_cinco_kpis(
    df_res: pd.DataFrame,
    estacionamientos_filtrados: list,
    fecha_ini: date,
    fecha_fin: date,
    theta_actual: float,
) -> Dict[str, Any]:
    """
    Calcula los 5 KPIs oficiales sobre el conjunto filtrado y retorna valores, numeradores,
    denominadores y desgloses listos para mostrar y comparar Antes/Despues.
    """
    dias_habiles = contar_dias_habiles(fecha_ini, fecha_fin)
    min_ofrecidos_dia = sum(e.minutos_ofrecidos_dia for e in estacionamientos_filtrados)
    capacidad_ofrecida_min = max(1, dias_habiles * min_ofrecidos_dia)
    lotes_con_oferta = sum(1 for e in estacionamientos_filtrados if e.minutos_ofrecidos_dia > 0)

    total_reservas = len(df_res)
    if total_reservas == 0:
        return {
            "kpi1_utilizacion_pct": 0.0,
            "kpi2_ingresos_clp": 0,
            "kpi3_duracion_prom_min": 0.0,
            "kpi4_tasa_cancelacion_pct": 0.0,
            "kpi5_frecuencia_contingencias_pct": 0.0,
            "minutos_ocupados": 0,
            "capacidad_ofrecida_min": capacidad_ofrecida_min,
            "dias_habiles": dias_habiles,
            "lotes_con_oferta": lotes_con_oferta,
            "theta": theta_actual,
            "total_reservas": 0,
            "reservas_validas": 0,
            "reservas_utilizadas": 0,
            "canceladas_total": 0,
            "canceladas_dueno": 0,
            "contingencias_total": 0,
            "reasignaciones_recambio": 0,
            "sobreestadias_cnt": 0,
            "aporte_comunidad_30": 0,
            "pago_propietarios_60": 0,
            "multas_sobreestadia_clp": 0,
            "compensaciones_clp": 0,
            "ahorro_promedio_ley_min": 0.0,
        }

    df_validas = df_res[df_res["estado"] != "CANCELADA"]
    df_utilizadas = df_res[df_res["estado"].isin(["FINALIZADA", "EN_CURSO", "SOBREESTADIA"])]
    df_canceladas = df_res[df_res["estado"] == "CANCELADA"]

    # KPI 1: Utilizacion de capacidad ofrecida (%)
    minutos_ocupados = int(
        (df_validas["minutos_reales_usados"] + df_validas["minutos_sobreestadia"]).sum()
    )
    kpi1_utilizacion = round((minutos_ocupados / float(capacidad_ofrecida_min)) * 100.0, 2)

    # KPI 2: Ingresos brutos generados ($ CLP)
    kpi2_ingresos = int(df_validas["monto_total"].sum())
    aporte_comunidad_30 = int(df_validas["aporte_admin_30"].sum())
    pago_propietarios_60 = int(df_validas["pago_propietario_60"].sum())
    multas_clp = int(df_validas["multa_sobreestadia"].sum())
    compensaciones_clp = int(df_res["compensacion_cliente"].sum())

    # KPI 3: Duracion promedio de estadias efectivas (min)
    n_utilizadas = len(df_utilizadas)
    if n_utilizadas > 0:
        dur_efectiva_serie = df_utilizadas["minutos_reales_usados"] + df_utilizadas["minutos_sobreestadia"]
        kpi3_duracion_prom = round(float(dur_efectiva_serie.mean()), 1)
        ahorro_serie = (df_utilizadas["duracion_reservada_min"] - df_utilizadas["minutos_reales_usados"]).clip(lower=0)
        ahorro_prom = round(float(ahorro_serie.mean()), 1)
    else:
        kpi3_duracion_prom = 0.0
        ahorro_prom = 0.0

    # KPI 4: Tasa de cancelacion (%)
    canceladas_total = len(df_canceladas)
    canceladas_dueno = int((df_canceladas["compensacion_cliente"] > 0).sum())
    kpi4_cancelacion = round((canceladas_total / float(total_reservas)) * 100.0, 2)

    # KPI 5: Frecuencia de contingencias operativas (%)
    cond_reasig = df_res["estacionamiento_original"].fillna("").astype(str).str.strip() != ""
    cond_sobre = (df_res["minutos_sobreestadia"] > 0) | (df_res["estado"] == "SOBREESTADIA")
    cond_comp = df_res["compensacion_cliente"] > 0
    cond_contingencia = cond_reasig | cond_sobre | cond_comp

    contingencias_total = int(cond_contingencia.sum())
    reasignaciones_cnt = int(cond_reasig.sum())
    sobreestadias_cnt = int(cond_sobre.sum())
    kpi5_contingencias = round((contingencias_total / float(total_reservas)) * 100.0, 2)

    return {
        "kpi1_utilizacion_pct": kpi1_utilizacion,
        "kpi2_ingresos_clp": kpi2_ingresos,
        "kpi3_duracion_prom_min": kpi3_duracion_prom,
        "kpi4_tasa_cancelacion_pct": kpi4_cancelacion,
        "kpi5_frecuencia_contingencias_pct": kpi5_contingencias,
        "minutos_ocupados": minutos_ocupados,
        "capacidad_ofrecida_min": capacidad_ofrecida_min,
        "dias_habiles": dias_habiles,
        "lotes_con_oferta": lotes_con_oferta,
        "theta": theta_actual,
        "total_reservas": total_reservas,
        "reservas_validas": len(df_validas),
        "reservas_utilizadas": n_utilizadas,
        "canceladas_total": canceladas_total,
        "canceladas_dueno": canceladas_dueno,
        "contingencias_total": contingencias_total,
        "reasignaciones_recambio": reasignaciones_cnt,
        "sobreestadias_cnt": sobreestadias_cnt,
        "aporte_comunidad_30": aporte_comunidad_30,
        "pago_propietarios_60": pago_propietarios_60,
        "multas_sobreestadia_clp": multas_clp,
        "compensaciones_clp": compensaciones_clp,
        "ahorro_promedio_ley_min": ahorro_prom,
    }


def generar_interpretacion_antes_despues(antes: Dict[str, Any], despues: Dict[str, Any]) -> List[str]:
    """Construye la interpretacion tecnica y de negocio comparando el estado ANTES vs DESPUES."""
    conclusiones: List[str] = []
    d_util = round(despues["kpi1_utilizacion_pct"] - antes["kpi1_utilizacion_pct"], 2)
    d_ing = despues["kpi2_ingresos_clp"] - antes["kpi2_ingresos_clp"]
    d_dur = round(despues["kpi3_duracion_prom_min"] - antes["kpi3_duracion_prom_min"], 1)
    d_canc = round(despues["kpi4_tasa_cancelacion_pct"] - antes["kpi4_tasa_cancelacion_pct"], 2)
    d_cont = round(despues["kpi5_frecuencia_contingencias_pct"] - antes["kpi5_frecuencia_contingencias_pct"], 2)

    if d_util == 0 and d_ing == 0 and d_dur == 0 and d_canc == 0 and d_cont == 0:
        return [
            "Aun no se registran diferencias respecto a la fotografia inicial. Ejecuta una operacion valida (crear reserva, check-out, sobreestadia, emergencia 'Llegue antes', cambio de umbral theta o carga de otro historial) para verificar el efecto automatico en KPIs y graficos."
        ]

    if despues["theta"] != antes["theta"]:
        conclusiones.append(
            f"1. Cambio en Regla de Oferta (Umbral theta: {antes['theta']:.2f} -> {despues['theta']:.2f}): "
            f"La capacidad ofrecida en el periodo paso de {antes['capacidad_ofrecida_min']:,} a {despues['capacidad_ofrecida_min']:,} minutos "
            f"({despues['lotes_con_oferta']} lotes habilitados), moviendo la Utilizacion en {d_util:+.2f} puntos porcentuales. "
            f"Utilidad para decidir: permite a la administracion equilibrar mayor ingreso potencial (theta menor) frente a menor riesgo de retorno anticipado (theta mayor)."
        )
    elif d_util != 0:
        conclusiones.append(
            f"1. Efecto en Utilizacion de Capacidad ({d_util:+.2f} pp): "
            f"Los minutos ocupados pasaron de {antes['minutos_ocupados']:,} a {despues['minutos_ocupados']:,} min sobre un denominador fijo de "
            f"{despues['capacidad_ofrecida_min']:,} min ofrecidos. "
            f"Utilidad para decidir: si la utilizacion supera el 65% en horas punta, conviene incentivar a propietarios inactivos a confirmar su semana."
        )

    if d_ing != 0:
        d_com = despues["aporte_comunidad_30"] - antes["aporte_comunidad_30"]
        d_prop = despues["pago_propietarios_60"] - antes["pago_propietarios_60"]
        conclusiones.append(
            f"2. Impacto Economico y Ley 20.967 ({d_ing:+,} CLP): "
            f"La recaudacion total vario a ${despues['kpi2_ingresos_clp']:,}, generando una variacion directa de "
            f"${d_prop:+,} para propietarios (60%) y ${d_com:+,} para el fondo de gastos comunes del edificio (30%). "
            f"Utilidad para decidir: cuantifica en tiempo real la rebaja efectiva en gastos comunes de la comunidad."
        )

    if d_dur != 0:
        conclusiones.append(
            f"3. Duracion Promedio de Estadia ({d_dur:+.1f} min): "
            f"El promedio paso de {antes['kpi3_duracion_prom_min']:.1f} a {despues['kpi3_duracion_prom_min']:.1f} min/estadia "
            f"(ahorro promedio al cliente por cobro al minuto Ley 20.967: {despues['ahorro_promedio_ley_min']:.1f} min). "
            f"Utilidad para decidir: permite calibrar si predominan tramites cortos o jornadas medias en el centro de Puerto Montt."
        )

    if d_canc != 0:
        conclusiones.append(
            f"4. Variacion en Tasa de Cancelacion ({d_canc:+.2f} pp): "
            f"Paso de {antes['kpi4_tasa_cancelacion_pct']:.2f}% a {despues['kpi4_tasa_cancelacion_pct']:.2f}% "
            f"({despues['canceladas_total']} de {despues['total_reservas']} reservas). "
            f"Utilidad para decidir: si supera el 15%, la administracion puede exigir confirmacion previa de llegada 30 min antes."
        )

    if d_cont != 0 or despues["reasignaciones_recambio"] != antes["reasignaciones_recambio"]:
        conclusiones.append(
            f"5. Gestion de Contingencias y Cola de Recambio ({d_cont:+.2f} pp): "
            f"Las contingencias registran {despues['contingencias_total']} casos ({despues['reasignaciones_recambio']} absorbidos por "
            f"Estacionamientos de Recambio y {despues['sobreestadias_cnt']} con sobreestadia x5). "
            f"Utilidad para decidir: demuestra que el pool de recambio protege tanto la prioridad absoluta del propietario (RN01) como la continuidad del servicio al cliente sin perder ingresos."
        )

    return conclusiones


def renderizar_dashboard_entrega3(motor: MotorSIGE) -> None:
    """Renderiza el Dashboard Operacional y Economico completo (Producto 3 - Entrega Final)."""
    st.subheader("Producto 3: Dashboard Operacional y Economico Dinamico")

    # Convertir estado actual en memoria / CSV a DataFrames frescos en tiempo real
    df_est = pd.DataFrame([e.to_dict() for e in motor.estacionamientos])
    df_res = pd.DataFrame([r.to_dict() for r in motor.reservas])
    df_evt = pd.DataFrame([ev.to_dict() for ev in motor.eventos])

    # Conteo por origen de datos para distinguir datos ficticios, en vivo y observaciones Hito 1
    n_ficticias = int(df_res["origen_dato"].astype(str).str.startswith("FICTICIO").sum()) if not df_res.empty else 0
    n_vivo = int((df_res["origen_dato"] == "OPERACION_VIVO").sum()) if not df_res.empty else 0

    with st.expander("Objetivo del Dashboard y Trazabilidad de Fuentes de Datos (Originales vs. Ficticios vs. En Vivo)", expanded=False):
        st.markdown(
            f"""
            **Objetivo Operacional y Economico:** Monitorear en tiempo real el aprovechamiento de los 50 estacionamientos
            del edificio residencial en Puerto Montt bajo la regla probabilistica $\\theta = {motor.theta:.2f}$, auditar la liquidacion
            exacta por minuto segun la **Ley N 20.967** (\\$25/min base, \\$125/min en sobreestadia y reparto 60/30/5/5) y evaluar la
            efectividad de la **Cola de Recambio** ante contingencias para apoyar decisiones de administracion.

            **Distincion Explicita de Fuentes de Datos:**
            1. **Observaciones Originales (Hito 1 — `data/dataset_historico_hito1.csv`):** **720 registros empiricos** (20 dias habiles x 36 bloques, 50 estacionamientos `E01`-`E50`, 15.289 bloques libres). Alimentan las probabilidades historicas y el denominador de capacidad ofrecida, sin mezclarse con reservas simuladas.
            2. **Historial Ficticio Identificado (`origen_dato = FICTICIO_SIMULADO` / `FICTICIO_CARGADO_CSV`):** **{n_ficticias} reservas** simuladas coherentemente con las reglas de negocio (escenario activo: `{motor.config.get('escenario_historial', 'escenario_base')}`).
            3. **Operaciones Reales en Vivo (`origen_dato = OPERACION_VIVO`):** **{n_vivo} reservas** creadas o modificadas directamente por usuarios autenticados en la aplicacion.
            """
        )

    # =========================================================================
    # BARRA DE FILTROS DINAMICOS
    # =========================================================================
    if not df_res.empty:
        df_res["fecha_dt"] = pd.to_datetime(df_res["fecha"], errors="coerce").dt.date
        min_date = df_res["fecha_dt"].dropna().min() or date.today()
        max_date = df_res["fecha_dt"].dropna().max() or date.today()
    else:
        min_date = date.today() - timedelta(days=30)
        max_date = date.today()

    f_col1, f_col2, f_col3, f_col4 = st.columns([1.2, 1.1, 1.0, 1.1])
    with f_col1:
        rango_fechas = st.date_input(
            "Filtro por Periodo (Desde - Hasta)",
            value=(min_date, max_date),
            key="dash_filtro_fechas",
        )
        if isinstance(rango_fechas, (list, tuple)) and len(rango_fechas) == 2:
            f_ini, f_fin = rango_fechas[0], rango_fechas[1]
        elif isinstance(rango_fechas, (list, tuple)) and len(rango_fechas) == 1:
            f_ini = f_fin = rango_fechas[0]
        else:
            f_ini = f_fin = rango_fechas

    with f_col2:
        filtro_origen = st.selectbox(
            "Filtro por Origen del Dato",
            [
                "Todos (Historial Ficticio + En Vivo)",
                "Solo Historial Ficticio (FICTICIO_*)",
                "Solo Operaciones Reales (OPERACION_VIVO)",
            ],
            key="dash_filtro_origen",
        )

    with f_col3:
        filtro_perfil = st.selectbox(
            "Perfil de Propietario",
            ["Todos", "PUNTUAL", "IRREGULAR"],
            key="dash_filtro_perfil",
        )

    with f_col4:
        estados_posibles = ["CONFIRMADA", "EN_CURSO", "FINALIZADA", "SOBREESTADIA", "CANCELADA"]
        filtro_estados = st.multiselect(
            "Estados Incluidos",
            estados_posibles,
            default=estados_posibles,
            key="dash_filtro_estados",
        )

    # Filtrar estacionamientos segun perfil
    if filtro_perfil == "Todos":
        est_filtrados = motor.estacionamientos
    else:
        est_filtrados = [e for e in motor.estacionamientos if e.perfil_regularidad == filtro_perfil]
    spots_validos_filtro = {e.id_estacionamiento for e in est_filtrados}

    # Filtrar DataFrame de reservas
    if not df_res.empty:
        mask = (
            (df_res["fecha_dt"] >= f_ini)
            & (df_res["fecha_dt"] <= f_fin)
            & (df_res["id_estacionamiento"].isin(spots_validos_filtro))
            & (df_res["estado"].isin(filtro_estados if filtro_estados else estados_posibles))
        )
        if filtro_origen.startswith("Solo Historial"):
            mask = mask & df_res["origen_dato"].astype(str).str.startswith("FICTICIO")
        elif filtro_origen.startswith("Solo Operaciones"):
            mask = mask & (df_res["origen_dato"] == "OPERACION_VIVO")
        df_filtrado = df_res[mask].copy()
    else:
        df_filtrado = pd.DataFrame()

    # =========================================================================
    # CALCULO Y VISUALIZACION DE LOS 5 KPIs OFICIALES
    # =========================================================================
    kpis_actuales = calcular_cinco_kpis(
        df_filtrado, est_filtrados, f_ini, f_fin, theta_actual=motor.theta
    )
    snap_antes = st.session_state.get("dash_snapshot_antes")

    def _delta_str(clave: str, sufijo: str = "", es_entero: bool = False) -> str | None:
        if not snap_antes:
            return None
        dif = kpis_actuales[clave] - snap_antes[clave]
        if abs(dif) < 1e-6:
            return f"0{sufijo} (sin cambio)"
        if es_entero:
            return f"{int(dif):+,}{sufijo}"
        return f"{dif:+.2f}{sufijo}"

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric(
        "KPI 1: Utilizacion Capacidad",
        f"{kpis_actuales['kpi1_utilizacion_pct']:.2f}%",
        delta=_delta_str("kpi1_utilizacion_pct", " pp"),
    )
    k2.metric(
        "KPI 2: Ingresos Brutos",
        f"${kpis_actuales['kpi2_ingresos_clp']:,}",
        delta=_delta_str("kpi2_ingresos_clp", " CLP", es_entero=True),
    )
    k3.metric(
        "KPI 3: Duracion Promedio",
        f"{kpis_actuales['kpi3_duracion_prom_min']:.1f} min",
        delta=_delta_str("kpi3_duracion_prom_min", " min"),
    )
    k4.metric(
        "KPI 4: Tasa de Cancelacion",
        f"{kpis_actuales['kpi4_tasa_cancelacion_pct']:.2f}%",
        delta=_delta_str("kpi4_tasa_cancelacion_pct", " pp"),
        delta_color="inverse",
    )
    k5.metric(
        "KPI 5: Frec. Contingencias",
        f"{kpis_actuales['kpi5_frecuencia_contingencias_pct']:.2f}%",
        delta=_delta_str("kpi5_frecuencia_contingencias_pct", " pp"),
        delta_color="off",
    )

    st.caption(
        f"Periodo evaluado: {f_ini.isoformat()} a {f_fin.isoformat()} ({kpis_actuales['dias_habiles']} dias habiles) | "
        f"Registros evaluados: {kpis_actuales['total_reservas']} reservas | "
        f"Aporte 30% Comunidad: ${kpis_actuales['aporte_comunidad_30']:,} | "
        f"Pago 60% Propietarios: ${kpis_actuales['pago_propietarios_60']:,} | "
        f"Reasignaciones por Cola de Recambio: {kpis_actuales['reasignaciones_recambio']}"
    )

    with st.expander("Ver Definicion Tecnica de los 5 KPIs (Formula, Unidad, Numerador, Denominador y Fuente)", expanded=False):
        tabla_definicion_kpis = pd.DataFrame(
            [
                {
                    "KPI": "1. Utilizacion de Capacidad Ofrecida",
                    "Valor Actual": f"{kpis_actuales['kpi1_utilizacion_pct']:.2f}%",
                    "Unidad": "Porcentaje (%)",
                    "Formula": "(Minutos Reales Ocupados / Minutos Totales Ofrecidos segun theta) x 100",
                    "Numerador y Denominador en el Periodo": (
                        f"Num: {kpis_actuales['minutos_ocupados']:,} min ocupados | "
                        f"Den: {kpis_actuales['capacidad_ofrecida_min']:,} min ({kpis_actuales['dias_habiles']} dias habiles x {kpis_actuales['lotes_con_oferta']} lotes con oferta theta={motor.theta:.2f})"
                    ),
                    "Fuente de Datos": "reservas.csv + estacionamientos.csv + dataset_historico_hito1.csv",
                },
                {
                    "KPI": "2. Ingresos Operacionales Ley 20.967",
                    "Valor Actual": f"${kpis_actuales['kpi2_ingresos_clp']:,} CLP",
                    "Unidad": "Pesos Chilenos (CLP $)",
                    "Formula": "Suma(Minutos Base x $25 + Minutos Sobreestadia x $125)",
                    "Numerador y Denominador en el Periodo": (
                        f"Acumulado sobre {kpis_actuales['reservas_validas']} reservas no canceladas "
                        f"(60% Duenos: ${kpis_actuales['pago_propietarios_60']:,} | 30% Comunidad: ${kpis_actuales['aporte_comunidad_30']:,} | Multas x5: ${kpis_actuales['multas_sobreestadia_clp']:,})"
                    ),
                    "Fuente de Datos": "reservas.csv (monto_base, multa_sobreestadia, monto_total)",
                },
                {
                    "KPI": "3. Duracion Promedio de Estadias",
                    "Valor Actual": f"{kpis_actuales['kpi3_duracion_prom_min']:.1f} min",
                    "Unidad": "Minutos / estadia (min)",
                    "Formula": "Suma(Minutos Base + Minutos Sobreestadia) / N_Reservas_Efectivas",
                    "Numerador y Denominador en el Periodo": (
                        f"Den: {kpis_actuales['reservas_utilizadas']} reservas utilizadas (excluye canceladas). "
                        f"Ahorro medio al cliente por cobro al minuto: {kpis_actuales['ahorro_promedio_ley_min']:.1f} min"
                    ),
                    "Fuente de Datos": "reservas.csv (minutos_reales_usados, minutos_sobreestadia)",
                },
                {
                    "KPI": "4. Tasa de Cancelacion",
                    "Valor Actual": f"{kpis_actuales['kpi4_tasa_cancelacion_pct']:.2f}%",
                    "Unidad": "Porcentaje (%)",
                    "Formula": "(N_Reservas_Canceladas / N_Reservas_Totales_Creadas) x 100",
                    "Numerador y Denominador en el Periodo": (
                        f"Num: {kpis_actuales['canceladas_total']} canceladas ({kpis_actuales['canceladas_dueno']} por retorno de dueno sin recambio) | "
                        f"Den: {kpis_actuales['total_reservas']} reservas totales"
                    ),
                    "Fuente de Datos": "reservas.csv (estado='CANCELADA') + historial_eventos.csv",
                },
                {
                    "KPI": "5. Frecuencia de Contingencias",
                    "Valor Actual": f"{kpis_actuales['kpi5_frecuencia_contingencias_pct']:.2f}%",
                    "Unidad": "Porcentaje (%)",
                    "Formula": "(N_Reservas_Con_Reasignacion_Sobreestadia_o_Compensacion / N_Reservas_Totales) x 100",
                    "Numerador y Denominador en el Periodo": (
                        f"Num: {kpis_actuales['contingencias_total']} contingencias ({kpis_actuales['reasignaciones_recambio']} reasignadas a Recambio, "
                        f"{kpis_actuales['sobreestadias_cnt']} sobreestadias) | Den: {kpis_actuales['total_reservas']} reservas"
                    ),
                    "Fuente de Datos": "reservas.csv + historial_eventos.csv",
                },
            ]
        )
        st.dataframe(tabla_definicion_kpis, use_container_width=True, hide_index=True)

    # =========================================================================
    # SUB-PESTANAS DEL DASHBOARD: 3 GRAFICOS | PRUEBA ANTES/DESPUES | CARGAR HISTORIAL
    # =========================================================================
    tab_graf, tab_prueba, tab_hist = st.tabs([
        "Tres Graficos Dinamicos",
        "Prueba Antes / Despues e Interpretacion",
        "Cargar o Cambiar Historial Ficticio (CSV)",
    ])

    # -------------------------------------------------------------------------
    # 1. TRES GRAFICOS PERTINENTES (ALTAIR)
    # -------------------------------------------------------------------------
    with tab_graf:
        if df_filtrado.empty:
            st.warning("No hay registros que coincidan con los filtros seleccionados para graficar.")
        else:
            # GRAFICO 1: Serie Temporal de Ingresos y Reparto (Distinguiendo Ficticio vs En Vivo)
            st.markdown("#### Grafico 1: Evolucion Diaria de Ingresos y Origen de Datos (CLP $)")
            df_ing_dia = (
                df_filtrado[df_filtrado["estado"] != "CANCELADA"]
                .groupby(["fecha", "origen_dato"], as_index=False)
                .agg(
                    Ingreso_Total=("monto_total", "sum"),
                    Propietarios_60=("pago_propietario_60", "sum"),
                    Comunidad_30=("aporte_admin_30", "sum"),
                    Multas_Sobreestadia=("multa_sobreestadia", "sum"),
                    Reservas=("id_reserva", "count"),
                )
            )
            if not df_ing_dia.empty:
                chart_1 = (
                    alt.Chart(df_ing_dia)
                    .mark_bar()
                    .encode(
                        x=alt.X("fecha:N", title="Fecha de Operacion", sort="ascending"),
                        y=alt.Y("Ingreso_Total:Q", title="Ingresos Brutos (CLP $)"),
                        color=alt.Color(
                            "origen_dato:N",
                            title="Origen del Dato",
                            scale=alt.Scale(
                                domain=["FICTICIO_SIMULADO", "FICTICIO_CARGADO_CSV", "OPERACION_VIVO"],
                                range=["#475569", "#0284c7", "#16a34a"],
                            ),
                        ),
                        tooltip=[
                            alt.Tooltip("fecha:N", title="Fecha"),
                            alt.Tooltip("origen_dato:N", title="Origen"),
                            alt.Tooltip("Reservas:Q", title="Reservas Validas"),
                            alt.Tooltip("Ingreso_Total:Q", title="Ingreso Total ($)", format=","),
                            alt.Tooltip("Propietarios_60:Q", title="60% Propietarios ($)", format=","),
                            alt.Tooltip("Comunidad_30:Q", title="30% Comunidad ($)", format=","),
                            alt.Tooltip("Multas_Sobreestadia:Q", title="Multas x5 ($)", format=","),
                        ],
                    )
                    .properties(height=290)
                )
                st.altair_chart(chart_1, use_container_width=True)
            else:
                st.write("Sin reservas con ingreso en el rango seleccionado.")

            g_col2, g_col3 = st.columns(2)

            # GRAFICO 2: Ocupacion por Bloque Horario vs Capacidad Observada Original (Hito 1)
            with g_col2:
                st.markdown("#### Grafico 2: Demanda Horaria vs. Observacion Original Hito 1")
                conteo_bloques = {b: 0 for b in BLOQUES_30_MIN}
                df_no_canc = df_filtrado[df_filtrado["estado"] != "CANCELADA"]
                n_dias_muestra = max(1, df_no_canc["fecha"].nunique())

                for _, r_row in df_no_canc.iterrows():
                    try:
                        for b in bloques_en_rango(str(r_row["hora_inicio"]), str(r_row["hora_fin"])):
                            conteo_bloques[b] = conteo_bloques.get(b, 0) + 1
                    except Exception:
                        pass

                ruta_prob = os.path.join(motor.data_dir, "probabilidades_bloques.csv")
                df_prob = pd.read_csv(ruta_prob) if os.path.exists(ruta_prob) else pd.DataFrame()

                filas_horarias = []
                for b in BLOQUES_30_MIN:
                    demanda_prom = round(conteo_bloques[b] / float(n_dias_muestra), 2)
                    libres_hito1 = 0.0
                    if not df_prob.empty and "Hora" in df_prob.columns:
                        sub = df_prob[df_prob["Hora"] == b]
                        if not sub.empty:
                            libres_hito1 = float(sub["Promedio_Libres_50"].iloc[0])
                    filas_horarias.append(
                        {
                            "Bloque": b,
                            "Serie": "Observacion Hito 1: Lotes Libres Promedio",
                            "Estacionamientos": libres_hito1,
                        }
                    )
                    filas_horarias.append(
                        {
                            "Bloque": b,
                            "Serie": "Demanda Filtrada: Reservas Promedio / Dia",
                            "Estacionamientos": demanda_prom,
                        }
                    )
                df_horaria = pd.DataFrame(filas_horarias)
                chart_2 = (
                    alt.Chart(df_horaria)
                    .mark_line(point=True)
                    .encode(
                        x=alt.X("Bloque:N", sort=BLOQUES_30_MIN, title="Bloque Horario (30 min)"),
                        y=alt.Y("Estacionamientos:Q", title="N de Estacionamientos"),
                        color=alt.Color("Serie:N", legend=alt.Legend(orient="bottom")),
                        tooltip=["Bloque:N", "Serie:N", "Estacionamientos:Q"],
                    )
                    .properties(height=300)
                )
                st.altair_chart(chart_2, use_container_width=True)

            # GRAFICO 3: Rotacion Equitativa por Estacionamiento y Tipos de Resultado/Contingencia
            with g_col3:
                st.markdown("#### Grafico 3: Equidad de Rotacion y Contingencias")
                df_uso_lotes = (
                    df_filtrado.groupby("id_estacionamiento", as_index=False)
                    .agg(
                        Asignaciones=("id_reserva", "count"),
                        Ingresos_Lote=("monto_total", "sum"),
                    )
                    .sort_values("Asignaciones", ascending=False)
                    .head(20)
                )
                map_recambio = {
                    e.id_estacionamiento: ("En Cola de Recambio" if e.en_recambio else "Prioridad Principal")
                    for e in motor.estacionamientos
                }
                df_uso_lotes["Estado_Rotacion"] = df_uso_lotes["id_estacionamiento"].map(map_recambio)

                chart_3 = (
                    alt.Chart(df_uso_lotes)
                    .mark_bar()
                    .encode(
                        x=alt.X("id_estacionamiento:N", sort="-y", title="Estacionamiento (Top 20 activos)"),
                        y=alt.Y("Asignaciones:Q", title="Reservas Asignadas en Periodo"),
                        color=alt.Color(
                            "Estado_Rotacion:N",
                            title="Cola Rotacion",
                            legend=alt.Legend(orient="bottom"),
                        ),
                        tooltip=[
                            alt.Tooltip("id_estacionamiento:N", title="Lote"),
                            alt.Tooltip("Asignaciones:Q", title="N Asignaciones"),
                            alt.Tooltip("Ingresos_Lote:Q", title="Ingresos Generados ($)", format=","),
                            alt.Tooltip("Estado_Rotacion:N", title="Estado Cola"),
                        ],
                    )
                    .properties(height=300)
                )
                st.altair_chart(chart_3, use_container_width=True)

    # -------------------------------------------------------------------------
    # 2. PRUEBA ANTES / DESPUES E INTERPRETACION EN VIVO
    # -------------------------------------------------------------------------
    with tab_prueba:
        st.markdown("#### Demostracion Funcional: Prueba Antes / Despues en Tiempo Real")
        p_c1, p_c2 = st.columns([1, 1])
        with p_c1:
            if st.button("1. Capturar Valores Iniciales (ANTES)", type="primary", use_container_width=True, key="btn_cap_antes"):
                copia = dict(kpis_actuales)
                copia["capturado_en"] = obtener_ahora_chile().strftime("%Y-%m-%d %H:%M:%S")
                st.session_state["dash_snapshot_antes"] = copia
                st.success(f"Fotografia ANTES capturada a las {copia['capturado_en']}. Ahora realiza una operacion abajo o en cualquier rol.")
                st.rerun()
        with p_c2:
            if st.button("Reiniciar Fotografia Antes/Despues", use_container_width=True, key="btn_clear_antes"):
                st.session_state.pop("dash_snapshot_antes", None)
                st.rerun()

        st.markdown("##### 2. Ejecutar Operacion Valida Directa (o realizarla desde Cliente / Porteria / Propietario)")
        accion_demo = st.selectbox(
            "Selecciona una operacion en vivo para comprobar el cambio automatico en KPIs y graficos:",
            [
                "A. Crear nueva reserva valida en el proximo dia habil (10:00 a 13:00)",
                "B. Registrar salida QR con 25 min de sobreestadia (multa x5 = $125/min) en reserva activa",
                "C. Activar emergencia 'Llegue antes' en estacionamiento con reserva activa (reasignacion a Recambio)",
                "D. Cancelar una reserva activa (verificar aumento en Tasa de Cancelacion)",
                "E. Cambiar Umbral Theta de oferta (recalibrar denominador de Capacidad Ofrecida)",
            ],
            key="sel_accion_demo_dash",
        )

        if accion_demo.startswith("E."):
            th_demo = st.select_slider(
                "Nuevo valor de Umbral Theta:",
                options=[0.60, 0.70, 0.80, 0.90, 0.95],
                value=0.70 if abs(motor.theta - 0.80) < 0.01 else 0.80,
                key="sl_theta_demo_dash",
            )
        else:
            th_demo = motor.theta

        if st.button("Ejecutar Operacion y Actualizar Dashboard en Vivo", key="btn_exec_demo_dash"):
            ahora_cl = obtener_ahora_chile()
            prox_dia = ahora_cl.date() + timedelta(days=1)
            while prox_dia.weekday() >= 5:
                prox_dia += timedelta(days=1)

            if accion_demo.startswith("A."):
                ok, msg, _ = motor.cliente_crear_reserva(
                    cliente="Cliente Demostracion Dashboard",
                    patente="DEMO-99",
                    fecha=prox_dia.isoformat(),
                    hora_inicio="10:00",
                    hora_fin="13:00",
                    usuario_cliente="admin_demo",
                )
            elif accion_demo.startswith("B."):
                candidatas = [r for r in motor.reservas if r.estado in ("EN_CURSO", "CONFIRMADA", "SOBREESTADIA")]
                if candidatas:
                    r_sel = candidatas[-1]
                    ok, msg = motor.cliente_procesar_qr_porteria(
                        r_sel.codigo_qr,
                        accion="CHECK_OUT",
                        minutos_reales=r_sel.duracion_reservada_min + 25,
                    )
                else:
                    ok, msg = False, "No hay reservas activas para hacer Check-out. Crea primero una con la Opcion A."
            elif accion_demo.startswith("C."):
                candidatas = [r for r in motor.reservas if r.estado in ("CONFIRMADA", "EN_CURSO")]
                if candidatas:
                    r_sel = candidatas[-1]
                    ok, msg = motor.propietario_bloquear_o_llegue_antes(
                        spot_id=r_sel.id_estacionamiento,
                        fecha=r_sel.fecha,
                        hora_inicio_bloqueo="06:00",
                        hora_fin_bloqueo="23:30",
                        es_emergencia_llegue_antes=True,
                    )
                else:
                    ok, msg = False, "No hay reservas activas para reubicar. Crea primero una con la Opcion A."
            elif accion_demo.startswith("D."):
                candidatas = [r for r in motor.reservas if r.estado in ("CONFIRMADA", "EN_CURSO")]
                if candidatas:
                    ok, msg = motor.cliente_cancelar_o_liberar_reserva(candidatas[-1].id_reserva, None)
                else:
                    ok, msg = False, "No hay reservas activas para cancelar. Crea primero una con la Opcion A."
            else:
                ok, msg = motor.admin_actualizar_umbral_theta(float(th_demo))

            if ok:
                st.session_state["dash_ultimo_mensaje_op"] = msg
                # Ampliar filtro de fechas si se creo una reserva futura fuera del rango actual
                st.session_state.pop("dash_filtro_fechas", None)
                st.rerun()
            else:
                st.error(msg)

        if "dash_ultimo_mensaje_op" in st.session_state:
            st.success(st.session_state["dash_ultimo_mensaje_op"])

        snap_antes = st.session_state.get("dash_snapshot_antes")
        if snap_antes:
            st.markdown(f"##### 3. Verificacion de Cambios (ANTES [{snap_antes['capturado_en']}] vs. DESPUES [Actual])")
            df_comp = pd.DataFrame(
                [
                    {
                        "Indicador (KPI)": "KPI 1: Utilizacion de Capacidad Ofrecida (%)",
                        "Valor Inicial (ANTES)": f"{snap_antes['kpi1_utilizacion_pct']:.2f}%",
                        "Valor Actual (DESPUES)": f"{kpis_actuales['kpi1_utilizacion_pct']:.2f}%",
                        "Diferencia Verificada": f"{kpis_actuales['kpi1_utilizacion_pct'] - snap_antes['kpi1_utilizacion_pct']:+.2f} pp",
                    },
                    {
                        "Indicador (KPI)": "KPI 2: Ingresos Totales Ley 20.967 (CLP $)",
                        "Valor Inicial (ANTES)": f"${snap_antes['kpi2_ingresos_clp']:,}",
                        "Valor Actual (DESPUES)": f"${kpis_actuales['kpi2_ingresos_clp']:,}",
                        "Diferencia Verificada": f"${kpis_actuales['kpi2_ingresos_clp'] - snap_antes['kpi2_ingresos_clp']:+,}",
                    },
                    {
                        "Indicador (KPI)": "KPI 3: Duracion Promedio de Estadias (min)",
                        "Valor Inicial (ANTES)": f"{snap_antes['kpi3_duracion_prom_min']:.1f} min",
                        "Valor Actual (DESPUES)": f"{kpis_actuales['kpi3_duracion_prom_min']:.1f} min",
                        "Diferencia Verificada": f"{kpis_actuales['kpi3_duracion_prom_min'] - snap_antes['kpi3_duracion_prom_min']:+.1f} min",
                    },
                    {
                        "Indicador (KPI)": "KPI 4: Tasa de Cancelacion (%)",
                        "Valor Inicial (ANTES)": f"{snap_antes['kpi4_tasa_cancelacion_pct']:.2f}%",
                        "Valor Actual (DESPUES)": f"{kpis_actuales['kpi4_tasa_cancelacion_pct']:.2f}%",
                        "Diferencia Verificada": f"{kpis_actuales['kpi4_tasa_cancelacion_pct'] - snap_antes['kpi4_tasa_cancelacion_pct']:+.2f} pp",
                    },
                    {
                        "Indicador (KPI)": "KPI 5: Frecuencia de Contingencias (%)",
                        "Valor Inicial (ANTES)": f"{snap_antes['kpi5_frecuencia_contingencias_pct']:.2f}%",
                        "Valor Actual (DESPUES)": f"{kpis_actuales['kpi5_frecuencia_contingencias_pct']:.2f}%",
                        "Diferencia Verificada": f"{kpis_actuales['kpi5_frecuencia_contingencias_pct'] - snap_antes['kpi5_frecuencia_contingencias_pct']:+.2f} pp",
                    },
                ]
            )
            st.dataframe(df_comp, use_container_width=True, hide_index=True)

            st.markdown("##### 4. Interpretacion Ejecutiva y Utilidad para Toma de Decisiones")
            for linea_int in generar_interpretacion_antes_despues(snap_antes, kpis_actuales):
                st.write(linea_int)
        else:
            st.info("Presiona '1. Capturar Valores Iniciales (ANTES)' para registrar la linea base y comparar el efecto de tus operaciones.")

    # -------------------------------------------------------------------------
    # 3. GESTION Y CARGA DE OTRO HISTORIAL FICTICIO (CSV)
    # -------------------------------------------------------------------------
    with tab_hist:
        st.markdown("#### Cargar otro Archivo CSV de Historial Ficticio")
        up_csv = st.file_uploader(
            "Subir archivo CSV con otro historial ficticio (columnas minimas: id_estacionamiento, cliente, fecha, hora_inicio, hora_fin; opcionales: estado, minutos_reales_usados, minutos_sobreestadia)",
            type=["csv"],
            key="uploader_hist_ficticio",
        )
        modo_imp = st.radio(
            "Modo de incorporacion al sistema:",
            [
                "reemplazar_ficticio (Sustituir historial ficticio actual y mantener operaciones reales en vivo)",
                "fusionar (Agregar registros del CSV al historial actual)",
                "reemplazar_todo (Sustituir la totalidad de reservas por el CSV cargado)",
            ],
            key="radio_modo_hist",
        )
        if up_csv is not None:
            try:
                df_subido = pd.read_csv(up_csv)
                st.write(f"Vista previa del archivo cargado ({len(df_subido)} filas):")
                st.dataframe(df_subido.head(8), use_container_width=True)
                if st.button("Aplicar Historial CSV al Dashboard en Tiempo Real", type="primary", key="btn_apply_csv_hist"):
                    cod_modo = modo_imp.split(" ")[0].strip()
                    ok, msg = motor.importar_historial_ficticio_desde_df(df_subido, modo=cod_modo)
                    if ok:
                        st.session_state.pop("dash_filtro_fechas", None)
                        st.success(msg)
                        st.rerun()
                    else:
                        st.error(msg)
            except Exception as e:
                st.error(f"Error al leer el archivo CSV: {e}")

        st.divider()
        st.markdown("#### Alternar Escenarios Ficticios Preconfigurados o Descargar CSVs de Prueba")
        e_col1, e_col2 = st.columns([1.3, 1])
        with e_col1:
            esc_sel = st.selectbox(
                "Seleccionar escenario ficticio generador:",
                [
                    "escenario_base (Equilibrado: ~310 reservas/mes, ~$1M CLP, ~10% cancelacion)",
                    "escenario_alta_demanda (Alta ocupacion: ~490 reservas/mes, mas recambios y sobreestadias)",
                    "escenario_conservador (Demanda moderada: ~160 reservas/mes, alta puntualidad)",
                ],
                key="sel_esc_predef",
            )
            conservar_vivas = st.checkbox(
                "Mantener las operaciones reales en vivo (OPERACION_VIVO) al cambiar de escenario",
                value=True,
                key="chk_keep_live",
            )
            if st.button("Cargar Escenario Seleccionado", key="btn_load_preset_hist"):
                cod_e = esc_sel.split(" ")[0].strip()
                ok, msg = motor.cargar_escenario_ficticio(cod_e, conservar_operaciones_vivo=conservar_vivas)
                if ok:
                    st.session_state.pop("dash_filtro_fechas", None)
                    st.success(msg)
                    st.rerun()

        with e_col2:
            st.write("Descargar archivos CSV listos para probar la carga externa:")
            carpeta_fic = os.path.join(motor.data_dir, "historiales_ficticios")
            for nombre_f in [
                "historial_ficticio_base.csv",
                "historial_ficticio_alta_demanda.csv",
                "historial_ficticio_conservador.csv",
            ]:
                ruta_f = os.path.join(carpeta_fic, nombre_f)
                if os.path.exists(ruta_f):
                    with open(ruta_f, "rb") as fh:
                        st.download_button(
                            f"Descargar {nombre_f}",
                            data=fh,
                            file_name=nombre_f,
                            mime="text/csv",
                            key=f"dl_{nombre_f}",
                        )
