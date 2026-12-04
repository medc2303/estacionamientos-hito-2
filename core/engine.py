"""
Motor Central de Reglas de Negocio SIGE (Entrega Final - Hito 3).
Integra:
- Validacion estricta de fechas y horas imposibles/pasadas (zona horaria Chile America/Santiago).
- Autenticacion por roles persistida en usuarios.csv.
- Codigos QR reales ISO/IEC 18004 y lectura en Porteria.
- Carga y reemplazo en caliente de historiales ficticios para el Dashboard Dinamico (Producto 3).
- Trazabilidad diferenciada entre 'FICTICIO_SIMULADO', 'FICTICIO_CARGADO_CSV' y 'OPERACION_VIVO'.
"""

from __future__ import annotations
from datetime import datetime
import os
from typing import Dict, List, Optional, Tuple, Any
import pandas as pd

from core.auth import GestorUsuariosCSV
from core.history_generator import (
    generar_historial_ficticio_escenario,
    convertir_dataframe_a_historial_ficticio,
    exportar_escenarios_ficticios_csv,
)
from core.models import (
    Usuario,
    Estacionamiento,
    Reserva,
    EventoHistorial,
    COMPENSACION_CONTINGENCIA,
)
from core.persistence import GestorPersistenciaCSV
from core.qr_utils import construir_payload_qr, extraer_id_reserva_desde_qr
from core.seed_data import (
    BLOQUES_30_MIN,
    analizar_dataset_hito1,
    calcular_ventana_ofrecida,
    construir_estacionamientos_base,
    obtener_ahora_chile,
)


TABLA_5_1_UMBRALES: Dict[str, Dict[str, Any]] = {
    "0.60": {"bloques_ofrecidos": 12889, "ingreso_posible": 8385000, "riesgo_2h": "14,0%"},
    "0.70": {"bloques_ofrecidos": 11544, "ingreso_posible": 7686000, "riesgo_2h": "11,8%"},
    "0.80": {"bloques_ofrecidos": 9388,  "ingreso_posible": 6285000, "riesgo_2h": "11,1%"},
    "0.90": {"bloques_ofrecidos": 4008,  "ingreso_posible": 2733000, "riesgo_2h": "9,4%"},
    "0.95": {"bloques_ofrecidos": 1688,  "ingreso_posible": 1189500, "riesgo_2h": "6,8%"},
}


def validar_formato_hora(hora_str: str) -> Tuple[bool, int]:
    try:
        partes = hora_str.strip().split(":")
        if len(partes) != 2:
            return False, -1
        hh = int(partes[0])
        mm = int(partes[1])
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            return False, -1
        return True, hh * 60 + mm
    except Exception:
        return False, -1


def hora_a_minutos(hora_str: str) -> int:
    ok, mins = validar_formato_hora(hora_str)
    if not ok:
        raise ValueError(f"Hora invalida: {hora_str}")
    return mins


