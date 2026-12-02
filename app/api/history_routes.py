from flask import request, g

from app.api import api_response, api_v1
from app.extensions import db
from app.middleware.security import rate_limit, require_session
from app.models.download import DownloadJob


@api_v1.route("/history", methods=["GET"])
@require_session
@rate_limit("RATE_LIMIT_REQUESTS_PER_MINUTE")
def get_history():
    """GET /api/v1/history - Retrieve session-isolated download history."""
    limit = min(int(request.args.get("limit", 50)), 100)
    records = (
        DownloadJob.query.filter_by(
            session_id=g.session_id,
            is_deleted_from_history=False,
        )
        .order_by(DownloadJob.created_at.desc())
        .limit(limit)
        .all()
    )

    return api_response(
        success=True,
        message="Download history retrieved",
        data={"items": [item.to_history_dict() for item in records]},
    )


@api_v1.route("/history/<string:download_id>", methods=["DELETE"])
@require_session
def delete_history_entry(download_id: str):
    """DELETE /api/v1/history/{download_id} - Delete a single session-owned history entry."""
    record = DownloadJob.query.filter_by(
        id=download_id,
        session_id=g.session_id,
        is_deleted_from_history=False,
    ).first()
    if not record:
        return api_response(False, "History entry not found.", status_code=404)

    if record.status in {"queued", "processing"}:
        record.is_deleted_from_history = True
    else:
        db.session.delete(record)
    db.session.commit()

    return api_response(
        success=True,
        message="History entry removed",
        data={"download_id": download_id},
    )


@api_v1.route("/history", methods=["DELETE"])
@require_session
def clear_history():
    """DELETE /api/v1/history - Clear all history entries for the current session."""
    records = DownloadJob.query.filter_by(
        session_id=g.session_id,
        is_deleted_from_history=False,
    ).all()

    removed = 0
    for record in records:
        if record.status in {"queued", "processing"}:
            record.is_deleted_from_history = True
        else:
            db.session.delete(record)
        removed += 1

    db.session.commit()

    return api_response(
        success=True,
        message="Download history cleared",
        data={"removed_count": removed},
    )
