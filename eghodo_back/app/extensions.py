from flask_jwt_extended import JWTManager
from flask_mail import Mail
from flask_restful import Api
from pymongo import MongoClient


class JWTCompatibleApi(Api):
    """Let Flask-JWT-Extended format authentication failures."""

    def error_router(self, original_handler, error):
        return original_handler(error)


class Mongo:
    """Holds one client for the app. Collections are reached with mongo.db.<name>."""

    def __init__(self):
        self.client = None
        self.db = None

    def init_app(self, app):
        self.client = app.config.get("MONGO_CLIENT") or MongoClient(
            app.config["MONGO_URI"], serverSelectionTimeoutMS=8000, tz_aware=True
        )
        self.db = self.client[app.config["MONGO_DB"]]


mongo = Mongo()
jwt = JWTManager()
mail = Mail()
