"""
Gestor de Usuarios y Autenticacion por Roles almacenado en data/usuarios.csv.
Roles soportados:
- CLIENTE: Reserva de estacionamientos, descarga de Ticket QR real y cancelacion/liberacion.
- PROPIETARIO: Gestion exclusiva de su estacionamiento (liberar/bloquear, llegue antes, confirmar semana).
- PORTERIA: Control de ingreso/salida del estacionamiento mediante escaneo optico real del Ticket QR.
- ADMIN: Dashboard Dinamico (Entrega 3), mapa de ocupacion, reasignaciones, sobreestadia, umbral theta y CSV.
"""

from __future__ import annotations
import csv
from datetime import datetime
import hashlib
import os
from typing import List, Optional, Tuple
from core.models import Usuario, Estacionamiento


ROLES_VALIDOS = ("CLIENTE", "PROPIETARIO", "PORTERIA", "ADMIN")


def hashear_password(password: str) -> str:
    h = hashlib.sha256(password.encode("utf-8")).hexdigest()
    return f"sha256:{h}"


def verificar_password(password_ingresada: str, password_guardada: str) -> bool:
    if password_guardada.startswith("sha256:"):
        return hashear_password(password_ingresada) == password_guardada
    return password_ingresada == password_guardada


def generar_usuarios_semilla() -> List[Usuario]:
    ahora = "2026-11-02 08:00:00"
    return [
        Usuario(
            username="admin",
            password_hash=hashear_password("admin123"),
            rol="ADMIN",
            nombre_completo="Administracion Edificio Puerto Montt",
            id_estacionamiento="-",
            patente_vehiculo="-",
            creado_en=ahora,
        ),
        Usuario(
            username="porteria",
            password_hash=hashear_password("porteria123"),
            rol="PORTERIA",
            nombre_completo="Guardia Control de Acceso Porteria",
            id_estacionamiento="-",
            patente_vehiculo="-",
            creado_en=ahora,
        ),
        Usuario(
            username="cliente_demo",
            password_hash=hashear_password("cli123"),
            rol="CLIENTE",
            nombre_completo="Carolina Mansilla",
            id_estacionamiento="-",
            patente_vehiculo="BCDF-91",
            creado_en=ahora,
        ),
        Usuario(
            username="jorge_santana",
            password_hash=hashear_password("cli123"),
            rol="CLIENTE",
            nombre_completo="Jorge Santana",
            id_estacionamiento="-",
            patente_vehiculo="GHTR-19",
            creado_en=ahora,
        ),
        Usuario(
            username="claudio_e01",
            password_hash=hashear_password("prop123"),
            rol="PROPIETARIO",
            nombre_completo="Claudio Gonzalez",
            id_estacionamiento="E01",
            patente_vehiculo="-",
            creado_en=ahora,
        ),
        Usuario(
            username="sebastian_e02",
            password_hash=hashear_password("prop123"),
            rol="PROPIETARIO",
            nombre_completo="Sebastian Aro",
            id_estacionamiento="E02",
            patente_vehiculo="-",
            creado_en=ahora,
        ),
        Usuario(
            username="martin_e03",
            password_hash=hashear_password("prop123"),
            rol="PROPIETARIO",
            nombre_completo="Martin Diaz",
            id_estacionamiento="E03",
            patente_vehiculo="-",
            creado_en=ahora,
        ),
        Usuario(
            username="matias_e04",
            password_hash=hashear_password("prop123"),
            rol="PROPIETARIO",
            nombre_completo="Matias Soto",
            id_estacionamiento="E04",
            patente_vehiculo="-",
            creado_en=ahora,
        ),
        Usuario(
            username="martina_e18",
            password_hash=hashear_password("prop123"),
            rol="PROPIETARIO",
            nombre_completo="Martina Torres",
            id_estacionamiento="E18",
            patente_vehiculo="-",
            creado_en=ahora,
        ),
    ]


