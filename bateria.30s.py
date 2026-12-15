#!/usr/bin/python3
# -*- coding: utf-8 -*-
# <xbar.title>Monitor de carga de batería</xbar.title>
# <xbar.version>1.0</xbar.version>
# <xbar.desc>Potencia, temperatura, salud y alertas de carga. Solo lee datos.</xbar.desc>
# <swiftbar.hideRunInTerminal>true</swiftbar.hideRunInTerminal>
# <swiftbar.hideAbout>true</swiftbar.hideAbout>
"""Monitor de batería para SwiftBar.

Uso:
  bateria.30s.py                          lectura real
  bateria.30s.py --respaldo               lectura real con pmset/system_profiler
  bateria.30s.py --simular JSON [-n N]    N lecturas simuladas, sin notificar ni escribir
JSON es un objeto, o una lista de objetos para simular una secuencia. Usa las claves
de ioreg, más "_temp_c" (°C) y "_espera" (segundos desde la lectura anterior).
"""
import argparse
import csv
import json
import os
import plistlib
import re
import subprocess
import sys
import time

# ───────────── Umbrales configurables ─────────────
ADAPTADOR_MIN_W = 30          # por debajo: cargador insuficiente
CARGA_RAPIDA_W = 70           # desde aquí el cargador permite carga rápida
POTENCIA_MIN_FRACCION = 0.50  # fracción mínima de la potencia nominal que debe entrar
POTENCIA_MAX_EQUIPO_W = 70    # tope del nominal en esa regla (el equipo no aprovecha más)
BATERIA_ALTA_PCT = 80         # desde aquí no se alerta por baja potencia
LECTURAS_BAJA_POTENCIA = 2    # la alerta salta al superar este número de lecturas seguidas
TEMP_ADVERTENCIA_C = 35.0     # por encima: advertencia
TEMP_CRITICA_C = 40.0         # por encima: crítico
ESPERA_AVISO_PCT = 79         # % mínimo para avisar de que la carga quedó en espera
MINUTOS_ENTRE_AVISOS = 10     # tiempo mínimo entre avisos del mismo tipo
REGISTRO_MAX_BYTES = 5 * 1024 * 1024
REGISTROS_ANTIGUOS = 3        # copias rotadas que se conservan
SOLO_RAYO = True              # True: la barra muestra solo un rayo; False: título completo
USAR_SF_SYMBOLS = True        # False: emojis en la barra de menú
# Colores: "modo claro,modo oscuro"
COLORES = {1: "#B25000,#FFB340", 2: "#D70015,#FF6961"}

# ───────────── Rutas ─────────────
CARPETA = os.path.expanduser("~/Library/Application Support/MonitorBateria")
ESTADO = os.path.join(CARPETA, "estado.json")
REGISTRO = os.path.join(CARPETA, "registro.csv")
COLUMNAS = ["fecha", "porcentaje", "w_adaptador", "w_reales", "voltaje_v",
            "corriente_ma", "temperatura_c", "minutos_restantes", "estado"]

NO_DISPONIBLE = 65535
NOMBRES = {"cargando": "Cargando", "espera": "En espera (conectado sin cargar)",
           "bateria": "Con batería", "cargada": "Cargada"}

# Lectura base del modo --simular.
BASE_SIMULADA = {
    "ExternalConnected": True, "IsCharging": True, "FullyCharged": False,
    "CurrentCapacity": 60, "AppleRawCurrentCapacity": 2834, "AppleRawMaxCapacity": 4723,
    "DesignCapacity": 4629, "CycleCount": 7, "_temp_c": 31.0, "Voltage": 12400,
    "Amperage": 2000, "AvgTimeToFull": 60,
    "AdapterDetails": {"Watts": 35, "Description": "pd charger"},
    "PowerTelemetryData": {"SystemPowerIn": 30000},
}


# ───────────── Lectura ─────────────
def ejecutar(*orden):
    return subprocess.run(orden, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=15, check=True).stdout


def leer_ioreg():
    lista = plistlib.loads(ejecutar("/usr/sbin/ioreg", "-rn", "AppleSmartBattery", "-a"))
    if not lista or "CurrentCapacity" not in lista[0]:
        raise ValueError("ioreg no devolvió datos de la batería")
    return lista[0]


