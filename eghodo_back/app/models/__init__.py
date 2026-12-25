"""One small module per MongoDB collection."""

NAMES = ("users", "projects", "houses", "scans", "snags", "leads", "orders", "links", "jobs", "emails", "films")


def create_indexes(app):
    from pymongo.errors import PyMongoError

    from app.extensions import mongo
    from app.models import house, job, link, order, user

    try:
        for model in (user, house, job, link, order):
            model.create_indexes()
        for name, parent in (("houses", "project"), ("scans", "house"), ("snags", "house"), ("leads", "house")):
            mongo.db[name].create_index([("owner", 1), (parent, 1), ("created_at", -1)])
    except PyMongoError:
        app.logger.warning("MongoDB is not answering, so indexes were not created yet.")
