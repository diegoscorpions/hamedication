"""Measurement validation without clinical interpretation."""

from datetime import datetime, timezone
import math
import re

METRICS = {
    "temperatura": ("Temperatura", "°C"),
    "saturacion": ("Saturación", "%"),
    "frecuencia_cardiaca": ("Frecuencia cardiaca", "lpm"),
    "tos": ("Tos", "veces"),
}


def validate_metric(metric, unit, interval):
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", metric):
        raise ValueError("El tipo debe ser un identificador como temperatura o glucosa")
    if not unit.strip() or len(unit) > 32:
        raise ValueError("La unidad es obligatoria y debe tener como máximo 32 caracteres")
    if metric in METRICS and unit != METRICS[metric][1]:
        raise ValueError(f"La unidad de {metric} debe ser {METRICS[metric][1]}")
    if isinstance(interval, bool) or not isinstance(interval, int) or not 0 <= interval <= 1440:
        raise ValueError("El intervalo debe ser un entero entre 0 y 1440 minutos")
    if metric == "tos" and interval == 0:
        raise ValueError("El recuento de tos requiere un intervalo positivo")


def measurement_value(value, metric):
    if isinstance(value, bool):
        raise ValueError("El valor debe ser numérico")
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as err:
        raise ValueError("El valor debe ser numérico") from err
    if not math.isfinite(number):
        raise ValueError("El valor debe ser finito")
    if metric == "saturacion" and not 0 <= number <= 100:
        raise ValueError("La saturación debe estar entre 0 y 100")
    if metric in ("frecuencia_cardiaca", "tos") and number < 0:
        raise ValueError("El valor no puede ser negativo")
    if metric == "tos" and not number.is_integer():
        raise ValueError("El recuento de tos debe ser entero")
    return number


def timestamp(value=None):
    """Normalize aware timestamps; never guess a time zone."""
    if value is None:
        return datetime.now(timezone.utc)
    try:
        result = datetime.fromisoformat(value)
    except (ValueError, TypeError) as err:
        raise ValueError("Usa fecha ISO 8601 con zona horaria") from err
    if result.tzinfo is None:
        raise ValueError("La fecha necesita zona horaria")
    return result.astimezone(timezone.utc)


def date_range(start=None, end=None):
    start_time = timestamp(start).timestamp() if start else None
    end_time = timestamp(end).timestamp() if end else None
    if start_time is not None and end_time is not None and start_time > end_time:
        raise ValueError("La fecha inicial no puede ser posterior a la final")
    return start_time, end_time