def leer_respaldo():
    """Obtiene los datos básicos de pmset y system_profiler."""
    texto = ejecutar("/usr/bin/pmset", "-g", "batt").decode()
    pct = re.search(r"(\d+)%;\s*([^;]+);", texto)
    if not pct:
        raise ValueError("no se encontró ninguna batería")
    d = {"CurrentCapacity": int(pct.group(1)),
         "ExternalConnected": "'AC Power'" in texto,
         "IsCharging": pct.group(2).strip() in ("charging", "finishing charge"),
         "FullyCharged": pct.group(2).strip() == "charged"}
    resto = re.search(r"(\d+):(\d+) remaining", texto)
    if resto and d["IsCharging"]:
        d["AvgTimeToFull"] = int(resto.group(1)) * 60 + int(resto.group(2))
    try:
        info = plistlib.loads(ejecutar("/usr/sbin/system_profiler", "SPPowerDataType", "-xml"))
        for e in info[0]["_items"]:
            salud = e.get("sppower_battery_health_info", {})
            if "sppower_battery_cycle_count" in salud:
                d["CycleCount"] = int(salud["sppower_battery_cycle_count"])
            if "sppower_ac_charger_watts" in e:
                d["AdapterDetails"] = {"Watts": int(e["sppower_ac_charger_watts"])}
    except (subprocess.SubprocessError, OSError, ValueError, KeyError, IndexError):
        pass
    return d


def con_signo(valor):
    """Interpreta enteros negativos publicados como uint64."""
    if valor is not None and valor >= 2 ** 63:
        valor -= 2 ** 64
    return valor


def limpiar(texto):
    """Elimina los caracteres con significado especial en el formato de SwiftBar."""
    return re.sub(r"[|:\x00-\x1f]+", " ", str(texto)).strip()


def interpretar(d):
    """Convierte las claves de ioreg a unidades de uso."""
    m = {"pct": d["CurrentCapacity"], "conectado": bool(d.get("ExternalConnected")),
         "marca": d.get("UpdateTime"), "ciclos": d.get("CycleCount")}
    cargando = bool(d.get("IsCharging"))
    if not m["conectado"]:
        m["estado"] = "bateria"
    elif d.get("FullyCharged") or (m["pct"] >= 100 and not cargando):
        m["estado"] = "cargada"
    else:
        m["estado"] = "cargando" if cargando else "espera"

    # Temperature está en décimas de kelvin (3090 = 309.0 K = 35.85 °C). Verificado en
    # una MacBook Air M4 (Mac16,12) contra el sensor térmico "gas gauge battery".
    if "_temp_c" in d:
        m["temp"] = float(d["_temp_c"])
    else:
        m["temp"] = d["Temperature"] / 10 - 273.15 if d.get("Temperature") else None

    m["voltios"] = d["Voltage"] / 1000 if d.get("Voltage") else None
    m["ma"] = con_signo(d.get("Amperage", d.get("InstantAmperage")))

    ad = d.get("AdapterDetails") or {}
    m["w_adaptador"] = (ad.get("Watts") or None) if m["conectado"] else None
    m["cargador"] = limpiar(ad.get("Name") or ad.get("Description") or "") or None
    m["fabricante"] = limpiar(ad.get("Manufacturer") or "") or None

    # SystemPowerIn (mW) mide lo que entra por el puerto; V × A solo lo que va a la batería.
    m["w_reales"], m["origen_w"] = None, None
    if m["conectado"]:
        entrada = (d.get("PowerTelemetryData") or {}).get("SystemPowerIn")
        if entrada:
            m["w_reales"], m["origen_w"] = entrada / 1000, "telemetría"
        elif m["voltios"] and m["ma"] and m["ma"] > 0:
            m["w_reales"], m["origen_w"] = m["voltios"] * m["ma"] / 1000, "V × A de la batería"

    maxima, actual = d.get("AppleRawMaxCapacity"), d.get("AppleRawCurrentCapacity")
    m["cap_max"], m["cap_diseno"] = maxima, d.get("DesignCapacity")
    m["minutos"], m["calculado"] = None, False
    if m["estado"] == "cargando":
        promedio = d.get("AvgTimeToFull")
        if promedio and 0 < promedio < NO_DISPONIBLE:
            m["minutos"] = promedio
        elif maxima and actual is not None and m["ma"] and m["ma"] > 0:
            m["minutos"] = round(max(0, maxima - actual) / m["ma"] * 60)
            m["calculado"] = True
    return m


