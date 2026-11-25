"""JSON API routes for the Taskbar Weather Button and 4-Week Weather Forecast Modal (v9.7.0)."""
from flask import jsonify, request
from flask_login import current_user, login_required
from app.blueprints.weather import weather_bp
from app.extensions import db
from app.models.weather import WeatherSearchHistory
from app.services.weather_service import (
    WeatherServiceError,
    get_28_day_forecast,
    get_current_weather,
    get_user_search_history,
    record_search_history,
    resolve_user_home_location,
    search_cities,
)


@weather_bp.route("/api/current", methods=["GET"])
@login_required
def api_current():
    """Return current weather for the authenticated user's configured home city."""
    city, lat, lon = resolve_user_home_location(current_user)
    try:
        current = get_current_weather(lat, lon, city)
        return jsonify({"status": "ok", "current": current}), 200
    except WeatherServiceError as exc:
        return jsonify(
            {
                "status": "error",
                "error": str(exc),
                "current": {"city": city, "temperature": None, "icon_class": "bi-cloud-slash", "icon_color": "#94a3b8"},
            }
        ), 200


@weather_bp.route("/api/geocode", methods=["GET"])
@login_required
def api_geocode():
    """Search cities by name via Open-Meteo Geocoding API."""
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify({"status": "ok", "results": []}), 200
    try:
        results = search_cities(q, count=8)
        return jsonify({"status": "ok", "results": results}), 200
    except WeatherServiceError as exc:
        return jsonify({"status": "error", "error": str(exc), "results": []}), 200


@weather_bp.route("/api/forecast", methods=["GET"])
@login_required
def api_forecast():
    """Return 28-day (14 forecast + 14 statistical) hourly/daily forecast + search history."""
    home_city, home_lat, home_lon = resolve_user_home_location(current_user)

    lat = request.args.get("lat", type=float)
    lon = request.args.get("lon", type=float)
    city = (request.args.get("city") or "").strip()
    country = (request.args.get("country") or "").strip()
    admin1 = (request.args.get("admin1") or "").strip()
    save_history = request.args.get("save_history", "0") == "1"

    is_home = False
    if lat is None or lon is None:
        city, lat, lon = home_city, home_lat, home_lon
        is_home = True
    else:
        if not city:
            city = f"{lat:.2f}, {lon:.2f}"
        if save_history:
            record_search_history(
                user_id=current_user.id,
                city_name=city,
                latitude=lat,
                longitude=lon,
                country=country,
                admin1=admin1,
            )

    try:
        data = get_28_day_forecast(lat, lon, city)
        return jsonify(
            {
                "status": "ok",
                "is_home": is_home,
                "home": {"city": home_city, "lat": home_lat, "lon": home_lon},
                "history": get_user_search_history(current_user.id),
                **data,
            }
        ), 200
    except WeatherServiceError as exc:
        return jsonify(
            {
                "status": "error",
                "error": str(exc),
                "home": {"city": home_city, "lat": home_lat, "lon": home_lon},
                "history": get_user_search_history(current_user.id),
            }
        ), 503


@weather_bp.route("/api/history", methods=["GET"])
@login_required
def api_history():
    """Return the authenticated user's weather search history."""
    return jsonify({"status": "ok", "history": get_user_search_history(current_user.id)}), 200


@weather_bp.route("/api/history/<int:history_id>/delete", methods=["POST"])
@login_required
def api_delete_history(history_id: int):
    """Remove an entry from the authenticated user's weather search history."""
    row = db.session.get(WeatherSearchHistory, history_id)
    if row and row.user_id == current_user.id:
        db.session.delete(row)
        db.session.commit()
    return jsonify({"status": "ok", "history": get_user_search_history(current_user.id)}), 200
