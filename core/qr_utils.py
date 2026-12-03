"""
Generador de Codigos QR Reales (estandar ISO/IEC 18004 con Reed-Solomon GF(256)),
Generador de Ticket de Ingreso en PNG y Escaner Optico Real con OpenCV (cv2.QRCodeDetector).
"""

from __future__ import annotations
import hashlib
import io
from typing import List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont


# Tablas ISO/IEC 18004 para Nivel L (1 bloque Reed-Solomon en Versiones 1 a 5: hasta 106 bytes)
_VERSION_SPECS_L = {
    1: (21, 19, 7, []),
    2: (25, 34, 10, [6, 18]),
    3: (29, 55, 15, [6, 22]),
    4: (33, 80, 20, [6, 26]),
    5: (37, 108, 26, [6, 30]),
}


def generar_firma_qr(res_id: str, spot_id: str, fecha: str) -> str:
    semilla = f"SIGE-HITO3|{res_id}|{spot_id}|{fecha}"
    return hashlib.sha256(semilla.encode("utf-8")).hexdigest()[:6].upper()


def construir_payload_qr(
    id_reserva: str,
    id_estacionamiento: str,
    patente: str,
    fecha: str,
    hora_inicio: str,
    hora_fin: str,
) -> str:
    firma = generar_firma_qr(id_reserva, id_estacionamiento, fecha)
    return f"SIGE|{id_reserva}|{id_estacionamiento}|{patente}|{fecha}|{hora_inicio}-{hora_fin}|{firma}"


def extraer_id_reserva_desde_qr(texto_decodificado: str) -> str:
    limpio = texto_decodificado.strip()
    if limpio.startswith("SIGE|"):
        partes = limpio.split("|")
        if len(partes) >= 2:
            return partes[1].strip()
    return limpio


# =============================================================================
# CODIFICADOR QR ESTANDAR ISO/IEC 18004 (REED-SOLOMON GF(256))
# =============================================================================
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256


def _init_gf256() -> None:
    x = 1
    for i in range(255):
        _GF_EXP[i] = x
        _GF_LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        _GF_EXP[i] = _GF_EXP[i - 255]


_init_gf256()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(nsym: int) -> List[int]:
    g = [1]
    for i in range(nsym):
        nxt = [0] * (len(g) + 1)
        factor = _GF_EXP[i]
        for j, coef in enumerate(g):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, factor)
        g = nxt
    return g


def _rs_encode(data: List[int], nsym: int) -> List[int]:
    gen = _rs_generator_poly(nsym)
    res = list(data) + [0] * nsym
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


def _bch_format_bits(ecl_bits: int, mask_pattern: int) -> int:
    data = (ecl_bits << 3) | mask_pattern
    rem = data << 10
    for i in range(4, -1, -1):
        if rem & (1 << (i + 10)):
            rem ^= 0x537 << i
    bits = ((data << 10) | rem) ^ 0x5412
    return bits


def _condicion_mascara(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2 + (r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2 + (r * c) % 3) % 2) == 0
    return (((r + c) % 2 + (r * c) % 3) % 2) == 0


