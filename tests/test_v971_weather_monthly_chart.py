"""Integration tests for v9.7.1: 30-day forecast horizon (14 numerical + 16 statistical) and Monthly Overview Chart in Weather modal."""
from datetime import date, timedelta
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.user import User
from app.services import weather_service


def test_v971_weather_30day_horizon_and_monthly_overview_chart(client, app, monkeypatch):
    """Verify Weather modal renders the 30-day overview chart canvas and /weather/api/forecast returns 30 days (14 + 16)."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    def fake_fetch(url: str, timeout: int = 8, retries: int = 3) -> dict:
        if "https://api.open-meteo.com" in url:
            today = date.today()
            days_iso = [(today + timedelta(days=i)).isoformat() for i in range(14)]
            return {
                "current": {
                    "temperature_2m": 8.5,
                    "apparent_temperature": 7.0,
                    "relative_humidity_2m": 72,
                    "precipitation": 0.0,
                    "weather_code": 1,
                    "wind_speed_10m": 11.0,
                    "is_day": 1,
                },
                "daily": {
                    "time": days_iso,
                    "weather_code": [1] * 14,
                    "temperature_2m_max": [12.0 + (i % 4) for i in range(14)],
                    "temperature_2m_min": [3.0 + (i % 3) for i in range(14)],
                    "precipitation_sum": [2.4 if i % 5 == 0 else 0.0 for i in range(14)],
                    "precipitation_probability_max": [70 if i % 5 == 0 else 10 for i in range(14)],
                    "wind_speed_10m_max": [20.0] * 14,
                    "sunrise": [f"{d}T07:00" for d in days_iso],
                    "sunset": [f"{d}T16:05" for d in days_iso],
                    "uv_index_max": [2.0] * 14,
                },
                "hourly": {
                    "temperature_2m": [8.0] * (14 * 24),
                    "precipitation": [0.0] * (14 * 24),
                    "wind_speed_10m": [10.0] * (14 * 24),
                    "weather_code": [1] * (14 * 24),
                },
            }
        if "archive-api.open-meteo.com" in url:
            return {
                "hourly": {
                    "temperature_2m": [5.0 + (h % 5) for h in range(16 * 24)],
                    "precipitation": [0.3 if (h % 24 == 14) else 0.0 for h in range(16 * 24)],
                    "wind_speed_10m": [16.0] * (16 * 24),
                }
            }
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(weather_service, "_fetch_json", fake_fetch)

    admin = User(username="v971_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v971_admin", "password": "pass123"})

    # 1. Modal template renders the 30-day monthly overview chart panel & canvas
    desk_resp = client.get("/")
    assert desk_resp.status_code == 200
    html = desk_resp.data.decode("utf-8")
    assert 'id="weatherMonthlyChartPanel"' in html
    assert 'id="weatherMonthlyChartCanvas"' in html
    assert "renderMonthlyChart" in html

    # 2. Forecast API returns 30 days (14 forecast + 16 statistical) with daily min/max/precip/wind values
    fc_resp = client.get("/weather/api/forecast")
    assert fc_resp.status_code == 200
    data = fc_resp.get_json()
    assert data["status"] == "ok"
    assert data["forecast_count"] == 14
    assert data["statistical_count"] == 16
    assert len(data["days"]) == 30
    assert data["days"][0]["source"] == "forecast"
    assert data["days"][13]["source"] == "forecast"
    assert data["days"][14]["source"] == "statistical"
    assert data["days"][29]["source"] == "statistical"
    assert data["days"][29]["temp_min"] is not None
    assert data["days"][29]["temp_max"] is not None
    assert data["days"][29]["wind_max"] == 16.0
