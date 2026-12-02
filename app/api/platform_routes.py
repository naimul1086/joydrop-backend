from flask import current_app, request
from pydantic import ValidationError

from app.api import api_response, api_v1
from app.middleware.security import rate_limit
from app.services.metadata_service import MediaExtractionError, fetch_media_info
from app.utils.platform_detector import SUPPORTED_PLATFORMS, detect_platform
from app.utils.validators import URLRequest


@api_v1.route("/platforms", methods=["GET"])
def list_platforms():
    """GET /api/v1/platforms - List supported platforms and known limitations."""
    return api_response(
        success=True,
        message="Supported platforms retrieved",
        data={"platforms": SUPPORTED_PLATFORMS},
    )


@api_v1.route("/detect", methods=["POST"])
@rate_limit("RATE_LIMIT_REQUESTS_PER_MINUTE")
def detect_url_platform():
    """POST /api/v1/detect - Validate URL and detect platform automatically."""
    payload = request.get_json(silent=True) or {}
    try:
        parsed = URLRequest.model_validate(payload)
    except ValidationError as exc:
        err_msg = exc.errors()[0].get("msg", "Invalid URL.")
        return api_response(False, err_msg, status_code=400)

    detected = detect_platform(parsed.url)
    return api_response(
        success=True,
        message="Platform detected",
        data=detected,
    )


@api_v1.route("/info", methods=["POST"])
@rate_limit("RATE_LIMIT_REQUESTS_PER_MINUTE")
def get_media_info():
    """POST /api/v1/info - Fetch media metadata, thumbnail, and available formats/qualities."""
    payload = request.get_json(silent=True) or {}
    try:
        parsed = URLRequest.model_validate(payload)
    except ValidationError as exc:
        err_msg = exc.errors()[0].get("msg", "Invalid URL.")
        return api_response(False, err_msg, status_code=400)

    try:
        info = fetch_media_info(parsed.url, config=current_app.config)
    except MediaExtractionError as exc:
        return api_response(False, exc.message, status_code=exc.status_code)

    return api_response(
        success=True,
        message="Media metadata retrieved",
        data=info,
    )
