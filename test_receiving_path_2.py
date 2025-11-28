# -*- coding: utf-8 -*-
# mavsdk_grid_flight.py
import sys
import json
import math
import asyncio
from typing import List, Tuple

from generar_puntos import generar_malla
from mavsdk import System
from mavsdk.telemetry import LandedState


# --------- Utilidades ----------
def haversine_m(lat1, lon1, lat2, lon2) -> float:
    """Distancia geodésica aproximada en metros (haversine)."""
    R = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


async def wait_connected(drone: System, timeout: int = 20) -> None:
    """Espera conexión con el autopiloto."""
    try:
        async with asyncio.timeout(timeout):
            async for state in drone.core.connection_state():
                if state.is_connected:
                    print("✅ Conectado al autopiloto", flush=True)
                    return
    except asyncio.TimeoutError:
        pass
    raise RuntimeError("No se logró conexión con el autopiloto a tiempo.")


async def wait_health(drone: System, require_gps: bool = True, timeout: int = 30) -> None:
    """Espera salud básica; para pruebas en banco usar require_gps=False."""
    try:
        async with asyncio.timeout(timeout):
            async for h in drone.telemetry.health():
                basics_ok = (
                    h.is_gyrometer_calibration_ok
                    and h.is_accelerometer_calibration_ok
                    and h.is_magnetometer_calibration_ok
                    and h.is_home_position_ok
                )
                if require_gps:
                    basics_ok = basics_ok and h.is_global_position_ok
                if basics_ok:
                    print("✅ Salud OK (sensores y home listos)", flush=True)
                    return
    except asyncio.TimeoutError:
        pass
    raise RuntimeError("Salud de sensores no apta para armar en el tiempo esperado.")


async def wait_altitude(drone: System, target_alt_m: float, timeout: int = 40) -> None:
    """Espera hasta alcanzar ~95% de la altitud relativa objetivo."""
    thr = target_alt_m * 0.95
    try:
        async with asyncio.timeout(timeout):
            async for pos in drone.telemetry.position():
                rel = getattr(pos, "relative_altitude_m", 0.0)
                print(f" Altitud relativa: {rel:.2f} m", flush=True)
                if rel >= thr:
                    return
    except asyncio.TimeoutError:
        pass
    raise RuntimeError("No se alcanzó la altitud objetivo a tiempo.")


async def wait_landed_state(drone: System, target: LandedState, timeout: int = 120) -> bool:
    """Espera un estado de aterrizaje específico."""
    try:
        async with asyncio.timeout(timeout):
            async for ls in drone.telemetry.landed_state():
                if ls == target:
                    return True
    except asyncio.TimeoutError:
        return False
    return False


async def current_abs_altitude_m(drone: System) -> float:
    """Lee una sola muestra de altitud absoluta (AMSL)."""
    pos = await anext(drone.telemetry.position())
    # MAVSDK Position tiene absolute_altitude_m (AMSL)
    return float(getattr(pos, "absolute_altitude_m", float("nan")))


async def current_lat_lon(drone: System) -> Tuple[float, float]:
    """Lee una sola muestra de lat/lon actuales."""
    pos = await anext(drone.telemetry.position())
    return float(pos.latitude_deg), float(pos.longitude_deg)


async def goto_and_wait(
    drone: System,
    lat: float,
    lon: float,
    keep_abs_alt: float,
    tol_m: float = 0.7,
    dwell_s: float = 2.0,
    poll: float = 0.5,
) -> None:
    """
    Usa action.goto_location con altitud ABSOLUTA (AMSL) y espera hasta estar
    dentro de la tolerancia. Mantiene altitud absoluta pasada en keep_abs_alt.
    """
    await drone.action.goto_location(lat, lon, keep_abs_alt, float("nan"))

    while True:
        pos = await anext(drone.telemetry.position())
        curr_lat, curr_lon = pos.latitude_deg, pos.longitude_deg
        d = haversine_m(curr_lat, curr_lon, lat, lon)
        print(f"  Distancia al target: {d:.2f} m", flush=True)
        if d <= tol_m:
            print("  Dentro de tolerancia. Manteniendo posición...", flush=True)
            await asyncio.sleep(dwell_s)
            break
        await asyncio.sleep(poll)


