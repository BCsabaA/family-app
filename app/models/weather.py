"""Database models for Weather caching and per-user city search history (v9.7.0)."""
from datetime import datetime, timezone
from app.extensions import db


class WeatherCache(db.Model):
    """Persistent DB cache for Open-Meteo current, 14-day forecast, and 5-year climate payloads."""

    __tablename__ = "weather_cache"

    cache_key = db.Column(db.String(160), primary_key=True)
    payload_json = db.Column(db.Text, nullable=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<WeatherCache {self.cache_key}>"


class WeatherSearchHistory(db.Model):
    """Per-user history of searched cities for quick 2-click switching in the Weather modal."""

    __tablename__ = "weather_search_history"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    city_name = db.Column(db.String(120), nullable=False)
    country = db.Column(db.String(80), nullable=True)
    admin1 = db.Column(db.String(120), nullable=True)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    last_used_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    user = db.relationship("User")

    def to_dict(self) -> dict:
        parts = [self.city_name]
        if self.admin1 and self.admin1.lower() != self.city_name.lower():
            parts.append(self.admin1)
        if self.country:
            parts.append(self.country)
        return {
            "id": self.id,
            "city": self.city_name,
            "country": self.country or "",
            "admin1": self.admin1 or "",
            "label": ", ".join(parts),
            "lat": round(self.latitude, 4),
            "lon": round(self.longitude, 4),
        }

    def __repr__(self) -> str:
        return f"<WeatherSearchHistory user={self.user_id} city={self.city_name}>"