class GestorUsuariosCSV:
    CAMPOS_CSV = [
        "username",
        "password_hash",
        "rol",
        "nombre_completo",
        "id_estacionamiento",
        "patente_vehiculo",
        "creado_en",
    ]

    def __init__(self, data_dir: str) -> None:
        self.data_dir = data_dir
        self.usuarios_csv = os.path.join(data_dir, "usuarios.csv")
        self.usuarios: List[Usuario] = []
        self.cargar_o_inicializar()

    def cargar_o_inicializar(self, forzar_reinicio: bool = False) -> List[Usuario]:
        if not os.path.exists(self.usuarios_csv) or forzar_reinicio:
            self.usuarios = generar_usuarios_semilla()
            self.guardar()
            return self.usuarios

        cargados: List[Usuario] = []
        with open(self.usuarios_csv, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if not row.get("username"):
                    continue
                cargados.append(
                    Usuario(
                        username=row["username"].strip(),
                        password_hash=row["password_hash"].strip(),
                        rol=row.get("rol", "CLIENTE").strip().upper(),
                        nombre_completo=row.get("nombre_completo", row["username"]).strip(),
                        id_estacionamiento=row.get("id_estacionamiento", "-").strip() or "-",
                        patente_vehiculo=row.get("patente_vehiculo", "-").strip() or "-",
                        creado_en=row.get("creado_en", ""),
                    )
                )
        if not cargados:
            cargados = generar_usuarios_semilla()
            self.usuarios = cargados
            self.guardar()
        else:
            self.usuarios = cargados
        return self.usuarios

    def guardar(self) -> None:
        os.makedirs(self.data_dir, exist_ok=True)
        with open(self.usuarios_csv, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=self.CAMPOS_CSV)
            writer.writeheader()
            for u in self.usuarios:
                writer.writerow(u.to_dict())

    def autenticar(self, username: str, password: str) -> Tuple[bool, str, Optional[Usuario]]:
        u_clean = username.strip().lower()
        for u in self.usuarios:
            if u.username.lower() == u_clean:
                if verificar_password(password, u.password_hash):
                    return True, f"Bienvenido, {u.nombre_completo} ({u.rol}).", u
                return False, "Contrasena incorrecta.", None
        return False, f"El usuario '{username.strip()}' no existe en usuarios.csv.", None

    def registrar_usuario(
        self,
        username: str,
        password: str,
        rol: str,
        nombre_completo: str,
        id_estacionamiento: str = "-",
        patente_vehiculo: str = "-",
        estacionamientos_sistema: Optional[List[Estacionamiento]] = None,
    ) -> Tuple[bool, str, Optional[Usuario]]:
        u_clean = username.strip()
        if len(u_clean) < 3 or " " in u_clean:
            return False, "El nombre de usuario debe tener al menos 3 caracteres y no contener espacios.", None
        if len(password) < 4:
            return False, "La contrasena debe tener al menos 4 caracteres.", None
        if not nombre_completo.strip():
            return False, "Debes ingresar el nombre completo.", None

        rol_up = rol.strip().upper()
        if rol_up not in ROLES_VALIDOS:
            return False, f"Rol invalido. Debe ser uno de: {', '.join(ROLES_VALIDOS)}.", None

        for u in self.usuarios:
            if u.username.lower() == u_clean.lower():
                return False, f"El nombre de usuario '{u_clean}' ya esta registrado en usuarios.csv.", None

        spot_clean = id_estacionamiento.strip().upper() if rol_up == "PROPIETARIO" else "-"
        if rol_up == "PROPIETARIO":
            ids_validos = {f"E{i:02d}" for i in range(1, 51)}
            if spot_clean not in ids_validos:
                return False, "Para una cuenta de PROPIETARIO debes seleccionar un estacionamiento valido (E01 a E50).", None

        pat_clean = patente_vehiculo.strip().upper() if rol_up == "CLIENTE" and patente_vehiculo.strip() else "-"

        nuevo = Usuario(
            username=u_clean,
            password_hash=hashear_password(password),
            rol=rol_up,
            nombre_completo=nombre_completo.strip(),
            id_estacionamiento=spot_clean,
            patente_vehiculo=pat_clean,
            creado_en=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        self.usuarios.append(nuevo)
        self.guardar()

        # Si se registra un propietario en un lote, sincronizar nombre si corresponde
        if rol_up == "PROPIETARIO" and estacionamientos_sistema:
            for e in estacionamientos_sistema:
                if e.id_estacionamiento == spot_clean:
                    e.propietario = nuevo.nombre_completo
                    break

        return True, f"Cuenta '{u_clean}' ({rol_up}) creada y guardada en usuarios.csv.", nuevo
