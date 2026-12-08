# # Простая версия
# import re
# import requests
# from bs4 import BeautifulSoup
#
# # Координаты для Open-Meteo (на примере Фастова)
# LATITUDE = 50.0782
# LONGITUDE = 29.9161
#
# HEADERS = {
#     "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
# } # Имитация работы браузера
#
#
# # --- Источник 1: Open-Meteo API (Основной) ---
# def fetch_from_open_meteo() -> float | None:
#     url = f"https://api.open-meteo.com/v1/forecast?latitude={LATITUDE}&longitude={LONGITUDE}&current=temperature_2m"
#     try:
#         response = requests.get(url, timeout=5)
#         if response.status_code == 200:
#             data = response.json()
#             return float(data["current"]["temperature_2m"])
#     except Exception:
#         pass
#     return None
#
#
# # --- Источник 2: Sinoptik.ua (Резерв 1) ---
# def fetch_from_sinoptik() -> float | None:
#     url = "https://sinoptik.ua/погода-фастов"
#     try:
#         response = requests.get(url, headers=HEADERS, timeout=5)
#         if response.status_code == 200:
#             soup = BeautifulSoup(response.text, "html.parser")
#             temp_element = soup.select_one(".R1ENpvZz")
#             if temp_element:
#                 # Извлекаем число (например, "+18°C" -> 18.0, "-3°C" -> -3.0)
#                 match = re.search(r"[-+]?\d+", temp_element.text)
#                 if match:
#                     return float(match.group())
#     except Exception:
#         pass
#     return None
#
#
# # --- Источник 3: Meteofor.com.ua (Резерв 2) ---
# def fetch_from_meteofor() -> float | None:
#     url = "https://meteofor.com.ua/weather-fastiv-4948/"
#     try:
#         response = requests.get(url, headers=HEADERS, timeout=5)
#         if response.status_code == 200:
#             soup = BeautifulSoup(response.text, "html.parser")
#             # Находим блок с текущей температурой
#             temp_element = soup.select_one(".temperature .unit_temperature_c")
#             if temp_element:
#                 match = re.search(r"[-+]?\d+", temp_element.text)
#                 if match:
#                     return float(match.group())
#     except Exception:
#         pass
#     return None
#
#
# # --- Основная функция с отказоустойчивостью (Failover) ---
# def get_outdoor_temperature() -> dict:
#     sources = [
#         ("Open-Meteo (API)", fetch_from_open_meteo),
#         ("Sinoptik (Scrape)", fetch_from_sinoptik),
#         ("Meteofor (Scrape)", fetch_from_meteofor),
#     ]
#
#     for source_name, fetch_func in sources:
#         temp = fetch_func()
#         if temp is not None:
#             return {
#                 "status": "success",
#                 "temperature": temp,
#                 "source": source_name,
#                 "unit": "°C",
#             }
#
#     return {
#         "status": "error",
#         "message": "Ни один из источников погоды недоступен",
#         "temperature": None,
#     }
#
#
# if __name__ == "__main__":
#     # Локальная проверка работы
#     result = get_outdoor_temperature()
#     print("Результат опроса:", result)
#

# Версия с логами и прогнозом на несколько часов (6). А так же установке тренда - "куда идем"
from datetime import datetime
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re
from bs4 import BeautifulSoup
import requests

LATITUDE = 50.0782
LONGITUDE = 29.9161
HOURS_AHEAD = 6
TREND_THRESHOLD = 0.5  # порог в °C для определения роста/падения

LOG_FILE = Path(__file__).resolve().parent / "logs" / "weather_service.log"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


def _setup_logger() -> logging.Logger:
    logger = logging.getLogger("weather_service")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if logger.handlers:
        return logger

    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=512_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    logger.addHandler(console_handler)
    logger.addHandler(file_handler)
    return logger


logger = _setup_logger()


def _extract_temperature(raw_text: str, source_name: str) -> float | None:
    match = re.search(r"[-+]?\d+(?:[.,]\d+)?", raw_text)
    if not match:
        logger.warning(
            "%s: не удалось извлечь число из строки %r",
            source_name,
            raw_text.strip(),
        )
        return None
    return float(match.group(0).replace(",", "."))


def _calculate_trend(current_temp: float, future_temp: float) -> tuple[str, float]:
    delta = round(future_temp - current_temp, 1)
    if delta <= -TREND_THRESHOLD:
        return "падает", delta
    if delta >= TREND_THRESHOLD:
        return "растёт", delta
    return "стабильно", delta


