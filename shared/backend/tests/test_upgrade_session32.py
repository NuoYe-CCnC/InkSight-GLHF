from test_desktop_browser import app,client,enter,run
from core import desktop_browser as browser


def test_backend_restart_invalidates_old_cookie_and_new_is_ticket_restores_without_ax_or_root(app):
    async def scenario():
        async with await client(app) as c:
            ticket,_=await enter(c);assert (await c.get('/api/local-console/config')).status_code==200
            browser._sessions.clear()
            assert (await c.get('/api/local-console/config')).status_code==401
            # A normal web page cannot mint its own replacement capability.
            assert (await c.post('/api/desktop/browser-ticket')).status_code==403
            await enter(c);assert (await c.get('/api/local-console/config')).status_code==200
            assert (await c.post('/api/auth/login',json={})).status_code==410
            assert (await c.post('/api/desktop/browser-session',json={'ticket':ticket},headers={'Origin':'http://127.0.0.1:18181'})).status_code==401
            assert (await c.get('/api/local-console/config',headers={'Origin':'https://unrelated.invalid'})).status_code==403
    run(scenario())