# ───────────── Evaluación ─────────────
def evaluar(m, estado):
    """Devuelve las alertas activas como {tipo: (nivel, mensaje)}; 1 advertencia, 2 crítico."""
    alertas = {}
    nominal, reales = m["w_adaptador"], m["w_reales"]
    if nominal and nominal < ADAPTADOR_MIN_W:
        alertas["cargador"] = (1, "Cargador por debajo de lo recomendado "
                                  f"({nominal} W; mínimo {ADAPTADOR_MIN_W} W)")

    baja = (m["estado"] == "cargando" and m["pct"] < BATERIA_ALTA_PCT
            and nominal and nominal >= ADAPTADOR_MIN_W and reales is not None
            and reales < POTENCIA_MIN_FRACCION * min(nominal, POTENCIA_MAX_EQUIPO_W))
    if not baja:
        estado["lecturas_baja"] = 0
    elif m["marca"] is None or m["marca"] != estado.get("marca"):
        # Un refresco manual sobre la misma medición de macOS no suma otra lectura.
        estado["lecturas_baja"] = estado.get("lecturas_baja", 0) + 1
    estado["marca"] = m["marca"]
    if estado["lecturas_baja"] > LECTURAS_BAJA_POTENCIA:
        alertas["potencia"] = (1, "Entra menos potencia de la esperada "
                                  "(revisa cable/puerto/hub)")

    if m["temp"] is not None:
        if m["temp"] > TEMP_CRITICA_C:
            alertas["temperatura"] = (2, f"Temperatura crítica de la batería: {m['temp']:.1f} °C")
        elif m["temp"] > TEMP_ADVERTENCIA_C:
            alertas["temperatura"] = (1, f"Batería caliente: {m['temp']:.1f} °C")
    return alertas


def decidir_avisos(m, alertas, estado, ahora):
    """Devuelve los avisos por enviar y actualiza el estado."""
    avisos = []
    enviados = estado.setdefault("enviados", {})
    niveles = estado.setdefault("niveles", {})

    def permitido(clave):
        return ahora - enviados.get(clave, 0) >= MINUTOS_ENTRE_AVISOS * 60

    for tipo in ("cargador", "potencia", "temperatura"):
        nivel, mensaje = alertas.get(tipo, (0, ""))
        avisado = min(niveles.get(tipo, 0), nivel)
        clave = f"{tipo}_{nivel}"
        if nivel > avisado and permitido(clave):
            avisos.append(("🔴 Crítico" if nivel == 2 else "⚠️ Advertencia", mensaje))
            enviados[clave] = ahora
            avisado = nivel
        niveles[tipo] = avisado

    # Los avisos de fin de carga salen una sola vez por conexión y solo tras haber cargado.
    if not m["conectado"]:
        estado["fin_avisado"], estado["ha_cargado"] = [], False
    elif m["estado"] == "cargando":
        estado["ha_cargado"] = True
    elif estado.get("ha_cargado") and m["estado"] not in estado.setdefault("fin_avisado", []):
        if m["estado"] == "cargada":
            aviso = ("🔋 Batería cargada", f"La batería llegó al {m['pct']}%")
        elif m["pct"] >= ESPERA_AVISO_PCT:
            aviso = ("🔌 Carga en espera", f"macOS pausó la carga al {m['pct']}%")
        else:
            aviso = None
        if aviso and permitido(m["estado"]):
            avisos.append(aviso)
            enviados[m["estado"]] = ahora
            estado["fin_avisado"].append(m["estado"])
    return avisos


# ───────────── Persistencia ─────────────
def cargar_estado():
    try:
        with open(ESTADO, encoding="utf-8") as f:
            datos = json.load(f)
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def guardar_estado(estado):
    temporal = f"{ESTADO}.{os.getpid()}.tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(estado, f)
    os.replace(temporal, ESTADO)


