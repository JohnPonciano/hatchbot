from app.browser import app_statuses


def connected(cookies):
    return {app.id for app in app_statuses(cookies) if app.connected}


def test_session_cookie_marks_only_matching_app():
    assert connected([{"domain": ".instagram.com", "name": "sessionid"}]) == {"instagram"}
    assert connected([{"domain": "www.linkedin.com", "name": "li_at"}]) == {"linkedin"}


def test_lookalike_domain_or_other_cookie_does_not_connect():
    assert connected([{"domain": ".notinstagram.com", "name": "sessionid"}]) == set()
    assert connected([{"domain": ".instagram.com", "name": "csrftoken"}]) == set()
    assert connected([]) == set()
