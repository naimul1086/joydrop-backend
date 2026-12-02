from flask import current_app, request
from pydantic import ValidationError

from app.api import api_response, api_v1
from app.middleware.security import rate_limit
from app.services.metadata_service import MediaExtractionError
from app.services.playlist_service import fetch_playlist_info
from app.utils.validators import URLRequest


@api_v1.route("/playlist/info", methods=["POST"])
@rate_limit("RATE_LIMIT_REQUESTS_PER_MINUTE")
def get_playlist_info():
    """POST /api/v1/playlist/info - Retrieve playlist title, thumbnail, and selectable items."""
    payload = request.get_json(silent=True) or {}
    try:
        parsed = URLRequest.model_validate(payload)
    except ValidationError as exc:
        err_msg = exc.errors()[0].get("msg", "Invalid playlist URL.")
        return api_response(False, err_msg, status_code=400)

    try:
        playlist = fetch_playlist_info(
            parsed.url,
            max_items=int(current_app.config.get("MAX_PLAYLIST_ITEMS", 100)),
            cookies_file=current_app.config.get("YTDLP_COOKIES_FILE", ""),
        )
    except MediaExtractionError as exc:
        return api_response(False, exc.message, status_code=exc.status_code)

    return api_response(
        success=True,
        message="Playlist metadata retrieved",
        data=playlist,
    )
