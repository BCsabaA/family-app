"""Service layer for Family Weather: Open-Meteo geocoding, current weather, 14d forecast + 16d 5-year climatology, DB cache, history & i18n (v9.8.0)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from flask_babel import get_locale, gettext as _
from app.extensions import db
from app.models.weather import WeatherCache, WeatherSearchHistory

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

DEFAULT_CITY = "Budapest"
DEFAULT_LAT = 47.4979
DEFAULT_LON = 19.0402

CURRENT_TTL_MINUTES = 25
FORECAST_TTL_HOURS = 3
CLIMATE_TTL_DAYS = 7

RETRYABLE_HTTP_CODES = {429, 500, 502, 503, 504}


class WeatherServiceError(Exception):
    """Raised when external weather data cannot be retrieved."""


def _weekday_names(weekday_idx: int) -> tuple[str, str]:
    """Return localized (short, full) weekday labels for 0=Mon..6=Sun."""
    shorts = [_("Mon"), _("Tue"), _("Wed"), _("Thu"), _("Fri"), _("Sat"), _("Sun")]
    fulls = [
        _("Monday"),
        _("Tuesday"),
        _("Wednesday"),
        _("Thursday"),
        _("Friday"),
        _("Saturday"),
        _("Sunday"),
    ]
    idx = int(weekday_idx) % 7
    return str(shorts[idx]), str(fulls[idx])


def map_wmo_code(code: int | None, is_day: bool = True) -> dict[str, str]:
    """Map WMO weather code to Bootstrap Icon class, color, and localized condition label."""
    c = int(code) if code is not None else 0
    if c == 0:
        return {
            "icon_class": "bi-sun-fill" if is_day else "bi-moon-stars-fill",
            "icon_color": "#facc15" if is_day else "#93c5fd",
            "label": str(_("Clear")),
        }
    if c in (1, 2):
        return {
            "icon_class": "bi-cloud-sun-fill" if is_day else "bi-cloud-moon-fill",
            "icon_color": "#fbbf24" if is_day else "#93c5fd",
            "label": str(_("Partly cloudy")),
        }
    if c == 3:
        return {
            "icon_class": "bi-clouds-fill",
            "icon_color": "#94a3b8",
            "label": str(_("Overcast")),
        }
    if c in (45, 48):
        return {
            "icon_class": "bi-cloud-fog2-fill",
            "icon_color": "#cbd5e1",
            "label": str(_("Foggy")),
        }
    if c in (51, 53, 55, 56, 57):
        return {
            "icon_class": "bi-cloud-drizzle-fill",
            "icon_color": "#38bdf8",
            "label": str(_("Drizzle")),
        }
    if c in (61, 63, 65, 66, 67, 80, 81, 82):
        return {
            "icon_class": "bi-cloud-rain-heavy-fill",
            "icon_color": "#0ea5e9",
            "label": str(_("Rain")),
        }
    if c in (71, 73, 75, 77, 85, 86):
        return {
            "icon_class": "bi-cloud-snow-fill",
            "icon_color": "#e0f2fe",
            "label": str(_("Snow")),
        }
    if c in (95, 96, 99):
        return {
            "icon_class": "bi-cloud-lightning-rain-fill",
            "icon_color": "#f97316",
            "label": str(_("Thunderstorm")),
        }
    return {
        "icon_class": "bi-cloud-fill",
        "icon_color": "#94a3b8",
        "label": str(_("Variable")),
    }


def _localize_current(cur: dict, city_name: str) -> dict:
    """Return a shallow copy of a cached current-weather dict localized for the active Babel locale."""
    out = dict(cur)
    out["city"] = city_name
    meta = map_wmo_code(out.get("weather_code", 0), is_day=bool(out.get("is_day", True)))
    out["icon_class"] = meta["icon_class"]
    out["icon_color"] = meta["icon_color"]
    out["condition_label"] = meta["label"]
    return out


def _localize_day(day: dict) -> dict:
    """Return a shallow copy of a cached day dict localized for the active Babel locale."""
    out = dict(day)
    wd_short, wd_full = _weekday_names(out.get("weekday_idx", 0))
    out["weekday_short"] = wd_short
    out["weekday_full"] = wd_full
    meta = map_wmo_code(out.get("weather_code", 0), is_day=True)
    out["icon_class"] = meta["icon_class"]
    out["icon_color"] = meta["icon_color"]
    out["condition_label"] = meta["label"]
    if out.get("source") == "statistical":
        years = int(out.get("sample_years") or 5)
        rainy = int(out.get("rainy_years") or 0)
        out["source_label"] = str(
            _("%(years)d-year average (rain in %(rainy)d/%(years)d yrs)", years=years, rainy=rainy)
        )
    else:
        out["source_label"] = str(_("Numerical forecast"))
    return out


def _fetch_json(url: str, timeout: int = 8, retries: int = 3) -> dict:
    """Perform a GET request with automatic retry/backoff on transient 5xx/429 errors."""
    req = Request(
        url,
        headers={
            "User-Agent": "family-app-weather/9.8.0",
            "Accept": "application/json",
        },
    )
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            with urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            last_exc = exc
            if exc.code in RETRYABLE_HTTP_CODES and attempt < retries - 1:
                time.sleep(0.8 * (attempt + 1))
                continue
            raise WeatherServiceError(f"Weather API unreachable: HTTP Error {exc.code}: {exc.reason}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt < retries - 1:
                time.sleep(0.8 * (attempt + 1))
                continue
            raise WeatherServiceError(f"Weather API unreachable: {exc}") from exc
        except Exception as exc:
            raise WeatherServiceError(f"Weather API unreachable: {exc}") from exc
    raise WeatherServiceError(f"Weather API unreachable: {last_exc}")


def _get_cached_payload(cache_key: str, allow_stale: bool = False) -> dict | list | None:
    """Read JSON payload from WeatherCache if present and (unless allow_stale) unexpired."""
    row = db.session.get(WeatherCache, cache_key)
    if not row:
        return None
    now = datetime.now(timezone.utc)
    exp = row.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if not allow_stale and exp <= now:
        return None
    try:
        return json.loads(row.payload_json)
    except Exception:
        return None


def _save_cached_payload(cache_key: str, payload: dict | list, ttl: timedelta) -> None:
    """Upsert JSON payload into WeatherCache."""
    now = datetime.now(timezone.utc)
    exp = now + ttl
    raw = json.dumps(payload, ensure_ascii=False)
    row = db.session.get(WeatherCache, cache_key)
    if row:
        row.payload_json = raw
        row.expires_at = exp
        row.updated_at = now
    else:
        db.session.add(
            WeatherCache(
                cache_key=cache_key,
                payload_json=raw,
                expires_at=exp,
                updated_at=now,
            )
        )
    db.session.commit()


def search_cities(query: str, count: int = 8) -> list[dict]:
    """Search cities by name via Open-Meteo Geocoding API using the active user locale."""
    q = (query or "").strip()
    if len(q) < 2:
        return []
    try:
        lang = str(get_locale())[:2]
    except Exception:
        lang = "en"
    params = urlencode({"name": q, "count": count, "language": lang, "format": "json"})
    data = _fetch_json(f"{GEOCODE_URL}?{params}", timeout=6)
    results = []
    for item in data.get("results") or []:
        name = item.get("name") or ""
        admin1 = item.get("admin1") or ""
        country = item.get("country") or item.get("country_code") or ""
        parts = [name]
        if admin1 and admin1.lower() != name.lower():
            parts.append(admin1)
        if country:
            parts.append(country)
        results.append(
            {
                "city": name,
                "admin1": admin1,
                "country": country,
                "label": ", ".join(parts),
                "lat": round(float(item["latitude"]), 4),
                "lon": round(float(item["longitude"]), 4),
            }
        )
    return results


def resolve_user_home_location(user) -> tuple[str, float, float]:
    """Return `(city, lat, lon)` for a user, geocoding lazily if only city name is saved."""
    city = (getattr(user, "weather_city", None) or "").strip() or DEFAULT_CITY
    lat = getattr(user, "weather_lat", None)
    lon = getattr(user, "weather_lon", None)
    if lat is not None and lon is not None:
        return city, float(lat), float(lon)

    if city.lower() == DEFAULT_CITY.lower():
        return DEFAULT_CITY, DEFAULT_LAT, DEFAULT_LON

    try:
        matches = search_cities(city, count=1)
        if matches:
            user.weather_city = matches[0]["city"]
            user.weather_lat = matches[0]["lat"]
            user.weather_lon = matches[0]["lon"]
            db.session.commit()
            return matches[0]["city"], matches[0]["lat"], matches[0]["lon"]
    except WeatherServiceError:
        pass
    return city, DEFAULT_LAT, DEFAULT_LON


def record_search_history(
    *,
    user_id: int,
    city_name: str,
    latitude: float,
    longitude: float,
    country: str = "",
    admin1: str = "",
    max_entries: int = 12,
) -> WeatherSearchHistory:
    """Save or bump a searched city in the user's WeatherSearchHistory table."""
    clean_city = (city_name or "").strip()[:120]
    lat_r = round(float(latitude), 4)
    lon_r = round(float(longitude), 4)
    now = datetime.now(timezone.utc)

    existing = db.session.scalar(
        db.select(WeatherSearchHistory).filter(
            WeatherSearchHistory.user_id == user_id,
            db.func.lower(WeatherSearchHistory.city_name) == clean_city.lower(),
            db.func.abs(WeatherSearchHistory.latitude - lat_r) < 0.05,
            db.func.abs(WeatherSearchHistory.longitude - lon_r) < 0.05,
        )
    )
    if existing:
        existing.city_name = clean_city
        existing.country = (country or existing.country or "")[:80] or None
        existing.admin1 = (admin1 or existing.admin1 or "")[:120] or None
        existing.latitude = lat_r
        existing.longitude = lon_r
        existing.last_used_at = now
        entry = existing
    else:
        entry = WeatherSearchHistory(
            user_id=user_id,
            city_name=clean_city,
            country=(country or "")[:80] or None,
            admin1=(admin1 or "")[:120] or None,
            latitude=lat_r,
            longitude=lon_r,
            last_used_at=now,
        )
        db.session.add(entry)
    db.session.flush()

    all_rows = db.session.scalars(
        db.select(WeatherSearchHistory)
        .filter_by(user_id=user_id)
        .order_by(WeatherSearchHistory.last_used_at.desc(), WeatherSearchHistory.id.desc())
    ).all()
    for old_row in all_rows[max_entries:]:
        db.session.delete(old_row)

    db.session.commit()
    return entry


