from flask import Blueprint, jsonify

api_v1 = Blueprint("api_v1", __name__, url_prefix="/api/v1")


def api_response(success: bool, message: str, data=None, status_code: int = 200):
    payload = {
        "success": success,
        "message": message,
        "data": data,
    }
    return jsonify(payload), status_code


from app.api import download_routes, history_routes, platform_routes, playlist_routes, routes  # noqa: E402, F401