def minutos_a_hora(minutos: int) -> str:
    h = max(0, min(23, minutos // 60))
    m = max(0, min(59, minutos % 60))
    return f"{h:02d}:{m:02d}"


def bloques_en_rango(hora_inicio: str, hora_fin: str) -> List[str]:
    ini_m = hora_a_minutos(hora_inicio)
    fin_m = hora_a_minutos(hora_fin)
    resultado: List[str] = []
    for b in BLOQUES_30_MIN:
        bm = hora_a_minutos(b)
        # Si la reserva empieza entre dos bloques (ej. 10:15), incluye el bloque que la contiene (10:00)
        if bm < fin_m and (bm + 30) > ini_m:
            resultado.append(b)
    return resultado


def rangos_se_superponen(ini1: str, fin1: str, ini2: str, fin2: str) -> bool:
    return max(hora_a_minutos(ini1), hora_a_minutos(ini2)) < min(
        hora_a_minutos(fin1), hora_a_minutos(fin2)
    )


class MotorSIGE:
    """Coordina todas las operaciones, autenticacion, validaciones, Dashboard y persistencia CSV."""

    def __init__(self, data_dir: str) -> None:
        self.data_dir = data_dir
        self.persistencia = GestorPersistenciaCSV(data_dir)
        self.gestor_usuarios = GestorUsuariosCSV(data_dir)
        dataset_path = os.path.join(data_dir, "dataset_historico_hito1.csv")
        self.stats_hist, self.prob_por_bloque = analizar_dataset_hito1(dataset_path)
        self.estacionamientos, self.reservas, self.eventos, self.config = (
            self.persistencia.cargar_todo()
        )
        # Asegurar que existan los 3 archivos CSV de historiales ficticios en data/historiales_ficticios/
        carpeta_fic = os.path.join(data_dir, "historiales_ficticios")
        if not os.path.exists(os.path.join(carpeta_fic, "historial_ficticio_base.csv")):
            exportar_escenarios_ficticios_csv(data_dir, self.estacionamientos)

    @property
    def theta(self) -> float:
        return float(self.config.get("theta", "0.80"))

    def recargar(self) -> None:
        self.gestor_usuarios.cargar_o_inicializar()
        self.estacionamientos, self.reservas, self.eventos, self.config = (
            self.persistencia.cargar_todo()
        )

    def guardar(self) -> None:
        self._sincronizar_estados_visuales()
        self.gestor_usuarios.guardar()
        self.persistencia.guardar_todo(
            self.estacionamientos, self.reservas, self.eventos, self.config
        )

    # =========================================================================
    # AUTENTICACION Y CUENTAS DE USUARIO (usuarios.csv)
    # =========================================================================
    def autenticar_usuario(self, username: str, password: str) -> Tuple[bool, str, Optional[Usuario]]:
        return self.gestor_usuarios.autenticar(username, password)

    def registrar_cuenta_usuario(
        self,
        username: str,
        password: str,
        rol: str,
        nombre_completo: str,
        id_estacionamiento: str = "-",
        patente_vehiculo: str = "-",
        creado_por_admin: bool = False,
    ) -> Tuple[bool, str, Optional[Usuario]]:
        rol_limpio = rol.strip().upper()
        if rol_limpio != "CLIENTE" and not creado_por_admin:
            return (
                False,
                "Restriccion de seguridad: Las cuentas de PROPIETARIO, PORTERIA y ADMIN "
                "solo pueden ser creadas desde una sesion de Administracion.",
                None,
            )

        ok, msg, usr = self.gestor_usuarios.registrar_usuario(
            username=username,
            password=password,
            rol=rol_limpio,
            nombre_completo=nombre_completo,
            id_estacionamiento=id_estacionamiento,
            patente_vehiculo=patente_vehiculo,
            estacionamientos_sistema=self.estacionamientos,
        )
        if ok and usr:
            origen_actor = "ADMIN" if creado_por_admin else "REGISTRO_PUBLICO"
            self._registrar_evento(
                tipo_evento="REGISTRO_USUARIO",
                rol_actor=origen_actor,
                id_estacionamiento=usr.id_estacionamiento,
                id_reserva="-",
                propietario=usr.nombre_completo if usr.rol == "PROPIETARIO" else "-",
                cliente=usr.nombre_completo if usr.rol == "CLIENTE" else "-",
                fecha_operacion=obtener_ahora_chile().date().isoformat(),
                hora_inicio="-",
                hora_fin="-",
                estado_resultante="ACTIVO",
                valor_operacion=0,
                detalle=f"Nueva cuenta creada en usuarios.csv por {origen_actor}: '{usr.username}' con rol {usr.rol}.",
                origen_dato="OPERACION_VIVO",
            )
            self.guardar()
        return ok, msg, usr

    # =========================================================================
    # CONSULTAS Y TRAZABILIDAD
    # =========================================================================
    def obtener_estacionamiento(self, spot_id: str) -> Optional[Estacionamiento]:
        for e in self.estacionamientos:
            if e.id_estacionamiento == spot_id:
                return e
        return None

    def obtener_reserva(self, res_id: str) -> Optional[Reserva]:
        limpio = extraer_id_reserva_desde_qr(res_id)
        for r in self.reservas:
            if r.id_reserva == limpio or r.codigo_qr == res_id.strip():
                return r
        return None

    def _siguiente_id_reserva(self) -> Tuple[int, str]:
        max_num = 1000
        for r in self.reservas:
            partes = r.id_reserva.split("-")
            if partes[-1].isdigit():
                max_num = max(max_num, int(partes[-1]))
        sig = max_num + 1
        return sig, f"RES-{sig}"

    def _registrar_evento(
        self,
        tipo_evento: str,
        rol_actor: str,
        id_estacionamiento: str,
        id_reserva: str,
        propietario: str,
        cliente: str,
        fecha_operacion: str,
        hora_inicio: str,
        hora_fin: str,
        estado_resultante: str,
        valor_operacion: int,
        detalle: str,
        origen_dato: str = "OPERACION_VIVO",
    ) -> EventoHistorial:
        nuevo_id = f"EVT-{len(self.eventos) + 1:04d}"
        ahora = obtener_ahora_chile().strftime("%Y-%m-%d %H:%M:%S")
        ev = EventoHistorial(
            id_evento=nuevo_id,
            fecha_hora_registro=ahora,
            tipo_evento=tipo_evento,
            rol_actor=rol_actor,
            id_estacionamiento=id_estacionamiento,
            id_reserva=id_reserva,
            propietario=propietario,
            cliente=cliente,
            fecha_operacion=fecha_operacion,
            hora_inicio=hora_inicio,
            hora_fin=hora_fin,
            estado_resultante=estado_resultante,
            valor_operacion=valor_operacion,
            detalle=detalle,
            origen_dato=origen_dato,
        )
        self.eventos.append(ev)
        return ev

    def _sincronizar_estados_visuales(self) -> None:
        for e in self.estacionamientos:
            if e.estado_actual == "BLOQUEADO" or e.bloques_bloqueados == "TODO":
                e.estado_actual = "BLOQUEADO"
                continue
            if not e.semana_confirmada or e.hora_inicio_ofrecida == "Sin oferta":
                e.estado_actual = "OCUPADO_DUENO"
                continue

            res_activas = [
                r
                for r in self.reservas
                if r.id_estacionamiento == e.id_estacionamiento
                and r.estado in ("CONFIRMADA", "EN_CURSO", "SOBREESTADIA")
            ]
            if any(r.estado == "SOBREESTADIA" for r in res_activas):
                e.estado_actual = "SOBREESTADIA"
            elif res_activas:
                e.estado_actual = "ARRENDADO"
            else:
                e.estado_actual = "LIBRE"

    def _recalcular_acumulados_estacionamientos(self) -> None:
        for e in self.estacionamientos:
            e.veces_asignado = 0
            e.ingresos_acumulados = 0
            e.en_recambio = False

        map_est = {e.id_estacionamiento: e for e in self.estacionamientos}
        confirmados = [
            e for e in self.estacionamientos if e.semana_confirmada and e.hora_inicio_ofrecida != "Sin oferta"
        ]

        for r in self.reservas:
            if r.id_estacionamiento in map_est:
                est = map_est[r.id_estacionamiento]
                est.veces_asignado += 1
                est.en_recambio = True
                if r.estado == "FINALIZADA":
                    est.ingresos_acumulados += r.pago_propietario_60
                if confirmados and all(x.en_recambio for x in confirmados):
                    for x in confirmados:
                        if x.id_estacionamiento != est.id_estacionamiento:
                            x.en_recambio = False

        self._sincronizar_estados_visuales()

    # =========================================================================
    # VALIDACION DE COMPATIBILIDAD Y FECHAS/HORAS IMPOSIBLES
    # =========================================================================
    def validar_fecha_hora_futura(
        self,
        fecha_str: str,
        hora_inicio: str,
        hora_fin: str,
        ahora_referencia: Optional[datetime] = None,
    ) -> Tuple[bool, str]:
        """
        Verifica estrictamente que:
        1. La fecha tenga formato valido YYYY-MM-DD y no sea anterior a hoy.
        2. Las horas de inicio y fin sean validas (HH:MM), dentro de 06:00 a 23:30 y con hora_fin > hora_inicio.
        3. Si la fecha es hoy, la hora de llegada sea estrictamente posterior a la hora actual (ej. si son las
           21:15 y se ingresa 20:15, retorna error inmediato).
        """
        ahora = ahora_referencia or obtener_ahora_chile()
        hoy = ahora.date()

        try:
            fecha_dt = datetime.strptime(fecha_str.strip(), "%Y-%m-%d").date()
        except Exception:
            return False, f"Formato de fecha invalido ('{fecha_str}'). Usa AAAA-MM-DD."

        ok_ini, ini_m = validar_formato_hora(hora_inicio)
        ok_fin, fin_m = validar_formato_hora(hora_fin)
        if not ok_ini or not ok_fin:
            return False, "Formato de hora invalido. Ingresa horas reales entre 00:00 y 23:59."

        if fecha_dt < hoy:
            return (
                False,
                f"Fecha invalida: No se permite reservar en una fecha pasada ({fecha_str}). "
                f"La fecha actual es {hoy.isoformat()}.",
            )

        if fin_m <= ini_m:
            return (
                False,
                f"Rango horario imposible: La hora de salida ({hora_fin}) debe ser posterior "
                f"a la hora de llegada ({hora_inicio}).",
            )

        if fecha_dt == hoy:
            min_actual = ahora.hour * 60 + ahora.minute
            if ini_m <= min_actual:
                return (
                    False,
                    f"Hora imposible: Actualmente son las {ahora.strftime('%H:%M')} del {hoy.isoformat()}; "
                    f"no puedes crear una reserva para las {hora_inicio} porque esa hora ya paso. "
                    f"Selecciona una hora posterior a las {ahora.strftime('%H:%M')} o una fecha futura.",
                )

        if ini_m < 6 * 60 or fin_m > 23 * 60 + 30:
            return (
                False,
                "Horario fuera del rango operativo del edificio (06:00 a 23:30).",
            )

        if (fin_m - ini_m) < 30:
            return (
                False,
                "La duracion minima para reservar es de 30 minutos (el cobro en porteria sigue siendo por minuto exacto).",
            )

        return True, "OK"

    def verificar_compatibilidad_estacionamiento(
        self,
        est: Estacionamiento,
        fecha: str,
        hora_inicio: str,
        hora_fin: str,
        ignorar_reserva_id: str = "",
        exigir_umbral_hist: bool = True,
    ) -> Tuple[bool, str]:
        ok_ini, ini_m = validar_formato_hora(hora_inicio)
        ok_fin, fin_m = validar_formato_hora(hora_fin)
        if not ok_ini or not ok_fin:
            return False, "Formato de hora invalido."
        duracion = fin_m - ini_m

        if duracion <= 0:
            return False, "La hora de salida debe ser posterior a la hora de llegada."

        if not est.semana_confirmada:
            return False, f"{est.id_estacionamiento} no tiene disponibilidad semanal confirmada."

        if est.estado_actual == "BLOQUEADO" or est.bloques_bloqueados == "TODO":
            return False, f"{est.id_estacionamiento} esta bloqueado por su propietario."

        if duracion > est.max_duracion_reserva_min:
            return (
                False,
                f"El propietario de {est.id_estacionamiento} tiene perfil {est.perfil_regularidad} "
                f"(max. {est.max_duracion_reserva_min} min por reserva).",
            )

        bloques_solicitados = bloques_en_rango(hora_inicio, hora_fin)
        if not bloques_solicitados:
            return False, "Rango horario fuera de los bloques operativos (06:00 a 23:30)."

        bloqueados_dueno = set(est.lista_bloques_bloqueados)
        conflicto_bloqueo = [
            b for b in bloques_solicitados
            if b in bloqueados_dueno or f"{fecha}@{b}" in bloqueados_dueno
        ]
        if conflicto_bloqueo:
            return (
                False,
                f"{est.id_estacionamiento} tiene bloqueados los bloques en {fecha}: {', '.join(conflicto_bloqueo)}.",
            )

        fin_con_margen_m = fin_m + est.margen_seguridad_min
        hora_fin_con_margen = minutos_a_hora(fin_con_margen_m)
        bloques_totales_con_margen = bloques_en_rango(hora_inicio, hora_fin_con_margen)

        if exigir_umbral_hist:
            probs = self.prob_por_bloque.get(est.id_estacionamiento, {})
            umbral = self.theta
            for b in bloques_totales_con_margen:
                p = probs.get(b, 0.0)
                if p < umbral:
                    return (
                        False,
                        f"Bloque {b} (con margen de {est.margen_seguridad_min} min) tiene "
                        f"disponibilidad historica {p:.0%} < umbral theta={umbral:.0%}.",
                    )

        for r in self.reservas:
            if r.id_reserva == ignorar_reserva_id:
                continue
            if r.id_estacionamiento != est.id_estacionamiento or r.fecha != fecha:
                continue
            if r.estado not in ("CONFIRMADA", "EN_CURSO", "SOBREESTADIA"):
                continue

            if rangos_se_superponen(hora_inicio, hora_fin, r.hora_inicio, r.hora_fin):
                return (
                    False,
                    f"Superposicion horaria con reserva vigente {r.id_reserva} ({r.hora_inicio} a {r.hora_fin}).",
                )

        return True, "Compatible"

    def buscar_candidatos_ordenados(
        self,
        fecha: str,
        hora_inicio: str,
        hora_fin: str,
        ignorar_reserva_id: str = "",
        excluir_estacionamientos: Optional[List[str]] = None,
        preferir_pool_recambio: bool = False,
    ) -> List[Tuple[Estacionamiento, str]]:
        excluir = set(excluir_estacionamientos or [])
        compatibles: List[Estacionamiento] = []

        for est in self.estacionamientos:
            if est.id_estacionamiento in excluir:
                continue
            ok, _ = self.verificar_compatibilidad_estacionamiento(
                est, fecha, hora_inicio, hora_fin, ignorar_reserva_id=ignorar_reserva_id
            )
            if ok:
                compatibles.append(est)

        if not compatibles:
            return []

        if preferir_pool_recambio:
            compatibles.sort(
                key=lambda e: (
                    0 if e.en_recambio else 1,
                    e.veces_asignado,
                    -e.horas_libres_dia_hist,
                    -e.indice_confiabilidad,
                )
            )
        else:
            compatibles.sort(
                key=lambda e: (
                    1 if e.en_recambio else 0,
                    e.veces_asignado,
                    -e.puntaje_prioridad_asignacion(),
                    -e.horas_libres_dia_hist,
                )
            )

        resultado: List[Tuple[Estacionamiento, str]] = []
        todos_en_recambio = all(e.en_recambio for e in compatibles)
        for e in compatibles:
            if not e.en_recambio:
                motivo = (
                    f"Prioridad Principal (Disponibilidad {e.horas_libres_dia_hist} h/dia, "
                    f"Confiabilidad {e.indice_confiabilidad:.0f}%) -> Pasa a Cola de Recambio"
                )
            elif preferir_pool_recambio:
                motivo = (
                    f"Tomado de Cola de Recambio ({e.horas_libres_dia_hist} h/dia, "
                    f"usos: {e.veces_asignado}) para resolver contingencia"
                )
            elif todos_en_recambio:
                motivo = (
                    f"Ciclo rotado -> Seleccionado de Cola de Recambio con menor uso ({e.veces_asignado})"
                )
            else:
                motivo = (
                    f"En Cola de Recambio (usos previos: {e.veces_asignado}, {e.horas_libres_dia_hist} h/dia)"
                )
            resultado.append((e, motivo))

        return resultado

    def _marcar_lote_en_recambio(self, est: Estacionamiento) -> None:
        est.veces_asignado += 1
        est.en_recambio = True

        confirmados = [
            e
            for e in self.estacionamientos
            if e.semana_confirmada and e.hora_inicio_ofrecida != "Sin oferta"
        ]
        if confirmados and all(e.en_recambio for e in confirmados):
            for e in confirmados:
                if e.id_estacionamiento != est.id_estacionamiento:
                    e.en_recambio = False

    # =========================================================================
    # OPERACIONES DE PROPIETARIO
    # =========================================================================
    def propietario_liberar_estacionamiento(
        self, spot_id: str, limpiar_bloqueos: bool = True
    ) -> Tuple[bool, str]:
        est = self.obtener_estacionamiento(spot_id)
        if not est:
            return False, "Estacionamiento no encontrado."

        est.semana_confirmada = True
        if limpiar_bloqueos:
            est.bloques_bloqueados = ""
        if est.hora_inicio_ofrecida == "Sin oferta":
            est.hora_inicio_ofrecida = "09:00"
            est.hora_fin_ofrecida = "17:30"
        est.estado_actual = "LIBRE"

        self._registrar_evento(
            tipo_evento="LIBERACION_PROPIETARIO",
            rol_actor="Propietario",
            id_estacionamiento=est.id_estacionamiento,
            id_reserva="-",
            propietario=est.propietario,
            cliente="-",
            fecha_operacion=obtener_ahora_chile().date().isoformat(),
            hora_inicio=est.hora_inicio_ofrecida,
            hora_fin=est.hora_fin_ofrecida,
            estado_resultante="LIBRE",
            valor_operacion=0,
            detalle=f"Propietario {est.propietario} libero su estacionamiento ({est.hora_inicio_ofrecida}-{est.hora_fin_ofrecida}).",
            origen_dato="OPERACION_VIVO",
        )
        self.guardar()
        return (
            True,
            f"Estacionamiento {est.id_estacionamiento} liberado y habilitado entre {est.hora_inicio_ofrecida} y {est.hora_fin_ofrecida}.",
        )

    def propietario_bloquear_o_llegue_antes(
        self,
        spot_id: str,
        fecha: str,
        hora_inicio_bloqueo: str,
        hora_fin_bloqueo: str,
        es_emergencia_llegue_antes: bool = False,
        ahora_referencia: Optional[datetime] = None,
    ) -> Tuple[bool, str]:
        est = self.obtener_estacionamiento(spot_id)
        if not est:
            return False, "Estacionamiento no encontrado."

        if not es_emergencia_llegue_antes:
            ahora = ahora_referencia or obtener_ahora_chile()
            hoy = ahora.date()
            try:
                fecha_dt = datetime.strptime(fecha.strip(), "%Y-%m-%d").date()
            except Exception:
                return False, f"Formato de fecha invalido ('{fecha}'). Usa AAAA-MM-DD."

            ok_ini, ini_m = validar_formato_hora(hora_inicio_bloqueo)
            ok_fin, fin_m = validar_formato_hora(hora_fin_bloqueo)
            if not ok_ini or not ok_fin:
                return False, "Formato de hora invalido para el bloqueo."

            if fecha_dt < hoy:
                return (
                    False,
                    f"Fecha invalida: No se puede aplicar un bloqueo para una fecha pasada ({fecha}). "
                    f"La fecha actual es {hoy.isoformat()}.",
                )

            if fin_m <= ini_m:
                return (
                    False,
                    f"Rango horario imposible: La hora de termino del bloqueo ({hora_fin_bloqueo}) "
                    f"debe ser posterior a la hora de inicio ({hora_inicio_bloqueo}).",
                )

            if fecha_dt == hoy:
                min_actual = ahora.hour * 60 + ahora.minute
                if ini_m <= min_actual:
                    return (
                        False,
                        f"Hora imposible: Actualmente son las {ahora.strftime('%H:%M')} del {hoy.isoformat()}; "
                        f"no se puede programar un bloqueo para las {hora_inicio_bloqueo} porque esa hora ya paso. "
                        f"Selecciona una hora posterior a las {ahora.strftime('%H:%M')}, una fecha futura, o usa "
                        f"'Emergencia Llegue Antes' si necesitas ocupar tu estacionamiento de inmediato.",
                    )
        else:
            if hora_a_minutos(hora_fin_bloqueo) <= hora_a_minutos(hora_inicio_bloqueo):
                return False, "La hora de termino del bloqueo debe ser posterior a la hora de inicio."

        bloques_a_bloquear = bloques_en_rango(hora_inicio_bloqueo, hora_fin_bloqueo)
        actuales = set(est.lista_bloques_bloqueados)
        if es_emergencia_llegue_antes:
            est.bloques_bloqueados = "TODO"
            est.estado_actual = "BLOQUEADO"
        else:
            actuales.update(f"{fecha}@{b}" for b in bloques_a_bloquear)
            est.bloques_bloqueados = ",".join(sorted(actuales))

        # Si es emergencia 'Llegue antes', revisar todas las reservas activas de ese lote; si es bloqueo parcial, las de esa fecha
        reservas_afectadas = [
            r
            for r in self.reservas
            if r.id_estacionamiento == spot_id
            and (es_emergencia_llegue_antes or r.fecha == fecha)
            and r.estado in ("CONFIRMADA", "EN_CURSO", "SOBREESTADIA")
            and rangos_se_superponen(hora_inicio_bloqueo, hora_fin_bloqueo, r.hora_inicio, r.hora_fin)
        ]

        mensajes_contingencia: List[str] = []
        for res in reservas_afectadas:
            candidatos = self.buscar_candidatos_ordenados(
                fecha=res.fecha,
                hora_inicio=res.hora_inicio,
                hora_fin=res.hora_fin,
                ignorar_reserva_id=res.id_reserva,
                excluir_estacionamientos=[spot_id],
                preferir_pool_recambio=True,
            )
            if candidatos:
                nuevo_est, motivo_rec = candidatos[0]
                est_anterior = res.id_estacionamiento
                res.estacionamiento_original = est_anterior
                res.id_estacionamiento = nuevo_est.id_estacionamiento
                res.propietario = nuevo_est.propietario
                res.codigo_qr = construir_payload_qr(
                    res.id_reserva,
                    nuevo_est.id_estacionamiento,
                    res.patente,
                    res.fecha,
                    res.hora_inicio,
                    res.hora_fin,
                )
                res.criterio_asignacion = (
                    f"Reasignacion automatica desde {est_anterior} por retorno/bloqueo del dueno ({motivo_rec})"
                )
                self._marcar_lote_en_recambio(nuevo_est)
                if not es_emergencia_llegue_antes:
                    est.indice_confiabilidad = round(max(40.0, est.indice_confiabilidad - 3.0), 1)

                self._registrar_evento(
                    tipo_evento="REASIGNACION_AUTOMATICA",
                    rol_actor="Propietario/Sistema",
                    id_estacionamiento=nuevo_est.id_estacionamiento,
                    id_reserva=res.id_reserva,
                    propietario=nuevo_est.propietario,
                    cliente=res.cliente,
                    fecha_operacion=res.fecha,
                    hora_inicio=res.hora_inicio,
                    hora_fin=res.hora_fin,
                    estado_resultante=res.estado,
                    valor_operacion=res.monto_total,
                    detalle=(
                        f"Prioridad del propietario en {est_anterior}: Reserva {res.id_reserva} "
                        f"reasignada automaticamente al estacionamiento de recambio {nuevo_est.id_estacionamiento}."
                    ),
                    origen_dato="OPERACION_VIVO",
                )
                mensajes_contingencia.append(
                    f"Contingencia resuelta: Reserva {res.id_reserva} ({res.cliente}) "
                    f"reasignada automaticamente a {nuevo_est.id_estacionamiento} ({nuevo_est.propietario})."
                )
            else:
                res.estado = "CANCELADA"
                res.calcular_cobro_y_reparto(0, 0)
                res.compensacion_cliente = COMPENSACION_CONTINGENCIA
                est.indice_confiabilidad = round(max(40.0, est.indice_confiabilidad - 5.0), 1)

                self._registrar_evento(
                    tipo_evento="CANCELACION_POR_PRIORIDAD_DUENO",
                    rol_actor="Propietario/Sistema",
                    id_estacionamiento=spot_id,
                    id_reserva=res.id_reserva,
                    propietario=est.propietario,
                    cliente=res.cliente,
                    fecha_operacion=res.fecha,
                    hora_inicio=res.hora_inicio,
                    hora_fin=res.hora_fin,
                    estado_resultante="CANCELADA",
                    valor_operacion=-COMPENSACION_CONTINGENCIA,
                    detalle=(
                        f"Dueno recupero {spot_id} sin cupos de recambio disponibles. "
                        f"Se devolvio el 100% y se compenso al cliente con ${COMPENSACION_CONTINGENCIA}."
                    ),
                    origen_dato="OPERACION_VIVO",
                )
                mensajes_contingencia.append(
                    f"Sin cupo de recambio para {res.id_reserva}: se priorizo al propietario, "
                    f"se devolvio el dinero y se compenso a {res.cliente} con ${COMPENSACION_CONTINGENCIA:,}."
                )

        tipo_evt = "LLEGUE_ANTES_EMERGENCIA" if es_emergencia_llegue_antes else "BLOQUEO_PROPIETARIO"
        self._registrar_evento(
            tipo_evento=tipo_evt,
            rol_actor="Propietario",
            id_estacionamiento=spot_id,
            id_reserva="-",
            propietario=est.propietario,
            cliente="-",
            fecha_operacion=fecha,
            hora_inicio=hora_inicio_bloqueo,
            hora_fin=hora_fin_bloqueo,
            estado_resultante=est.estado_actual,
            valor_operacion=0,
            detalle=(
                f"Propietario {est.propietario} activo {'Llegue antes' if es_emergencia_llegue_antes else 'bloqueo horario'} "
                f"({hora_inicio_bloqueo}-{hora_fin_bloqueo}). Reservas afectadas: {len(reservas_afectadas)}."
            ),
            origen_dato="OPERACION_VIVO",
        )
        self.guardar()

        resumen = (
            f"Prioridad del propietario activada en {spot_id}. Espacio recuperado de inmediato."
            if es_emergencia_llegue_antes
            else f"Bloqueo aplicado en {spot_id} para el tramo {hora_inicio_bloqueo} - {hora_fin_bloqueo} ({fecha})."
        )
        if mensajes_contingencia:
            resumen += "\n" + "\n".join(mensajes_contingencia)
        return True, resumen

    def propietario_confirmar_semana_mixta(
        self, spot_id: str, nuevo_perfil: Optional[str] = None
    ) -> Tuple[bool, str]:
        est = self.obtener_estacionamiento(spot_id)
        if not est:
            return False, "Estacionamiento no encontrado."

        if nuevo_perfil in ("PUNTUAL", "IRREGULAR"):
            est.perfil_regularidad = nuevo_perfil
            est.margen_seguridad_min = 30 if nuevo_perfil == "PUNTUAL" else 60

        inicio_of, fin_of, bloques_of = calcular_ventana_ofrecida(
            self.prob_por_bloque[spot_id],
            margen_bloques=est.bloques_margen,
            theta=self.theta,
        )
        est.hora_inicio_ofrecida = inicio_of
        est.hora_fin_ofrecida = fin_of
        est.bloques_bloqueados = ""
        est.semana_confirmada = len(bloques_of) > 0
        est.estado_actual = "LIBRE" if est.semana_confirmada else "OCUPADO_DUENO"

        self._registrar_evento(
            tipo_evento="CONFIRMACION_SEMANA",
            rol_actor="Propietario",
            id_estacionamiento=spot_id,
            id_reserva="-",
            propietario=est.propietario,
            cliente="-",
            fecha_operacion=obtener_ahora_chile().date().isoformat(),
            hora_inicio=inicio_of,
            hora_fin=fin_of,
            estado_resultante=est.estado_actual,
            valor_operacion=0,
            detalle=(
                f"Disponibilidad mixta confirmada (theta={self.theta:.2f}, perfil {est.perfil_regularidad}, "
                f"margen {est.margen_seguridad_min} min -> {len(bloques_of)} bloques ofrecidos/dia)."
            ),
            origen_dato="OPERACION_VIVO",
        )
        self.guardar()

        if not bloques_of:
            return (
                False,
                f"Con el umbral theta={self.theta:.2f} y margen de {est.margen_seguridad_min} min, "
                f"{spot_id} no alcanza el porcentaje historico exigido en ningun bloque continuo.",
            )

        ingreso_potencial_sem = int(len(bloques_of) * 5 * 750 * 0.60)
        return (
            True,
            f"Semana confirmada para {spot_id} ({est.propietario}): disponible de {inicio_of} a {fin_of} "
            f"(margen: {est.margen_seguridad_min} min, ingreso potencial 60% dueno: ${ingreso_potencial_sem:,}/semana).",
        )

    # =========================================================================
    # OPERACIONES DE CLIENTE Y PORTERIA QR
    # =========================================================================
    def cliente_crear_reserva(
        self,
        cliente: str,
        patente: str,
        fecha: str,
        hora_inicio: str,
        hora_fin: str,
        usuario_cliente: str = "",
        ahora_referencia: Optional[datetime] = None,
    ) -> Tuple[bool, str, Optional[Reserva]]:
        cliente_limpio = cliente.strip()
        patente_limpia = patente.strip().upper() or "S/P"
        if not cliente_limpio:
            return False, "Debes ingresar el nombre del cliente.", None

        # Validacion estricta de fecha y hora real (impide fechas pasadas u horas pasadas como 20:15 a las 21:15)
        ok_tiempo, msg_tiempo = self.validar_fecha_hora_futura(
            fecha_str=fecha,
            hora_inicio=hora_inicio,
            hora_fin=hora_fin,
            ahora_referencia=ahora_referencia,
        )
        if not ok_tiempo:
            return False, msg_tiempo, None

        ini_m = hora_a_minutos(hora_inicio)
        fin_m = hora_a_minutos(hora_fin)
        duracion_min = fin_m - ini_m

        candidatos = self.buscar_candidatos_ordenados(
            fecha=fecha,
            hora_inicio=hora_inicio,
            hora_fin=hora_fin,
            preferir_pool_recambio=False,
        )
        if not candidatos:
            self._registrar_evento(
                tipo_evento="INTENTO_RESERVA_RECHAZADO",
                rol_actor="Cliente",
                id_estacionamiento="-",
                id_reserva="-",
                propietario="-",
                cliente=cliente_limpio,
                fecha_operacion=fecha,
                hora_inicio=hora_inicio,
                hora_fin=hora_fin,
                estado_resultante="RECHAZADA",
                valor_operacion=0,
                detalle=f"Sin estacionamientos compatibles para {fecha} {hora_inicio}-{hora_fin} (theta={self.theta:.2f}).",
                origen_dato="OPERACION_VIVO",
            )
            self.guardar()
            return (
                False,
                f"No hay estacionamientos compatibles el {fecha} entre {hora_inicio} y {hora_fin} que cumplan "
                f"el umbral theta={self.theta:.0%} y el margen de seguridad del propietario (ventana tipica 08:00 a 18:00).",
                None,
            )

        est_elegido, motivo_seleccion = candidatos[0]
        _, res_id = self._siguiente_id_reserva()
        codigo_qr = construir_payload_qr(
            res_id, est_elegido.id_estacionamiento, patente_limpia, fecha, hora_inicio, hora_fin
        )

        nueva_res = Reserva(
            id_reserva=res_id,
            id_estacionamiento=est_elegido.id_estacionamiento,
            propietario=est_elegido.propietario,
            cliente=cliente_limpio,
            patente=patente_limpia,
            fecha=fecha,
            hora_inicio=hora_inicio,
            hora_fin=hora_fin,
            duracion_reservada_min=duracion_min,
            minutos_reales_usados=duracion_min,
            minutos_sobreestadia=0,
            estado="CONFIRMADA",
            codigo_qr=codigo_qr,
            criterio_asignacion=motivo_seleccion,
            creada_en=obtener_ahora_chile().strftime("%Y-%m-%d %H:%M:%S"),
            origen_dato="OPERACION_VIVO",
            usuario_cliente=usuario_cliente,
        )
        nueva_res.calcular_cobro_y_reparto(minutos_efectivos=duracion_min, minutos_exceso=0)
        self.reservas.append(nueva_res)

        self._marcar_lote_en_recambio(est_elegido)

        self._registrar_evento(
            tipo_evento="CREACION_RESERVA",
            rol_actor="Cliente",
            id_estacionamiento=est_elegido.id_estacionamiento,
            id_reserva=res_id,
            propietario=est_elegido.propietario,
            cliente=cliente_limpio,
            fecha_operacion=fecha,
            hora_inicio=hora_inicio,
            hora_fin=hora_fin,
            estado_resultante="CONFIRMADA",
            valor_operacion=nueva_res.monto_total,
            detalle=(
                f"Reserva {res_id} asignada a {est_elegido.id_estacionamiento} ({fecha} {hora_inicio}-{hora_fin}). "
                f"Ticket QR real emitido."
            ),
            origen_dato="OPERACION_VIVO",
        )
        self.guardar()
        return (
            True,
            f"Reserva {res_id} confirmada para el {fecha} de {hora_inicio} a {hora_fin}. "
            f"Estacionamiento asignado: {est_elegido.id_estacionamiento} ({est_elegido.propietario}). "
            f"Ya puedes descargar tu Ticket QR real en la pestana 'Mis Tickets QR'.",
            nueva_res,
        )

    def cliente_cancelar_o_liberar_reserva(
        self, res_id: str, minutos_usados_si_anticipada: Optional[int] = None
    ) -> Tuple[bool, str]:
        res = self.obtener_reserva(res_id)
        if not res:
            return False, "Reserva no encontrada."

        if res.estado in ("FINALIZADA", "CANCELADA"):
            return False, f"La reserva {res.id_reserva} ya se encuentra en estado {res.estado}."

        est = self.obtener_estacionamiento(res.id_estacionamiento)

        if minutos_usados_si_anticipada is None:
            res.estado = "CANCELADA"
            res.calcular_cobro_y_reparto(0, 0)
            self._registrar_evento(
                tipo_evento="CANCELACION_CLIENTE",
                rol_actor="Cliente",
                id_estacionamiento=res.id_estacionamiento,
                id_reserva=res.id_reserva,
                propietario=res.propietario,
                cliente=res.cliente,
                fecha_operacion=res.fecha,
                hora_inicio=res.hora_inicio,
                hora_fin=res.hora_fin,
                estado_resultante="CANCELADA",
                valor_operacion=0,
                detalle=f"Cliente {res.cliente} cancelo la reserva {res.id_reserva}. Espacio {res.id_estacionamiento} liberado.",
                origen_dato="OPERACION_VIVO",
            )
            self.guardar()
            return True, f"Reserva {res.id_reserva} cancelada sin costo. El estacionamiento {res.id_estacionamiento} quedo libre."

        min_efectivos = max(1, int(minutos_usados_si_anticipada))
        res.calcular_cobro_y_reparto(minutos_efectivos=min_efectivos, minutos_exceso=0)
        res.estado = "FINALIZADA"
        if est:
            est.ingresos_acumulados += res.pago_propietario_60

        self._registrar_evento(
            tipo_evento="LIBERACION_ANTICIPADA",
            rol_actor="Cliente",
            id_estacionamiento=res.id_estacionamiento,
            id_reserva=res.id_reserva,
            propietario=res.propietario,
            cliente=res.cliente,
            fecha_operacion=res.fecha,
            hora_inicio=res.hora_inicio,
            hora_fin=res.hora_fin,
            estado_resultante="FINALIZADA",
            valor_operacion=res.monto_total,
            detalle=(
                f"Liberacion anticipada de {res.id_reserva}: cobro exacto por {min_efectivos} min "
                f"(Ley 20.967: ${res.monto_total:,})."
            ),
            origen_dato="OPERACION_VIVO",
        )
        self.guardar()
        return (
            True,
            f"Reserva {res.id_reserva} liberada anticipadamente. "
            f"Cobro por minuto efectivo (Ley 20.967): {min_efectivos} min x $25 = ${res.monto_total:,} "
            f"(Propietario 60%: ${res.pago_propietario_60:,} | Comunidad 30%: ${res.aporte_admin_30:,}).",
        )

    def cliente_procesar_qr_porteria(
        self,
        codigo_qr_o_id: str,
        accion: str,
        minutos_reales: Optional[int] = None,
        ahora_referencia: Optional[datetime] = None,
    ) -> Tuple[bool, str]:
        res = self.obtener_reserva(codigo_qr_o_id)
        if not res:
            return False, f"Ticket QR '{codigo_qr_o_id}' no corresponde a ninguna reserva registrada."

        est = self.obtener_estacionamiento(res.id_estacionamiento)
        hoy_str = (ahora_referencia or obtener_ahora_chile()).date().isoformat()

        if accion == "CHECK_IN":
            if res.estado != "CONFIRMADA":
                return False, f"La reserva {res.id_reserva} no puede registrar Check-in porque su estado actual es {res.estado}."

            if res.fecha != hoy_str:
                self._registrar_evento(
                    tipo_evento="CHECK_IN_RECHAZADO_FECHA",
                    rol_actor="Porteria",
                    id_estacionamiento=res.id_estacionamiento,
                    id_reserva=res.id_reserva,
                    propietario=res.propietario,
                    cliente=res.cliente,
                    fecha_operacion=hoy_str,
                    hora_inicio=res.hora_inicio,
                    hora_fin=res.hora_fin,
                    estado_resultante=res.estado,
                    valor_operacion=0,
                    detalle=(
                        f"Ingreso QR rechazado en Porteria: la reserva {res.id_reserva} corresponde a la fecha "
                        f"{res.fecha} y la fecha actual es {hoy_str}."
                    ),
                    origen_dato="OPERACION_VIVO",
                )
                self.guardar()
                return (
                    False,
                    f"Ingreso denegado: La reserva {res.id_reserva} es para el dia {res.fecha} "
                    f"y hoy es {hoy_str}. Solo se permite el ingreso en la fecha reservada.",
                )

            res.estado = "EN_CURSO"
            aviso_reasig = (
                f" (Nota: reubicado desde {res.estacionamiento_original} a {res.id_estacionamiento})"
                if res.estacionamiento_original
                else ""
            )
            self._registrar_evento(
                tipo_evento="CHECK_IN_QR",
                rol_actor="Porteria",
                id_estacionamiento=res.id_estacionamiento,
                id_reserva=res.id_reserva,
                propietario=res.propietario,
                cliente=res.cliente,
                fecha_operacion=res.fecha,
                hora_inicio=res.hora_inicio,
                hora_fin=res.hora_fin,
                estado_resultante="EN_CURSO",
                valor_operacion=res.monto_total,
                detalle=f"Ticket QR escaneado en Porteria. Vehiculo {res.patente} ingreso a {res.id_estacionamiento}{aviso_reasig}.",
                origen_dato="OPERACION_VIVO",
            )
            self.guardar()
            return (
                True,
                f"INGRESO AUTORIZADO: Reserva {res.id_reserva} | Vehiculo {res.patente} ({res.cliente}) -> "
                f"Dirigirse a Estacionamiento {res.id_estacionamiento}{aviso_reasig}.",
            )

        elif accion == "CHECK_OUT":
            if res.estado not in ("EN_CURSO", "CONFIRMADA", "SOBREESTADIA"):
                return False, f"La reserva {res.id_reserva} ya se encuentra cerrada ({res.estado})."

            usados_total = minutos_reales if minutos_reales is not None else res.duracion_reservada_min
            if usados_total <= res.duracion_reservada_min:
                min_base = usados_total
                min_exceso = 0
            else:
                min_base = res.duracion_reservada_min
                min_exceso = usados_total - res.duracion_reservada_min

            res.calcular_cobro_y_reparto(minutos_efectivos=min_base, minutos_exceso=min_exceso)
            res.estado = "FINALIZADA"
            if est:
                est.ingresos_acumulados += res.pago_propietario_60

            self._registrar_evento(
                tipo_evento="CHECK_OUT_QR",
                rol_actor="Porteria",
                id_estacionamiento=res.id_estacionamiento,
                id_reserva=res.id_reserva,
                propietario=res.propietario,
                cliente=res.cliente,
                fecha_operacion=res.fecha,
                hora_inicio=res.hora_inicio,
                hora_fin=res.hora_fin,
                estado_resultante="FINALIZADA",
                valor_operacion=res.monto_total,
                detalle=(
                    f"Salida QR validada en Porteria: {min_base} min base (${res.monto_base}) + "
                    f"{min_exceso} min sobreestadia x5 (${res.multa_sobreestadia}) = Total ${res.monto_total}."
                ),
                origen_dato="OPERACION_VIVO",
            )
            self.guardar()
            msg_exceso = (
                f" (incluye {min_exceso} min de sobreestadia x5 = ${res.multa_sobreestadia:,})"
                if min_exceso > 0
                else " (sin sobreestadia)"
            )
            return (
                True,
                f"SALIDA Y LIQUIDACION COMPLETADA ({res.id_reserva}){msg_exceso}.\n"
                f"Total cobrado (Ley 20.967): ${res.monto_total:,} "
                f"[Propietario 60%: ${res.pago_propietario_60:,} | Comunidad 30%: ${res.aporte_admin_30:,} | "
                f"Guardia 5%: ${res.bono_guardia_5:,} | Operacion 5%: ${res.ingreso_operacion_5:,}].",
            )

        return False, "Accion QR no reconocida."

    # =========================================================================
    # OPERACIONES DE ADMINISTRACION Y GESTION DE HISTORIAL FICTICIO
    # =========================================================================
    def admin_reasignar_reserva(
        self,
        res_id: str,
        nuevo_spot_id: str,
        motivo: str = "Reasignacion operativa por Administracion",
    ) -> Tuple[bool, str]:
        res = self.obtener_reserva(res_id)
        if not res:
            return False, "Reserva no encontrada."

        if res.estado not in ("CONFIRMADA", "EN_CURSO", "SOBREESTADIA"):
            return False, f"Solo se pueden reasignar reservas activas (estado actual: {res.estado})."

        if res.id_estacionamiento == nuevo_spot_id:
            return False, f"La reserva {res.id_reserva} ya esta asignada al estacionamiento {nuevo_spot_id}."

        nuevo_est = self.obtener_estacionamiento(nuevo_spot_id)
        if not nuevo_est:
            return False, f"Estacionamiento destino {nuevo_spot_id} no existe."

        ok, razon = self.verificar_compatibilidad_estacionamiento(
            nuevo_est,
            fecha=res.fecha,
            hora_inicio=res.hora_inicio,
            hora_fin=res.hora_fin,
            ignorar_reserva_id=res.id_reserva,
        )
        if not ok:
            self._registrar_evento(
                tipo_evento="INTENTO_REASIGNACION_FALLIDO",
                rol_actor="Administrador",
                id_estacionamiento=nuevo_spot_id,
                id_reserva=res.id_reserva,
                propietario=nuevo_est.propietario,
                cliente=res.cliente,
                fecha_operacion=res.fecha,
                hora_inicio=res.hora_inicio,
                hora_fin=res.hora_fin,
                estado_resultante=res.estado,
                valor_operacion=0,
                detalle=f"Reasignacion rechazada hacia {nuevo_spot_id}: {razon}",
                origen_dato="OPERACION_VIVO",
            )
            self.guardar()
            return False, f"Reasignacion rechazada por validacion de reglas: {razon}"

        spot_anterior = res.id_estacionamiento
        res.estacionamiento_original = spot_anterior
        res.id_estacionamiento = nuevo_est.id_estacionamiento
        res.propietario = nuevo_est.propietario
        res.codigo_qr = construir_payload_qr(
            res.id_reserva,
            nuevo_est.id_estacionamiento,
            res.patente,
            res.fecha,
            res.hora_inicio,
            res.hora_fin,
        )
        res.criterio_asignacion = f"Reasignado desde {spot_anterior} -> {nuevo_spot_id} ({motivo})"

        self._marcar_lote_en_recambio(nuevo_est)

        self._registrar_evento(
            tipo_evento="REASIGNACION_ADMIN",
            rol_actor="Administrador",
            id_estacionamiento=nuevo_spot_id,
            id_reserva=res.id_reserva,
            propietario=nuevo_est.propietario,
            cliente=res.cliente,
            fecha_operacion=res.fecha,
            hora_inicio=res.hora_inicio,
            hora_fin=res.hora_fin,
            estado_resultante=res.estado,
            valor_operacion=res.monto_total,
            detalle=f"Reserva {res.id_reserva} reasignada de {spot_anterior} a {nuevo_spot_id}. Motivo: {motivo}.",
            origen_dato="OPERACION_VIVO",
        )
        self.guardar()
        return (
            True,
            f"Reserva {res.id_reserva} ({res.cliente}) reasignada de {spot_anterior} a {nuevo_spot_id} ({nuevo_est.propietario}).",
        )

    def admin_declarar_o_resolver_sobreestadia(
        self, res_id: str, minutos_exceso: int, finalizar_ahora: bool = False
    ) -> Tuple[bool, str]:
        res = self.obtener_reserva(res_id)
        if not res:
            return False, "Reserva no encontrada."

        if minutos_exceso <= 0:
            return False, "Los minutos de exceso deben ser mayores a 0."

        res.calcular_cobro_y_reparto(
            minutos_efectivos=res.duracion_reservada_min,
            minutos_exceso=minutos_exceso,
        )
        est = self.obtener_estacionamiento(res.id_estacionamiento)

        if finalizar_ahora:
            res.estado = "FINALIZADA"
            if est:
                est.ingresos_acumulados += res.pago_propietario_60
            estado_ev = "FINALIZADA"
            accion_txt = "liquidada y liberada"
        else:
            res.estado = "SOBREESTADIA"
            estado_ev = "SOBREESTADIA"
            accion_txt = "marcada en ALERTA DE SOBREESTADIA"

        self._registrar_evento(
            tipo_evento="GESTION_SOBREESTADIA_X5",
            rol_actor="Administrador",
            id_estacionamiento=res.id_estacionamiento,
            id_reserva=res.id_reserva,
            propietario=res.propietario,
            cliente=res.cliente,
            fecha_operacion=res.fecha,
            hora_inicio=res.hora_inicio,
            hora_fin=res.hora_fin,
            estado_resultante=estado_ev,
            valor_operacion=res.monto_total,
            detalle=(
                f"Sobreestadia de {minutos_exceso} min en {res.id_estacionamiento} ({accion_txt}). "
                f"Multa x5 ($125/min) = ${res.multa_sobreestadia}. Total: ${res.monto_total}."
            ),
            origen_dato="OPERACION_VIVO",
        )
        self.guardar()
        return (
            True,
            f"Reserva {res.id_reserva} ({res.id_estacionamiento}) {accion_txt} con {minutos_exceso} min de exceso. "
            f"Multa sobreestadia (x5 = $125/min): ${res.multa_sobreestadia:,} | Total: ${res.monto_total:,}.",
        )

    def admin_actualizar_umbral_theta(self, nuevo_theta: float) -> Tuple[bool, str]:
        if not (0.50 <= nuevo_theta <= 0.99):
            return False, "El umbral theta debe estar entre 0.50 y 0.99."

        self.config["theta"] = f"{nuevo_theta:.2f}"
        con_oferta = 0
        bloques_totales_dia = 0

        for est in self.estacionamientos:
            inicio_of, fin_of, bloques_of = calcular_ventana_ofrecida(
                self.prob_por_bloque[est.id_estacionamiento],
                margen_bloques=est.bloques_margen,
                theta=nuevo_theta,
            )
            est.hora_inicio_ofrecida = inicio_of
            est.hora_fin_ofrecida = fin_of
            if bloques_of:
                est.semana_confirmada = True
                con_oferta += 1
                bloques_totales_dia += len(bloques_of)
            else:
                est.semana_confirmada = False

        self._registrar_evento(
            tipo_evento="CAMBIO_UMBRAL_THETA",
            rol_actor="Administrador",
            id_estacionamiento="TODOS",
            id_reserva="-",
            propietario="-",
            cliente="-",
            fecha_operacion=obtener_ahora_chile().date().isoformat(),
            hora_inicio="06:00",
            hora_fin="23:30",
            estado_resultante=f"THETA={nuevo_theta:.2f}",
            valor_operacion=0,
            detalle=(
                f"Umbral theta actualizado a {nuevo_theta:.2f}. Estacionamientos con oferta valida: "
                f"{con_oferta}/50 ({bloques_totales_dia} bloques/dia)."
            ),
            origen_dato="OPERACION_VIVO",
        )
        self.guardar()
        return (
            True,
            f"Motor de disponibilidad recalibrado a theta = {nuevo_theta:.2f}: "
            f"{con_oferta} de 50 estacionamientos califican con oferta activa ({bloques_totales_dia} bloques/dia).",
        )

    def admin_reiniciar_ciclo_recambio(self) -> Tuple[bool, str]:
        for e in self.estacionamientos:
            e.en_recambio = False
        self._registrar_evento(
            tipo_evento="ROTACION_RECAMBIO",
            rol_actor="Administrador",
            id_estacionamiento="TODOS",
            id_reserva="-",
            propietario="-",
            cliente="-",
            fecha_operacion=obtener_ahora_chile().date().isoformat(),
            hora_inicio="06:00",
            hora_fin="23:30",
            estado_resultante="CICLO_REINICIADO",
            valor_operacion=0,
            detalle="Cola de recambio reiniciada: todos los estacionamientos vuelven a prioridad principal.",
            origen_dato="OPERACION_VIVO",
        )
        self.guardar()
        return True, "Ciclo de rotacion reiniciado: todos los estacionamientos confirmados vuelven a Prioridad Principal."

    def cargar_escenario_ficticio(
        self, escenario: str, conservar_operaciones_vivo: bool = True
    ) -> Tuple[bool, str]:
        """Reemplaza el historial ficticio por otro escenario predefinido, preservando opcionalmente las operaciones en vivo."""
        res_vivo = [r for r in self.reservas if r.origen_dato == "OPERACION_VIVO"] if conservar_operaciones_vivo else []
        evt_vivo = [ev for ev in self.eventos if ev.origen_dato == "OPERACION_VIVO"] if conservar_operaciones_vivo else []

        est_base = construir_estacionamientos_base(self.data_dir, theta=self.theta)
        est_nuevos, res_fic, evt_fic = generar_historial_ficticio_escenario(
            est_base, escenario=escenario, fecha_hoy=obtener_ahora_chile().date()
        )
        self.estacionamientos = est_nuevos
        self.reservas = res_fic + res_vivo
        self.eventos = evt_fic + evt_vivo
        self.config["escenario_historial"] = escenario
        self._recalcular_acumulados_estacionamientos()
        self.guardar()
        return (
            True,
            f"Historial ficticio '{escenario}' cargado en tiempo real ({len(res_fic)} reservas ficticias + {len(res_vivo)} operaciones en vivo).",
        )

    def importar_historial_ficticio_desde_df(
        self, df: pd.DataFrame, modo: str = "reemplazar_ficticio"
    ) -> Tuple[bool, str]:
        """
        Importa otro historial ficticio desde un archivo CSV cargado en el Dashboard.
        Modos:
        - 'reemplazar_ficticio': Sustituye solo los registros ficticios previos y mantiene las operaciones reales en vivo.
        - 'fusionar': Agrega los registros del CSV al historial actual.
        - 'reemplazar_todo': Sustituye todas las reservas por las del CSV cargado.
        """
        ok, msg, nuevas_res, nuevos_evt = convertir_dataframe_a_historial_ficticio(
            df, self.estacionamientos, etiqueta_origen="FICTICIO_CARGADO_CSV"
        )
        if not ok:
            return False, msg

        if modo == "reemplazar_todo":
            self.reservas = nuevas_res
            self.eventos = nuevos_evt
        elif modo == "fusionar":
            ids_actuales = {r.id_reserva for r in self.reservas}
            for i, nr in enumerate(nuevas_res):
                if nr.id_reserva in ids_actuales:
                    nr.id_reserva = f"{nr.id_reserva}-M{i + 1}"
            self.reservas.extend(nuevas_res)
            self.eventos.extend(nuevos_evt)
        else:  # reemplazar_ficticio
            res_vivo = [r for r in self.reservas if r.origen_dato == "OPERACION_VIVO"]
            evt_vivo = [ev for ev in self.eventos if ev.origen_dato == "OPERACION_VIVO"]
            self.reservas = nuevas_res + res_vivo
            self.eventos = nuevos_evt + evt_vivo

        self.config["escenario_historial"] = "csv_personalizado"
        self._recalcular_acumulados_estacionamientos()
        self.guardar()
        return True, msg

    def obtener_resumen_kpis(self) -> Dict[str, Any]:
        libres = sum(1 for e in self.estacionamientos if e.estado_actual == "LIBRE")
        arrendados = sum(1 for e in self.estacionamientos if e.estado_actual == "ARRENDADO")
        sobreestadia = sum(1 for e in self.estacionamientos if e.estado_actual == "SOBREESTADIA")
        dueno_o_bloq = sum(
            1 for e in self.estacionamientos if e.estado_actual in ("OCUPADO_DUENO", "BLOQUEADO")
        )
        en_recambio_cnt = sum(1 for e in self.estacionamientos if e.en_recambio)

        res_validas = [r for r in self.reservas if r.estado != "CANCELADA"]
        ingreso_bruto = sum(r.monto_total for r in res_validas)
        pago_duenos = sum(r.pago_propietario_60 for r in res_validas)
        aporte_comunidad = sum(r.aporte_admin_30 for r in res_validas)
        bono_guardia = sum(r.bono_guardia_5 for r in res_validas)
        ingreso_operador = sum(r.ingreso_operacion_5 for r in res_validas)
        reasignaciones = sum(1 for r in self.reservas if r.estacionamiento_original)

        return {
            "libres": libres,
            "arrendados": arrendados,
            "sobreestadia": sobreestadia,
            "dueno_o_bloq": dueno_o_bloq,
            "en_recambio": en_recambio_cnt,
            "ingreso_bruto": ingreso_bruto,
            "pago_duenos": pago_duenos,
            "aporte_comunidad": aporte_comunidad,
            "bono_guardia": bono_guardia,
            "ingreso_operador": ingreso_operador,
            "total_reservas": len(self.reservas),
            "reasignaciones": reasignaciones,
        }
