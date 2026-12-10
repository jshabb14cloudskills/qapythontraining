import json
import sys
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen


GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def fetch_json(url):
    try:
        with urlopen(url, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise RuntimeError(
            "The weather service returned HTTP {}.".format(error.code)
        ) from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError("Could not reach the weather service: {}".format(error)) from error
    except json.JSONDecodeError as error:
        raise RuntimeError("The weather service returned invalid JSON.") from error


def find_uk_locations(location_name):
    query = urlencode(
        {
            "name": location_name,
            "count": 10,
            "language": "en",
            "format": "json",
            "countryCode": "GB",
        }
    )
    data = fetch_json("{}?{}".format(GEOCODING_URL, query))
    return [
        location
        for location in data.get("results", [])
        if location.get("country_code", "").upper() == "GB"
    ]


def choose_location(locations):
    if not locations:
        raise RuntimeError("No matching location was found in the UK.")
    if len(locations) == 1:
        return locations[0]

    print("More than one UK location matched:")
    for index, location in enumerate(locations, start=1):
        area = location.get("admin1")
        label = location["name"]
        if area:
            label += ", " + area
        print("  {}. {}".format(index, label))

    while True:
        choice = input("Choose a number: ").strip()
        try:
            index = int(choice)
        except ValueError:
            print("Enter one of the listed numbers.")
            continue
        if 1 <= index <= len(locations):
            return locations[index - 1]
        print("Choose a number from 1 to {}.".format(len(locations)))


def get_forecast(location):
    query = urlencode(
        {
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "daily": (
                "weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max,wind_speed_10m_max"
            ),
            "temperature_unit": "celsius",
            "wind_speed_unit": "kmh",
            "timezone": "auto",
            "forecast_days": 7,
        }
    )
    return fetch_json("{}?{}".format(FORECAST_URL, query))


def daily_value(daily, field, index, fallback="N/A"):
    values = daily.get(field, [])
    if index >= len(values) or values[index] is None:
        return fallback
    return values[index]


def main():
    location_name = input("Enter a UK town or city: ").strip()
    if not location_name:
        print("Please enter a location.")
        return 1

    try:
        locations = find_uk_locations(location_name)
        exact_matches = [
            location
            for location in locations
            if location.get("name", "").casefold() == location_name.casefold()
        ]
        if exact_matches:
            locations = exact_matches
        location = choose_location(locations)
        forecast = get_forecast(location)
    except RuntimeError as error:
        print("Error: {}".format(error), file=sys.stderr)
        return 1

    area = location.get("admin1")
    place = location["name"]
    if area:
        place += ", " + area

    daily = forecast.get("daily", {})
    dates = daily.get("time", [])
    if not dates:
        print("Error: the weather service returned no daily forecast.", file=sys.stderr)
        return 1

    print("\n7-day forecast for {} (UK)".format(place))
    print("Source: Open-Meteo")
    for index, forecast_date in enumerate(dates[:7]):
        parsed_date = date.fromisoformat(forecast_date)
        code = daily_value(daily, "weather_code", index)
        description = WEATHER_CODES.get(code, "Weather code {}".format(code))
        high = daily_value(daily, "temperature_2m_max", index)
        low = daily_value(daily, "temperature_2m_min", index)
        rain = daily_value(daily, "precipitation_probability_max", index)
        wind = daily_value(daily, "wind_speed_10m_max", index)
        print(
            "{}: {} | High {} C, low {} C | Rain chance {}% | Max wind {} km/h".format(
                parsed_date.strftime("%a %d %b"),
                description,
                high,
                low,
                rain,
                wind,
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
