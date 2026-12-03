"""
Generador de datos semilla para SIGE (Entrega Final) a partir del dataset empirico real de la Solemne 1
(dataset_historico_hito1.csv: 720 registros, 20 dias habiles, 50 estacionamientos E01-E50).
Calcula:
- Fraccion historica de disponibilidad por bloque (06:00 a 23:30) para cada estacionamiento.
- Variacion de la hora de regreso del propietario (< 1.5h -> Puntual 30 min; >= 1.5h -> Irregular 60 min).
- Curva polinomial de grado 4 de la Tabla B.1 del informe:
  f(x) = 0.00407x^4 - 0.20420x^3 + 2.90174x^2 - 7.35067x - 22.31389
- Historial ficticio inicial coherente e identificado como 'FICTICIO_SIMULADO'.
"""

from __future__ import annotations
import csv
from datetime import datetime, timedelta, timezone
import os
import statistics
from typing import Dict, List, Tuple
from core.models import Estacionamiento, Reserva, EventoHistorial

BLOQUES_30_MIN: List[str] = [
    f"{h:02d}:{m:02d}" for h in range(6, 24) for m in (0, 30)
]

NOMBRES_PROPIETARIOS: List[str] = [
    "Claudio Gonzalez", "Sebastian Aro", "Martin Diaz", "Matias Soto", "Camila Vargas",
    "Javiera Munoz", "Valentina Rojas", "Francisca Perez", "Constanza Contreras", "Catalina Silva",
    "Diego Martinez", "Nicolas Sepulveda", "Matias Morales", "Alejandro Rodriguez", "Cristobal Lopez",
    "Fernanda Fuentes", "Isidora Hernandez", "Martina Torres", "Antonia Araya", "Sofia Flores",
    "Benjamin Espinoza", "Lucas Valenzuela", "Tomas Castillo", "Joaquin Tapia", "Maximiliano Reyes",
    "Daniela Gutierrez", "Macarena Castro", "Natalia Pizarro", "Carolina Alvarez", "Paulina Vasquez",
    "Rodrigo Sanchez", "Felipe Fernandez", "Ignacio Carrasco", "Gonzalo Gomez", "Pablo Cortes",
    "Andrea Herrera", "Lorena Nunez", "Claudia Jara", "Marcela Vergara", "Patricia Rivera",
    "Mauricio Figueroa", "Eduardo Riquelme", "Hernan Garcia", "Roberto Miranda", "Carlos Bravo",
    "Veronica Vera", "Monica Molina", "Cecilia Vega", "Paola Campos", "Beatriz Sandoval"
]