# --------- Flujo principal ----------
async def mission_grid_with_mavsdk(
    puntos_generados: List[List[Tuple[float, float]]],
    port: str = "/dev/ttyAMA0",
    baud: int = 57600,
    takeoff_alt: float = 3.0,
    require_gps: bool = True,
) -> None:
    """
    Ejecuta un barrido por malla (serpentina por filas).
    - En Linux/RPi: system_address típico: serial:///dev/ttyACM0:57600
    - En Windows:   system_address típico: serial://COM3:57600
    """
    drone = System()

    # Construcción de dirección serial para MAVSDK
    # (en Linux/RPi usar /dev/ttyACM0 o /dev/ttyAMA0; en Win usar COMx)
    system_address = f"serial:///{port}:{baud}" if port.startswith("/dev/") else f"serial://{port}:{baud}"
    print(f"Conectando vía {system_address} ...", flush=True)
    await drone.connect(system_address=system_address)

    await wait_connected(drone)
    await asyncio.sleep(2)  # margen para flujos iniciales

    await wait_health(drone, require_gps=require_gps)

    print("Armando...", flush=True)
    await drone.action.arm()
    print("✅ ARMADO", flush=True)

    print(f"Despegando a {takeoff_alt:.1f} m (relativos)...", flush=True)
    await drone.action.set_takeoff_altitude(takeoff_alt)
    await drone.action.takeoff()
    await wait_altitude(drone, takeoff_alt, timeout=60)

    # Altitud absoluta actual (AMSL) para mantener durante los saltos con goto
    abs_alt_ref = await current_abs_altitude_m(drone)
    if math.isnan(abs_alt_ref):
        # Como fallback, usa altitud absoluta de la primera muestra tras despegue
        pos = await anext(drone.telemetry.position())
        abs_alt_ref = float(getattr(pos, "absolute_altitude_m", 0.0))
    print(f"Altitud absoluta de referencia: {abs_alt_ref:.2f} m AMSL", flush=True)

    normal = 1  # controla sentido por fila (serpentina)
    filas = len(puntos_generados)
    for fila_idx, puntos in enumerate(puntos_generados):
        puntos_totales = len(puntos)
        print(f"▶️  Fila {fila_idx + 1}/{filas} — puntos: {puntos_totales}", flush=True)

        for i in range(puntos_totales):
            if normal % 2 == 0:
                lat, lon = puntos[-i - 1]
                idx_log = puntos_totales - i - 1
            else:
                lat, lon = puntos[i]
                idx_log = i

            print(f"  → Punto {idx_log + 1}/{puntos_totales}: {(lat, lon)}", flush=True)
            await goto_and_wait(
                drone,
                lat,
                lon,
                keep_abs_alt=abs_alt_ref,
                tol_m=0.7,
                dwell_s=2.0,
                poll=0.5,
            )

        normal += 1

    print("Regresando al lanzamiento (RTL)...", flush=True)
    await drone.action.return_to_launch()
    landed = await wait_landed_state(drone, LandedState.ON_GROUND, timeout=180)
    if not landed:
        print("⚠️ No se confirmó aterrizaje en tiempo; intentando desarmar...", flush=True)

    try:
        await drone.action.disarm()
    except Exception:
        pass


def read_stdin_payload():
    """Lee JSON desde stdin y valida que sea una lista (para generar_malla)."""
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError as e:
        print(json.dumps({"error": "invalid_json", "message": str(e)}))
        sys.exit(1)

    if not isinstance(payload, list):
        print(json.dumps({"error": "expected_list", "received_type": type(payload).__name__}))
        sys.exit(2)
    return payload


async def main():
    try:
        # 1) Leer JSON (lista compatible con tu generar_malla)
        prueba = read_stdin_payload()

        # 2) Generar malla (misma firma que tu código original)
        puntos_generados = generar_malla(prueba)

        # 3) Ejecutar misión con MAVSDK
        #    En RPi típicamente port="/dev/ttyACM0" o "/dev/ttyAMA0"
        await mission_grid_with_mavsdk(
            puntos_generados,
            port="/dev/ttyACM0",   # Ajusta si usas /dev/ttyAMA0 o COM3 en Windows
            baud=57600,            # Cambia a 115200 si no conecta
            takeoff_alt=5.0,
            require_gps=True       # Para banco (sin GPS) puedes poner False
        )

        # 4) Responder JSON de éxito por stdout
        salida = {"success": True, "result": "Recorrido terminado!"}
        print(json.dumps(salida))
        sys.stdout.flush()

    except Exception as e:
        err = {"success": False, "error": type(e).__name__, "message": str(e)}
        print(json.dumps(err))
        sys.stdout.flush()
        # Código de salida distinto de 0 para indicar error al llamador
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
