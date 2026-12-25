from app.routes.auth.auth import register_routes as register_auth_routes
from app.routes.file.file import register_routes as register_file_routes
from app.routes.house.house import register_routes as register_house_routes
from app.routes.order.order import register_routes as register_order_routes
from app.routes.project.project import register_routes as register_project_routes
from app.routes.public.public import register_routes as register_public_routes
from app.routes.scan.scan import register_routes as register_scan_routes
from app.routes.setting.setting import register_routes as register_setting_routes
from app.routes.snag.snag import register_routes as register_snag_routes


def register_routes(api):
    register_auth_routes(api)
    register_project_routes(api)
    register_house_routes(api)
    register_scan_routes(api)
    register_snag_routes(api)
    register_order_routes(api)
    register_setting_routes(api)
    register_public_routes(api)
    register_file_routes(api)
