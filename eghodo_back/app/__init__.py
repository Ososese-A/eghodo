from dotenv import load_dotenv
from flask import Flask

from app.config import ROOT, load_config
from app.extensions import JWTCompatibleApi, jwt, mail, mongo


def create_app(config_overrides=None):
    load_dotenv(ROOT / ".env", encoding="utf-8-sig")
    app = Flask(__name__, static_folder=None)
    load_config(app, config_overrides)
    mongo.init_app(app)
    jwt.init_app(app)
    mail.init_app(app)

    from app.routes import register_routes

    api = JWTCompatibleApi()
    register_routes(api)
    api.init_app(app)

    from app.cli import register_commands
    from app.http import configure_http
    from app.models import create_indexes
    from app.services import auth

    configure_http(app)
    auth.configure_logins(jwt)
    register_commands(app)
    if app.config["CREATE_INDEXES"]:
        create_indexes(app)
    return app
