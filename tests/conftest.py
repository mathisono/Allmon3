import pytest

@pytest.fixture(autouse=True)
def request_session_fixtures(monkeypatch):
    from asl_allmon import announcements
    from aiohttp_session import get_session
    async def session(request):
        if hasattr(request, 'session'):
            return request.session
        return await get_session(request)
    monkeypatch.setattr(announcements, 'get_session', session)