def obtener_ahora_chile() -> datetime:
    """Retorna la fecha y hora actual en zona horaria de Chile (America/Santiago / UTC-3)."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Santiago"))
    except Exception:
        return datetime.now(timezone(timedelta(hours=-3)))


def evaluar_curva_grado_4(hora_str: str) -> float:
    partes = hora_str.split(":")
    x = int(partes[0]) + (int(partes[1]) / 60.0)
    val = (
        0.00407 * (x ** 4)
        - 0.20420 * (x ** 3)
        + 2.90174 * (x ** 2)
        - 7.35067 * x
        - 22.31389
    )
    return round(val, 1)


def analizar_dataset_hito1(csv_dataset_path: str) -> Tuple[Dict[str, Dict[str, float]], Dict[str, Dict[str, float]]]:
    with open(csv_dataset_path, mode="r", encoding="utf-8") as f:
        rows = list(csv.reader(f))

    header = rows[0]
    data = rows[1:]
    spots = header[4:54]  # E01 .. E50
    days = [data[d : d + 36] for d in range(0, len(data), 36)]
    num_days = len(days)

    stats_por_est: Dict[str, Dict[str, float]] = {}
    prob_por_bloque: Dict[str, Dict[str, float]] = {}

    for idx, spot_id in enumerate(spots):
        col = 4 + idx
        free_blocks_total = sum(int(r[col]) for r in data)
        horas_dia = round((free_blocks_total * 0.5) / num_days, 2)

        ret_hours: List[float] = []
        for day in days:
            ones = [b for b in range(len(day)) if int(day[b][col]) == 1]
            if ones:
                ret_b = ones[-1] + 1
                ret_hours.append(6.0 + ret_b * 0.5)
        std_ret = round(statistics.pstdev(ret_hours), 2) if len(ret_hours) > 1 else 0.0

        probs: Dict[str, float] = {}
        for b_idx, hora in enumerate(BLOQUES_30_MIN):
            libres_bloque = sum(int(day[b_idx][col]) for day in days)
            probs[hora] = round(libres_bloque / float(num_days), 4)

        prob_por_bloque[spot_id] = probs
        stats_por_est[spot_id] = {
            "horas_dia": horas_dia,
            "std_regreso": std_ret,
            "bloques_libres_total": free_blocks_total,
        }

    return stats_por_est, prob_por_bloque


def calcular_ventana_ofrecida(
    probs: Dict[str, float], margen_bloques: int, theta: float = 0.80
) -> Tuple[str, str, List[str]]:
    ofrecidos: List[str] = []
    n = len(BLOQUES_30_MIN)
    for i, hora in enumerate(BLOQUES_30_MIN):
        if i + margen_bloques < n:
            cumple = all(
                probs[BLOQUES_30_MIN[k]] >= theta
                for k in range(i, i + 1 + margen_bloques)
            )
            if cumple:
                ofrecidos.append(hora)

    if not ofrecidos:
        return ("Sin oferta", "Sin oferta", [])

    inicio = ofrecidos[0]
    ultimo_idx = BLOQUES_30_MIN.index(ofrecidos[-1])
    fin = BLOQUES_30_MIN[min(ultimo_idx + 1, n - 1)]
    return (inicio, fin, ofrecidos)


def construir_estacionamientos_base(data_dir: str, theta: float = 0.80) -> List[Estacionamiento]:
    dataset_path = os.path.join(data_dir, "dataset_historico_hito1.csv")
    stats_por_est, prob_por_bloque = analizar_dataset_hito1(dataset_path)

    prob_csv_path = os.path.join(data_dir, "probabilidades_bloques.csv")
    with open(prob_csv_path, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Hora", "Promedio_Libres_50", "Curva_Grado_4"] + list(prob_por_bloque.keys()))
        for hora in BLOQUES_30_MIN:
            prom_libres = round(sum(prob_por_bloque[s][hora] for s in prob_por_bloque), 1)
            curva_val = evaluar_curva_grado_4(hora)
            row = [hora, prom_libres, curva_val] + [prob_por_bloque[s][hora] for s in prob_por_bloque]
            writer.writerow(row)

    estacionamientos: List[Estacionamiento] = []
    for idx in range(50):
        spot_id = f"E{idx + 1:02d}"
        st = stats_por_est[spot_id]
        std_ret = st["std_regreso"]
        es_puntual = std_ret < 1.5
        perfil = "PUNTUAL" if es_puntual else "IRREGULAR"
        margen_min = 30 if es_puntual else 60
        margen_bloques = 1 if es_puntual else 2

        inicio_of, fin_of, bloques_of = calcular_ventana_ofrecida(
            prob_por_bloque[spot_id], margen_bloques, theta=theta
        )
        confiabilidad = round(max(55.0, min(99.0, 100.0 - (std_ret * 14.0))), 1)
        piso = (idx // 8) + 1
        num_depto = piso * 100 + ((idx % 8) + 1)
        tiene_oferta = len(bloques_of) > 0
        estado_ini = "LIBRE" if tiene_oferta else "OCUPADO_DUENO"

        est = Estacionamiento(
            id_estacionamiento=spot_id,
            propietario=NOMBRES_PROPIETARIOS[idx],
            departamento=f"Depto {num_depto}",
            horas_libres_dia_hist=st["horas_dia"],
            desviacion_regreso_h=std_ret,
            perfil_regularidad=perfil,
            margen_seguridad_min=margen_min,
            indice_confiabilidad=confiabilidad,
            semana_confirmada=tiene_oferta,
            hora_inicio_ofrecida=inicio_of,
            hora_fin_ofrecida=fin_of,
            estado_actual=estado_ini,
            bloques_bloqueados="",
            veces_asignado=0,
            en_recambio=False,
            ingresos_acumulados=0,
        )
        estacionamientos.append(est)
    return estacionamientos


def generar_semilla_inicial(
    data_dir: str, theta: float = 0.80, escenario: str = "escenario_base"
) -> Tuple[List[Estacionamiento], List[Reserva], List[EventoHistorial]]:
    from core.history_generator import (
        generar_historial_ficticio_escenario,
        exportar_escenarios_ficticios_csv,
    )

    est_base = construir_estacionamientos_base(data_dir, theta=theta)
    exportar_escenarios_ficticios_csv(data_dir, est_base)
    hoy_cl = obtener_ahora_chile().date()
    estacionamientos, reservas, eventos = generar_historial_ficticio_escenario(
        est_base, escenario=escenario, fecha_hoy=hoy_cl
    )
    return estacionamientos, reservas, eventos