def registrar(m, ahora):
    if os.path.exists(REGISTRO) and os.path.getsize(REGISTRO) > REGISTRO_MAX_BYTES:
        for i in range(REGISTROS_ANTIGUOS, 0, -1):
            origen = REGISTRO if i == 1 else os.path.join(CARPETA, f"registro.{i - 1}.csv")
            if os.path.exists(origen):
                os.replace(origen, os.path.join(CARPETA, f"registro.{i}.csv"))
    nuevo = not os.path.exists(REGISTRO)

    def num(valor, decimales):
        return "" if valor is None else f"{valor:.{decimales}f}"

    with open(REGISTRO, "a", newline="", encoding="utf-8") as f:
        salida = csv.writer(f)
        if nuevo:
            salida.writerow(COLUMNAS)
        salida.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ahora)), m["pct"],
                         num(m["w_adaptador"], 0), num(m["w_reales"], 1), num(m["voltios"], 2),
                         num(m["ma"], 0), num(m["temp"], 1), num(m["minutos"], 0), m["estado"]])


def notificar(titulo, mensaje):
    # Los textos viajan como argumentos, nunca dentro del código AppleScript.
    subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e",
                    "display notification (item 2 of argv) with title (item 1 of argv)",
                    "-e", "end run", titulo, mensaje],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)


# ───────────── Presentación ─────────────
def duracion(minutos):
    horas, resto = divmod(int(minutos), 60)
    return f"{horas}h{resto:02d}m" if horas else f"{resto}m"


def mostrar(m, alertas):
    lineas = []
    nivel = max([n for n, _ in alertas.values()], default=0)
    partes = [f"{m['pct']}%"]
    if m["estado"] == "cargando":
        simbolo, emoji = "bolt.fill", "⚡"
        if m["w_reales"] is not None:
            partes.append(f"{m['w_reales']:.0f}W")
    elif m["estado"] == "bateria":
        cuarto = min(100, max(0, round(m["pct"] / 25) * 25))
        simbolo, emoji = f"battery.{cuarto}", "🔋"
    else:
        simbolo, emoji = "powerplug.fill", "🔌"
        partes.append("en espera" if m["estado"] == "espera" else "cargada")
    # En espera o cargada, la temperatura solo aparece en la barra si está en alerta.
    if m["temp"] is not None and (m["estado"] in ("cargando", "bateria")
                                  or "temperatura" in alertas):
        partes.append(f"{m['temp']:.0f}°C")
    if m["minutos"] is not None:
        partes.append(duracion(m["minutos"]))
    titulo = " · ".join(partes)
    color = f" color={COLORES[nivel]} sfcolor={COLORES[nivel]}" if nivel else ""
    resumen = titulo
    if SOLO_RAYO:
        titulo, simbolo, emoji = "", "bolt.fill", "⚡"
    if USAR_SF_SYMBOLS:
        lineas.append(f"{titulo} | sfimage={simbolo}{color}")
    else:
        lineas.append(f"{emoji} {titulo}" + (f" |{color}" if color else ""))
    lineas.append("---")
    if SOLO_RAYO:
        lineas += [resumen, "---"]

    for n, mensaje in sorted(alertas.values(), reverse=True):
        lineas.append(f"{'🔴' if n == 2 else '⚠️'} {mensaje} | color={COLORES[n]}")
    if alertas:
        lineas.append("---")

    lineas.append(f"Estado: {NOMBRES[m['estado']]} ({m['pct']}%)")
    if m["estado"] == "espera" and m["ma"] is not None and m["ma"] < -50:
        lineas.append("El cargador no cubre el consumo: la batería se está descargando")
    if m["estado"] == "cargando":
        if m["minutos"] is None:
            lineas.append("Tiempo hasta el 100%: no disponible")
        else:
            lineas.append(f"Tiempo hasta el 100%: {duracion(m['minutos'])}"
                          + (" (calculado)" if m["calculado"] else ""))
            if m["calculado"]:
                lineas.append("Del 80% al 100% la carga es más lenta | size=11")
    lineas.append("---")

    if m["conectado"]:
        nombre = " ".join(x for x in (m["fabricante"], m["cargador"]) if x)
        lineas.append(f"Cargador: {nombre or 'sin identificar'}")
        nominal = f"{m['w_adaptador']} W" if m["w_adaptador"] else "no disponible"
        lineas.append(f"Potencia del adaptador: {nominal}")
        if m["w_adaptador"] and m["w_adaptador"] >= CARGA_RAPIDA_W:
            lineas.append("🚀 Permite carga rápida")
        lineas.append("Potencia real que entra: " + (
            f"{m['w_reales']:.1f} W ({m['origen_w']})" if m["w_reales"] is not None
            else "no disponible"))
        lineas.append("---")

    if m["voltios"] is not None:
        lineas.append(f"Voltaje: {m['voltios']:.2f} V")
    if m["ma"] is not None:
        lineas.append(f"Corriente: {m['ma']:+d} mA")
        if m["voltios"] is not None:
            lineas.append(f"Potencia en la batería: {m['voltios'] * m['ma'] / 1000:+.1f} W")
    if m["temp"] is not None:
        lineas.append(f"Temperatura de la batería: {m['temp']:.1f} °C")
    if m["cap_max"] and m["cap_diseno"]:
        lineas.append(f"Salud: {m['cap_max'] / m['cap_diseno'] * 100:.0f}% "
                      f"({m['cap_max']} de {m['cap_diseno']} mAh)")
    if m["ciclos"] is not None:
        lineas.append(f"Ciclos: {m['ciclos']}")
    lineas.append("---")
    if os.path.exists(REGISTRO):
        lineas.append(f'Abrir registro | bash="/usr/bin/open" param1="{REGISTRO}" terminal=false')
    else:
        lineas.append("Abrir registro (aún vacío)")
    lineas.append("Refrescar | refresh=true")
    print("\n".join(lineas))


