"""Role-Based Access Control permission model (core_permissions)."""
from app.extensions import db

ACCESS_NONE = 0
ACCESS_READ = 1
ACCESS_WRITE = 2

ACCESS_LEVEL_MAP = {
    "NONE": ACCESS_NONE,
    "READ": ACCESS_READ,
    "WRITE": ACCESS_WRITE,
}


class Permission(db.Model):
    """Maps a User to an Application with a specific access level (0, 1, 2)."""

    __tablename__ = "core_permissions"
    __table_args__ = (
        db.UniqueConstraint("user_id", "app_id", name="uq_core_permissions_user_app"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    app_id = db.Column(
        db.Integer,
        db.ForeignKey("core_applications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    access_level = db.Column(db.Integer, nullable=False, default=ACCESS_NONE)

    user = db.relationship("User", backref=db.backref("permissions", cascade="all, delete-orphan"))
    application = db.relationship("Application", back_populates="permissions")

    def __repr__(self) -> str:
        return f"<Permission user_id={self.user_id} app_id={self.app_id} level={self.access_level}>"
