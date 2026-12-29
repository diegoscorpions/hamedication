"""Constants for the medication integration."""

DOMAIN = "control_medicacion"
PLATFORMS = ["sensor", "binary_sensor", "switch"]
EVENT_REMINDER = f"{DOMAIN}_recordatorio"
EVENT_TAKEN = f"{DOMAIN}_toma_realizada"
EVENT_LOW_STOCK = f"{DOMAIN}_stock_bajo"