def get_user_search_history(user_id: int, limit: int = 12) -> list[dict]:
    """Return user's saved weather search history ordered by most recently used."""
    rows = db.session.scalars(
        db.select(WeatherSearchHistory)
        .filter_by(user_id=user_id)
        .order_by(WeatherSearchHistory.last_used_at.desc(), WeatherSearchHistory.id.desc())
        .limit(limit)
    ).all()
    return [r.to_dict() for r in rows]


def _parse_current_block(raw_current: dict, city: str, lat: float, lon: float) -> dict:
    w_code = raw_current.get("weather_code", 0)
    is_day = bool(raw_current.get("is_day", 1))
    meta = map_wmo_code(w_code, is_day=is_day)
    temp = raw_current.get("temperature_2m")
    feels = raw_current.get("apparent_temperature")
    wind = raw_current.get("wind_speed_10m")
    precip = raw_current.get("precipitation")
    hum = raw_current.get("relative_humidity_2m")
    return {
        "city": city,
        "lat": round(lat, 4),
        "lon": round(lon, 4),
        "temperature": round(float(temp), 1) if temp is not None else None,
        "apparent_temperature": round(float(feels), 1) if feels is not None else None,
        "humidity": int(round(float(hum))) if hum is not None else None,
        "wind_speed": round(float(wind), 1) if wind is not None else None,
        "precipitation": round(float(precip), 1) if precip is not None else 0.0,
        "weather_code": int(w_code) if w_code is not None else 0,
        "is_day": is_day,
        "icon_class": meta["icon_class"],
        "icon_color": meta["icon_color"],
        "condition_label": meta["label"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_current_weather(lat: float, lon: float, city_name: str) -> dict:
    """Return localized current weather for `(lat, lon)` using a 25-minute DB cache."""
    cache_key = f"current:{lat:.2f}:{lon:.2f}"
    cached = _get_cached_payload(cache_key)
    if cached:
        return _localize_current(cached, city_name)

    params = urlencode(
        {
            "latitude": f"{lat:.4f}",
            "longitude": f"{lon:.4f}",
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m,is_day",
            "timezone": "auto",
        }
    )
    try:
        data = _fetch_json(f"{FORECAST_URL}?{params}", timeout=6)
        parsed = _parse_current_block(data.get("current") or {}, city_name, lat, lon)
        _save_cached_payload(cache_key, parsed, timedelta(minutes=CURRENT_TTL_MINUTES))
        return _localize_current(parsed, city_name)
    except WeatherServiceError:
        stale = _get_cached_payload(cache_key, allow_stale=True)
        if stale:
            out = _localize_current(stale, city_name)
            out["stale"] = True
            return out
        raise


def _build_14_day_forecast(lat: float, lon: float, city_name: str) -> tuple[dict, list[dict]]:
    """Fetch (or read cached) 14-day numerical hourly + daily forecast from Open-Meteo."""
    cache_key = f"forecast14:{lat:.2f}:{lon:.2f}"
    cached = _get_cached_payload(cache_key)
    if cached:
        return _localize_current(cached["current"], city_name), [_localize_day(d) for d in cached["days"]]

    params = urlencode(
        {
            "latitude": f"{lat:.4f}",
            "longitude": f"{lon:.4f}",
            "forecast_days": 14,
            "timezone": "auto",
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m,is_day",
            "hourly": "temperature_2m,precipitation,precipitation_probability,wind_speed_10m,weather_code",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max,sunrise,sunset,uv_index_max",
        }
    )
    try:
        data = _fetch_json(f"{FORECAST_URL}?{params}", timeout=10)
    except WeatherServiceError:
        stale = _get_cached_payload(cache_key, allow_stale=True)
        if stale:
            return _localize_current(stale["current"], city_name), [_localize_day(d) for d in stale["days"]]
        raise

    current = _parse_current_block(data.get("current") or {}, city_name, lat, lon)
    daily = data.get("daily") or {}
    hourly = data.get("hourly") or {}

    d_times = daily.get("time") or []
    d_codes = daily.get("weather_code") or []
    d_tmax = daily.get("temperature_2m_max") or []
    d_tmin = daily.get("temperature_2m_min") or []
    d_psum = daily.get("precipitation_sum") or []
    d_pprob = daily.get("precipitation_probability_max") or []
    d_wmax = daily.get("wind_speed_10m_max") or []
    d_sunrise = daily.get("sunrise") or []
    d_sunset = daily.get("sunset") or []
    d_uv = daily.get("uv_index_max") or []

    h_temps = hourly.get("temperature_2m") or []
    h_precips = hourly.get("precipitation") or []
    h_winds = hourly.get("wind_speed_10m") or []

    days: list[dict] = []
    for idx, d_str in enumerate(d_times[:14]):
        d_obj = date.fromisoformat(d_str)
        wd = d_obj.weekday()
        w_code = d_codes[idx] if idx < len(d_codes) else 0
        meta = map_wmo_code(w_code, is_day=True)
        wd_short, wd_full = _weekday_names(wd)

        start_h = idx * 24
        end_h = start_h + 24
        hours = [f"{h:02d}:00" for h in range(24)]
        t_slice = [round(float(v), 1) if v is not None else None for v in h_temps[start_h:end_h]]
        p_slice = [round(float(v), 2) if v is not None else 0.0 for v in h_precips[start_h:end_h]]
        w_slice = [round(float(v), 1) if v is not None else 0.0 for v in h_winds[start_h:end_h]]

        while len(t_slice) < 24:
            t_slice.append(None)
        while len(p_slice) < 24:
            p_slice.append(0.0)
        while len(w_slice) < 24:
            w_slice.append(0.0)

        sr = (d_sunrise[idx] or "")[-5:] if idx < len(d_sunrise) and d_sunrise[idx] else ""
        ss = (d_sunset[idx] or "")[-5:] if idx < len(d_sunset) and d_sunset[idx] else ""

        days.append(
            {
                "date": d_str,
                "day_label": d_obj.strftime("%m.%d."),
                "weekday_idx": wd,
                "weekday_short": wd_short,
                "weekday_full": wd_full,
                "is_weekend": wd >= 5,
                "source": "forecast",
                "source_label": str(_("Numerical forecast")),
                "weather_code": int(w_code) if w_code is not None else 0,
                "icon_class": meta["icon_class"],
                "icon_color": meta["icon_color"],
                "condition_label": meta["label"],
                "temp_min": round(float(d_tmin[idx]), 1) if idx < len(d_tmin) and d_tmin[idx] is not None else None,
                "temp_max": round(float(d_tmax[idx]), 1) if idx < len(d_tmax) and d_tmax[idx] is not None else None,
                "precip_sum": round(float(d_psum[idx]), 1) if idx < len(d_psum) and d_psum[idx] is not None else 0.0,
                "precip_prob": int(round(float(d_pprob[idx]))) if idx < len(d_pprob) and d_pprob[idx] is not None else None,
                "wind_max": round(float(d_wmax[idx]), 1) if idx < len(d_wmax) and d_wmax[idx] is not None else 0.0,
                "uv_max": round(float(d_uv[idx]), 1) if idx < len(d_uv) and d_uv[idx] is not None else None,
                "sunrise": sr,
                "sunset": ss,
                "rainy_years": None,
                "sample_years": None,
                "hourly": {
                    "hours": hours,
                    "temp": t_slice,
                    "precip": p_slice,
                    "wind": w_slice,
                },
            }
        )

    _save_cached_payload(cache_key, {"current": current, "days": days}, timedelta(hours=FORECAST_TTL_HOURS))
    _save_cached_payload(f"current:{lat:.2f}:{lon:.2f}", current, timedelta(minutes=CURRENT_TTL_MINUTES))
    return _localize_current(current, city_name), [_localize_day(d) for d in days]


def _safe_shift_year(d: date, years_back: int) -> date:
    target_year = d.year - years_back
    try:
        return d.replace(year=target_year)
    except ValueError:
        return date(target_year, 2, 28)


def _fetch_single_archive_year(lat: float, lon: float, start_d: date, end_d: date) -> dict | None:
    params = urlencode(
        {
            "latitude": f"{lat:.4f}",
            "longitude": f"{lon:.4f}",
            "start_date": start_d.isoformat(),
            "end_date": end_d.isoformat(),
            "hourly": "temperature_2m,precipitation,wind_speed_10m",
            "timezone": "auto",
        }
    )
    try:
        return _fetch_json(f"{ARCHIVE_URL}?{params}", timeout=10)
    except WeatherServiceError:
        return None


def _build_statistical_14_days(
    lat: float,
    lon: float,
    start_date: date,
    num_years: int = 5,
    num_days: int = 16,
) -> list[dict]:
    """Build days 15–30 statistical hourly estimates by averaging the same calendar dates over the past 5 years."""
    cache_key = f"climate{num_days}:{lat:.2f}:{lon:.2f}:{start_date.isoformat()}"
    cached = _get_cached_payload(cache_key)
    if cached:
        return [_localize_day(d) for d in cached]

    archive_cutoff = date.today() - timedelta(days=6)

    windows: list[tuple[date, date]] = []
    shift = 1
    while len(windows) < num_years:
        h_start = _safe_shift_year(start_date, shift)
        h_end = h_start + timedelta(days=num_days - 1)
        if h_end <= archive_cutoff:
            windows.append((h_start, h_end))
        shift += 1

    raw_years: list[dict] = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_fetch_single_archive_year, lat, lon, ws, we) for ws, we in windows]
        for fut in futures:
            res = fut.result()
            if res and res.get("hourly"):
                raw_years.append(res["hourly"])

    if not raw_years:
        stale = _get_cached_payload(cache_key, allow_stale=True)
        if stale:
            return [_localize_day(d) for d in stale]
        return []

    sample_count = len(raw_years)
    days: list[dict] = []
    hours = [f"{h:02d}:00" for h in range(24)]

    for day_idx in range(num_days):
        d_obj = start_date + timedelta(days=day_idx)
        wd = d_obj.weekday()
        offset = day_idx * 24

        avg_temp: list[float | None] = []
        avg_precip: list[float] = []
        avg_wind: list[float] = []

        for h in range(24):
            slot = offset + h
            t_vals, p_vals, w_vals = [], [], []
            for yr_h in raw_years:
                ts = yr_h.get("temperature_2m") or []
                ps = yr_h.get("precipitation") or []
                ws = yr_h.get("wind_speed_10m") or []
                if slot < len(ts) and ts[slot] is not None:
                    t_vals.append(float(ts[slot]))
                if slot < len(ps) and ps[slot] is not None:
                    p_vals.append(float(ps[slot]))
                if slot < len(ws) and ws[slot] is not None:
                    w_vals.append(float(ws[slot]))
            avg_temp.append(round(sum(t_vals) / len(t_vals), 1) if t_vals else None)
            avg_precip.append(round(sum(p_vals) / len(p_vals), 2) if p_vals else 0.0)
            avg_wind.append(round(sum(w_vals) / len(w_vals), 1) if w_vals else 0.0)

        rainy_years = 0
        for yr_h in raw_years:
            ps = yr_h.get("precipitation") or []
            day_p = sum(float(v) for v in ps[offset:offset + 24] if v is not None)
            if day_p >= 0.5:
                rainy_years += 1

        valid_temps = [t for t in avg_temp if t is not None]
        t_min = round(min(valid_temps), 1) if valid_temps else None
        t_max = round(max(valid_temps), 1) if valid_temps else None
        p_sum = round(sum(avg_precip), 1)
        w_max = round(max(avg_wind), 1) if avg_wind else 0.0

        if p_sum >= 1.5 or rainy_years >= max(3, (sample_count + 1) // 2):
            rep_code = 73 if (t_max is not None and t_max <= 1.5) else 61
        elif rainy_years >= 2 or p_sum >= 0.4:
            rep_code = 2
        else:
            rep_code = 1

        meta = map_wmo_code(rep_code, is_day=True)
        wd_short, wd_full = _weekday_names(wd)
        days.append(
            {
                "date": d_obj.isoformat(),
                "day_label": d_obj.strftime("%m.%d."),
                "weekday_idx": wd,
                "weekday_short": wd_short,
                "weekday_full": wd_full,
                "is_weekend": wd >= 5,
                "source": "statistical",
                "source_label": str(
                    _("%(years)d-year average (rain in %(rainy)d/%(years)d yrs)", years=sample_count, rainy=rainy_years)
                ),
                "weather_code": rep_code,
                "icon_class": meta["icon_class"],
                "icon_color": meta["icon_color"],
                "condition_label": meta["label"],
                "temp_min": t_min,
                "temp_max": t_max,
                "precip_sum": p_sum,
                "precip_prob": int(round((rainy_years / sample_count) * 100)),
                "wind_max": w_max,
                "uv_max": None,
                "sunrise": "",
                "sunset": "",
                "rainy_years": rainy_years,
                "sample_years": sample_count,
                "hourly": {
                    "hours": hours,
                    "temp": avg_temp,
                    "precip": avg_precip,
                    "wind": avg_wind,
                },
            }
        )

    _save_cached_payload(cache_key, days, timedelta(days=CLIMATE_TTL_DAYS))
    return [_localize_day(d) for d in days]


def get_28_day_forecast(lat: float, lon: float, city_name: str) -> dict:
    """Return full 30-day localized weather package: current + 14 numerical forecast days + 16 statistical days."""
    current, forecast_days = _build_14_day_forecast(lat, lon, city_name)
    if forecast_days:
        last_fc_date = date.fromisoformat(forecast_days[-1]["date"])
        stat_start = last_fc_date + timedelta(days=1)
    else:
        stat_start = date.today() + timedelta(days=14)

    statistical_days = _build_statistical_14_days(lat, lon, stat_start, num_years=5, num_days=16)
    return {
        "current": current,
        "days": forecast_days + statistical_days,
        "forecast_count": len(forecast_days),
        "statistical_count": len(statistical_days),
    }