def codificar_matriz_qr(texto: str) -> List[List[int]]:
    """
    Genera la matriz binaria real (1=negro, 0=blanco) de un codigo QR ISO/IEC 18004.
    Usa la libreria 'qrcode' si esta instalada; de lo contrario emplea el motor
    ISO/IEC 18004 Reed-Solomon nativo incluido en este modulo.
    """
    try:
        import qrcode  # type: ignore
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=1,
            border=0,
        )
        qr.add_data(texto)
        qr.make(fit=True)
        return [[1 if cell else 0 for cell in row] for row in qr.get_matrix()]
    except Exception:
        pass

    payload_bytes = texto.encode("utf-8")
    if len(payload_bytes) > 106:
        payload_bytes = payload_bytes[:106]

    version = 1
    for v, (_, data_cw, _, _) in _VERSION_SPECS_L.items():
        if len(payload_bytes) + 2 <= data_cw:
            version = v
            break
    else:
        version = 5

    size, data_codewords, ec_codewords, align_pos = _VERSION_SPECS_L[version]

    # Construir flujo de bits en modo Byte (0100)
    bits: List[int] = [0, 1, 0, 0]
    for i in range(7, -1, -1):
        bits.append((len(payload_bytes) >> i) & 1)
    for b in payload_bytes:
        for i in range(7, -1, -1):
            bits.append((b >> i) & 1)

    capacidad_bits = data_codewords * 8
    terminador = min(4, capacidad_bits - len(bits))
    bits.extend([0] * terminador)
    while len(bits) % 8 != 0:
        bits.append(0)

    codewords: List[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for bit in bits[i : i + 8]:
            val = (val << 1) | bit
        codewords.append(val)

    pad_bytes = [0xEC, 0x11]
    idx_pad = 0
    while len(codewords) < data_codewords:
        codewords.append(pad_bytes[idx_pad % 2])
        idx_pad += 1

    ec = _rs_encode(codewords, ec_codewords)
    all_codewords = codewords + ec

    all_bits: List[int] = []
    for cw in all_codewords:
        for i in range(7, -1, -1):
            all_bits.append((cw >> i) & 1)
    if version in (2, 3, 4, 5):
        all_bits.extend([0] * 7)

    matriz: List[List[Optional[int]]] = [[None for _ in range(size)] for _ in range(size)]
    es_funcion: List[List[bool]] = [[False for _ in range(size)] for _ in range(size)]

    def fijar_funcion(r: int, c: int, val: int) -> None:
        if 0 <= r < size and 0 <= c < size:
            matriz[r][c] = val
            es_funcion[r][c] = True

    def dibujar_finder(r0: int, c0: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                rr, cc = r0 + dr, c0 + dc
                if 0 <= rr < size and 0 <= cc < size:
                    if 0 <= dr <= 6 and 0 <= dc <= 6:
                        negro = dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
                        fijar_funcion(rr, cc, 1 if negro else 0)
                    else:
                        fijar_funcion(rr, cc, 0)

    dibujar_finder(0, 0)
    dibujar_finder(0, size - 7)
    dibujar_finder(size - 7, 0)

    # Patrones de sincronizacion (timing)
    for i in range(8, size - 8):
        v = 1 if i % 2 == 0 else 0
        fijar_funcion(6, i, v)
        fijar_funcion(i, 6, v)

    # Patrones de alineacion
    if align_pos:
        for ar in align_pos:
            for ac in align_pos:
                if (ar < 9 and ac < 9) or (ar < 9 and ac > size - 10) or (ar > size - 10 and ac < 9):
                    continue
                for dr in range(-2, 3):
                    for dc in range(-2, 3):
                        negro = max(abs(dr), abs(dc)) in (0, 2)
                        fijar_funcion(ar + dr, ac + dc, 1 if negro else 0)

    # Modulo oscuro fijo y reserva de informacion de formato
    fijar_funcion(size - 8, 8, 1)
    for i in range(9):
        if not es_funcion[8][i]:
            fijar_funcion(8, i, 0)
        if not es_funcion[i][8]:
            fijar_funcion(i, 8, 0)
    for i in range(8):
        if not es_funcion[8][size - 1 - i]:
            fijar_funcion(8, size - 1 - i, 0)
        if not es_funcion[size - 1 - i][8]:
            fijar_funcion(size - 1 - i, 8, 0)

    # Colocacion en zigzag de arriba-abajo / derecha-izquierda
    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not es_funcion[r][c]:
                    b_val = all_bits[bit_idx] if bit_idx < len(all_bits) else 0
                    bit_idx += 1
                    matriz[r][c] = b_val
        upward = not upward
        col -= 2

    # Aplicar mascara 0 y escribir bits de formato BCH (Nivel L = 01, Mascara = 0)
    mask_id = 0
    salida: List[List[int]] = [[0 for _ in range(size)] for _ in range(size)]
    for r in range(size):
        for c in range(size):
            val = matriz[r][c] or 0
            if not es_funcion[r][c] and _condicion_mascara(mask_id, r, c):
                val ^= 1
            salida[r][c] = val

    fmt = _bch_format_bits(0b01, mask_id)
    # Copia 1 alrededor del finder superior izquierdo
    pos_fmt_1 = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    for i, (r, c) in enumerate(pos_fmt_1):
        salida[r][c] = (fmt >> (14 - i)) & 1

    # Copia 2 dividida entre inferior-izquierdo y superior-derecho
    for i in range(7):
        salida[size - 1 - i][8] = (fmt >> (14 - i)) & 1
    for i in range(7, 15):
        salida[8][size - 15 + i] = (fmt >> (14 - i)) & 1

    return salida


def generar_imagen_qr_pil(texto_qr: str, box_size: int = 8, border: int = 4) -> Image.Image:
    matriz = codificar_matriz_qr(texto_qr)
    n = len(matriz)
    dim = (n + 2 * border) * box_size
    img = Image.new("RGB", (dim, dim), "white")
    draw = ImageDraw.Draw(img)
    for r in range(n):
        for c in range(n):
            if matriz[r][c] == 1:
                x0 = (c + border) * box_size
                y0 = (r + border) * box_size
                draw.rectangle([x0, y0, x0 + box_size - 1, y0 + box_size - 1], fill="black")
    return img


def generar_ticket_ingreso_png(
    id_reserva: str,
    codigo_qr: str,
    cliente: str,
    patente: str,
    id_estacionamiento: str,
    propietario: str,
    fecha: str,
    hora_inicio: str,
    hora_fin: str,
    estado: str,
) -> bytes:
    """Genera una imagen PNG real de Ticket de Ingreso con Codigo QR escaneable."""
    qr_img = generar_imagen_qr_pil(codigo_qr, box_size=8, border=4)
    qr_w, qr_h = qr_img.size

    ancho = max(440, qr_w + 100)
    alto = qr_h + 260
    ticket = Image.new("RGB", (ancho, alto), "white")
    draw = ImageDraw.Draw(ticket)
    font = ImageFont.load_default()

    # Marco del ticket
    draw.rectangle([8, 8, ancho - 9, alto - 9], outline="black", width=2)
    draw.rectangle([8, 8, ancho - 9, 54], fill="#1e293b")
    draw.text((22, 24), "SIGE - TICKET DE INGRESO Y SALIDA QR", fill="white", font=font)

    lineas = [
        f"Reserva:         {id_reserva}   [Estado: {estado}]",
        f"Estacionamiento: {id_estacionamiento} ({propietario})",
        f"Cliente:         {cliente[:34]}",
        f"Patente:         {patente}",
        f"Fecha y Horario: {fecha} | {hora_inicio} a {hora_fin}",
        f"Tarifa Ley 20967: $25/min real usado (Sobreestadia: $125/min)",
    ]
    y_txt = 68
    for ln in lineas:
        draw.text((22, y_txt), ln, fill="black", font=font)
        y_txt += 20

    # Pegar el QR centrado con zona blanca limpia (quiet zone)
    qr_x = (ancho - qr_w) // 2
    qr_y = y_txt + 8
    ticket.paste(qr_img, (qr_x, qr_y))

    draw.text((22, qr_y + qr_h + 12), f"Payload QR: {codigo_qr[:52]}", fill="#334155", font=font)

    buf = io.BytesIO()
    ticket.save(buf, format="PNG")
    return buf.getvalue()


def decodificar_qr_desde_bytes(image_bytes: bytes) -> Tuple[bool, str, str]:
    """
    Decodifica opticamente un codigo QR real desde los bytes de una imagen (camara o archivo PNG/JPG)
    utilizando OpenCV (cv2.QRCodeDetector).
    Retorna: (exito, payload_completo, id_reserva_extraido)
    """
    try:
        import cv2
        import numpy as np

        arr = np.frombuffer(image_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return False, "No se pudo leer el formato de imagen proporcionado.", ""

        detector = cv2.QRCodeDetector()

        # Intento 1: imagen directa
        data, _, _ = detector.detectAndDecode(img)
        if data:
            return True, data.strip(), extraer_id_reserva_desde_qr(data)

        # Intento 2: escala de grises + umbralizacion Otsu (ideal para fotos con camara web)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        data, _, _ = detector.detectAndDecode(gray)
        if data:
            return True, data.strip(), extraer_id_reserva_desde_qr(data)

        _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        data, _, _ = detector.detectAndDecode(thresh)
        if data:
            return True, data.strip(), extraer_id_reserva_desde_qr(data)

        # Intento 3: redimensionado x1.5 por si el QR es pequeno en la foto
        ampliada = cv2.resize(gray, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
        data, _, _ = detector.detectAndDecode(ampliada)
        if data:
            return True, data.strip(), extraer_id_reserva_desde_qr(data)

        return False, "No se detecto ningun codigo QR valido en la imagen. Acerca o centra el ticket.", ""
    except Exception as e:
        return False, f"Error en el lector optico QR: {e}", ""
