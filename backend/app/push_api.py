"""Avisos no celular e no computador: liga, confere e desliga neste aparelho."""

from fastapi import APIRouter, HTTPException, Response

from . import push
from .api import DB, CurrentUser

router = APIRouter(prefix="/api")


@router.post("/push/status")
def push_status(device: push.Device, conn: DB, user: CurrentUser) -> dict:
    config = push.settings()
    active = False
    if config and device.endpoint:
        active = conn.execute(
            """SELECT 1 FROM push_subscriptions
               WHERE endpoint = %s AND user_id = %s AND public_key = %s""",
            (device.endpoint, user.id, config.public_key),
        ).fetchone() is not None
    return {"public_key": config.public_key if config else None, "active": active}


@router.post("/push/subscribe", status_code=204)
def push_subscribe(subscription: push.Subscription, conn: DB, user: CurrentUser) -> Response:
    config = push.settings()
    if config is None:
        raise HTTPException(503, "Notificações push indisponíveis neste servidor.")
    conn.execute(
        """INSERT INTO push_subscriptions (endpoint, user_id, public_key, p256dh, auth)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (endpoint) DO UPDATE SET user_id = EXCLUDED.user_id,
               public_key = EXCLUDED.public_key, p256dh = EXCLUDED.p256dh, auth = EXCLUDED.auth""",
        (subscription.endpoint, user.id, config.public_key, subscription.keys.p256dh,
         subscription.keys.auth),
    )
    return Response(status_code=204)


@router.post("/push/unsubscribe", status_code=204)
def push_unsubscribe(device: push.Device, conn: DB, user: CurrentUser) -> Response:
    conn.execute(
        "DELETE FROM push_subscriptions WHERE endpoint = %s AND user_id = %s",
        (device.endpoint, user.id),
    )
    return Response(status_code=204)
