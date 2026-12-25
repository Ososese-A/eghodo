from flask import send_file
from flask_restful import Resource

from app.routes.common import not_found
from app.services import files


class Stored_File(Resource):
    def get(self, token, name):
        path = files.from_address(token)
        if not path:
            return not_found("file")
        # `conditional` lets a phone jump inside a film without loading all of it.
        answer = send_file(path, mimetype=files.TYPES[path.suffix], conditional=True, max_age=3600)
        answer.headers["Cache-Control"] = "private, max-age=3600"
        return answer


def register_routes(api):
    api.add_resource(Stored_File, "/api/files/<string:token>/<string:name>")
