"""Flask extensions initialization module."""
from flask_babel import Babel, lazy_gettext as _l
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
csrf = CSRFProtect()
babel = Babel()

login_manager.login_view = "auth.login"
login_manager.login_message = _l("Please log in to access this page.")
login_manager.login_message_category = "warning"