# ───────────── Ejecución ─────────────
def mezclar(base, cambios):
    salida = dict(base)
    for clave, valor in cambios.items():
        if isinstance(valor, dict) and isinstance(salida.get(clave), dict):
            valor = mezclar(salida[clave], valor)
        salida[clave] = valor
    return salida


def simular(texto, repeticiones):
    """Procesa lecturas ficticias con el estado en memoria, sin notificar ni escribir."""
    casos = json.loads(texto)
    casos = casos if isinstance(casos, list) else [casos]
    estado, ahora, numero = {}, time.time(), 0
    for caso in casos:
        for _ in range(repeticiones):
            numero += 1
            ahora += caso.get("_espera", 30)
            m = interpretar(mezclar(BASE_SIMULADA, dict(caso, UpdateTime=numero)))
            alertas = evaluar(m, estado)
            avisos = decidir_avisos(m, alertas, estado, ahora)
            print(f"=== Lectura simulada {numero} ===")
            mostrar(m, alertas)
            for titulo, mensaje in avisos:
                print(f">>> NOTIFICACIÓN: {titulo}: {mensaje}")


def principal():
    ap = argparse.ArgumentParser(description="Monitor de batería para SwiftBar")
    ap.add_argument("--simular", metavar="JSON")
    ap.add_argument("-n", "--lecturas", type=int, default=1)
    ap.add_argument("--respaldo", action="store_true")
    args = ap.parse_args()
    if args.simular is not None:
        simular(args.simular, args.lecturas)
        return

    try:
        if args.respaldo:
            raise ValueError("respaldo solicitado")
        datos = leer_ioreg()
    except (subprocess.SubprocessError, OSError, ValueError, plistlib.InvalidFileException):
        datos = leer_respaldo()
    m = interpretar(datos)
    ahora = time.time()
    estado = cargar_estado()
    alertas = evaluar(m, estado)
    avisos = decidir_avisos(m, alertas, estado, ahora)
    try:
        os.makedirs(CARPETA, exist_ok=True)
        guardar_estado(estado)
        if m["conectado"]:
            registrar(m, ahora)
        guardado = True
    except OSError:
        guardado = False
    mostrar(m, alertas)
    sys.stdout.flush()
    # Sin estado guardado no hay control de repetición, así que no se notifica.
    if guardado:
        for titulo, mensaje in avisos:
            notificar(titulo, mensaje)


if __name__ == "__main__":
    try:
        principal()
    except Exception as error:  # La barra siempre debe mostrar algo legible.
        if "--simular" in sys.argv:
            raise
        print("Batería: error | sfimage=exclamationmark.triangle")
        print("---")
        print(limpiar(error) or type(error).__name__)
        print("Refrescar | refresh=true")