def fetch_from_open_meteo(hours_ahead: int = HOURS_AHEAD) -> dict | None:
    source_name = "Open-Meteo (API)"
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={LATITUDE}&longitude={LONGITUDE}"
        "&current=temperature_2m"
        "&hourly=temperature_2m"
        "&timezone=auto"
        "&forecast_days=2"
    )
    try:
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        data = response.json()

        current_temp = round(float(data["current"]["temperature_2m"]), 1)
        current_dt = datetime.fromisoformat(data["current"]["time"])

        hourly_times = data["hourly"]["time"]
        hourly_temps = data["hourly"]["temperature_2m"]

        start_idx = 0
        for idx, t_str in enumerate(hourly_times):
            if datetime.fromisoformat(t_str) >= current_dt:
                start_idx = idx
                break

        upcoming = []
        for t_str, t_val in zip(
            hourly_times[start_idx : start_idx + hours_ahead],
            hourly_temps[start_idx : start_idx + hours_ahead],
        ):
            if t_val is not None:
                upcoming.append({
                    "time": t_str.replace("T", " "),
                    "temperature": round(float(t_val), 1),
                })

        if not upcoming:
            logger.warning("%s: пустой почасовой прогноз", source_name)
            return None

        horizon_temp = upcoming[-1]["temperature"]
        trend, delta = _calculate_trend(current_temp, horizon_temp)

        return {
            "status": "success",
            "temperature": current_temp,
            "current_temperature": current_temp,
            "source": source_name,
            "unit": "°C",
            "forecast_hours": upcoming,
            "trend": trend,
            "delta_c": delta,
        }
    except requests.RequestException as exc:
        logger.warning("%s: ошибка сети/HTTP — %s", source_name, exc)
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("%s: неожиданный формат ответа — %s", source_name, exc)
    return None


def fetch_from_sinoptik() -> dict | None:
    source_name = "Sinoptik (Scrape)"
    url = "https://sinoptik.ua/погода-фастов"
    try:
        response = requests.get(url, headers=HEADERS, timeout=5)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        temp_element = soup.select_one(".R1ENpvZz")
        if not temp_element:
            logger.warning(
                "%s: не найден элемент '.R1ENpvZz' (возможна смена вёрстки или антибот/VPN)",
                source_name,
            )
            return None
        temp = _extract_temperature(temp_element.text, source_name)
        if temp is None:
            return None
        temp = round(temp, 1)
        return {
            "status": "success",
            "temperature": temp,
            "current_temperature": temp,
            "source": source_name,
            "unit": "°C",
            "forecast_hours": [],
            "trend": None,
            "delta_c": None,
        }
    except requests.RequestException as exc:
        logger.warning("%s: ошибка сети/HTTP — %s", source_name, exc)
    return None


def fetch_from_meteofor() -> dict | None:
    source_name = "Meteofor (Scrape)"
    url = "https://meteofor.com.ua/weather-fastiv-4948/"
    try:
        response = requests.get(url, headers=HEADERS, timeout=5)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        temp_element = soup.select_one(".temperature .unit_temperature_c")
        if not temp_element:
            logger.warning(
                "%s: не найден элемент '.temperature .unit_temperature_c'",
                source_name,
            )
            return None
        temp = _extract_temperature(temp_element.text, source_name)
        if temp is None:
            return None
        temp = round(temp, 1)
        return {
            "status": "success",
            "temperature": temp,
            "current_temperature": temp,
            "source": source_name,
            "unit": "°C",
            "forecast_hours": [],
            "trend": None,
            "delta_c": None,
        }
    except requests.RequestException as exc:
        logger.warning("%s: ошибка сети/HTTP — %s", source_name, exc)
    return None


def get_outdoor_temperature(hours_ahead: int = HOURS_AHEAD) -> dict:
    sources = [
        ("Open-Meteo (API)", lambda: fetch_from_open_meteo(hours_ahead)),
        ("Sinoptik (Scrape)", fetch_from_sinoptik),
        ("Meteofor (Scrape)", fetch_from_meteofor),
    ]

    for source_name, fetch_func in sources:
        logger.info("Пробуем источник: %s", source_name)
        data = fetch_func()
        if data is not None:
            temp = data["current_temperature"]
            if data.get("trend"):
                logger.info(
                    "Успешно получено %.1f °C от %s | тенденция на %d ч: %s (%+.1f °C)",
                    temp,
                    source_name,
                    len(data["forecast_hours"]),
                    data["trend"],
                    data["delta_c"],
                )
            else:
                logger.info("Успешно получено %.1f °C от %s", temp, source_name)
            return data

    logger.error("Все источники погоды недоступны")
    return {
        "status": "error",
        "message": "Ни один из источников погоды недоступен",
        "temperature": None,
        "current_temperature": None,
        "forecast_hours": [],
        "trend": None,
        "delta_c": None,
    }


if __name__ == "__main__":
    result = get_outdoor_temperature(hours_ahead=HOURS_AHEAD)
    if result["status"] == "success":
        logger.info(
            "Текущая температура: %.1f %s (%s)",
            result["current_temperature"],
            result["unit"],
            result["source"],
        )
        for item in result["forecast_hours"]:
            logger.info("  %s -> %.1f %s", item["time"], item["temperature"], result["unit"])
        if result["trend"] is not None:
            logger.info(
                "Тенденция на %d ч: %s (%+.1f %s)",
                len(result["forecast_hours"]),
                result["trend"],
                result["delta_c"],
                result["unit"],
            )
    else:
        logger.info("Результат опроса: %s", result)