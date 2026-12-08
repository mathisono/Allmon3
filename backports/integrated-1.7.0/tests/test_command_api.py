"""Command schedules use fake AMI only; never execute the weather script or RF."""
import asyncio
import json
import tempfile
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch
from aiohttp import web
from test_audio import audio
from asl_allmon import allmon3_server as server_module
async def get_session(request): return request.session
server_module.get_session = get_session
def load_server(): return server_module.ServerWS

WEATHER = 'rpt cmd 59521 cmd /usr/lib/allmon3-weather/say-weather-59521'


class CommandAPITest(unittest.TestCase):
    def test_schedule_and_master_authorization_and_actual_ami_adapter(self):
        Server = load_server()
        with tempfile.TemporaryDirectory() as temp:
            nodes = types.SimpleNamespace(all_nodes=[59521,529991], colo_nodes={}, nodes={
                n: types.SimpleNamespace(host='localhost', port=5038) for n in [59521,529991]})
            security = types.SimpleNamespace(session_db={'valid': types.SimpleNamespace(user='ham')},
                                             restricted_users={'ham'}, restrictdb={'ham59521'})
            server = Server(None, nodes, security, favorites_file=str(Path(temp)/'favorites.json'))
            server.audio.state = Path(temp)/'state'
            server.audio.originals = server.audio.state/'originals'
            server.audio.converted = Path(temp)/'cache'
            server.audio.db_path = server.audio.state/'audio.sqlite3'
            server.audio.initialize()
            class Request:
                session = {}; headers = {}; host = 'radio.example'; content_type = 'application/json'
                match_info = {'action': 'schedule'}
                payload = dict(node=59521, name='Weather', kind='command', command=WEATHER,
                               recurrence='daily', local_time='14:00')
                async def json(self): return self.payload
            r = Request(); mutate = server._ServerWS__audio_mutation
            with self.assertRaises(web.HTTPForbidden): asyncio.run(mutate(r))
            r.session = {'auth_sess': 'valid'}
            r.headers = {'Origin': 'https://evil.example'}
            with self.assertRaises(web.HTTPForbidden): asyncio.run(mutate(r))
            r.headers = {'Origin': 'https://radio.example'}
            r.payload['node'] = 529991
            with self.assertRaises(web.HTTPForbidden): asyncio.run(mutate(r))
            r.payload['node'] = 59521
            r.payload['command'] = WEATHER.replace('59521', '529991', 1)
            self.assertEqual(asyncio.run(mutate(r)).status, 400)
            r.payload['command'] = WEATHER
            self.assertEqual(asyncio.run(mutate(r)).status, 200)
            self.assertEqual(server.audio.snapshot([59521])['schedules'][0]['command'], WEATHER)
            r.match_info = {'action': 'command-enable'}
            r.payload = {'node':59521, 'enabled':True}
            with self.assertRaises(web.HTTPForbidden): asyncio.run(mutate(r))
            security.restrictdb.add('ham529991')
            r.headers = {'Origin': 'https://evil.example'}
            with self.assertRaises(web.HTTPForbidden): asyncio.run(mutate(r))
            r.headers = {'Origin': 'https://radio.example'}
            self.assertEqual(asyncio.run(mutate(r)).status, 200)
            self.assertTrue(server.audio.command_enabled())
            # Real add-in adapter, fake network transport. Exact user command.
            ami = AsyncMock()
            with patch('asl_allmon.allmon3_server.audio_tot.ami_command', return_value=ami):
                asyncio.run(server.audio.command_dispatch(59521, WEATHER))
            ami.assert_awaited_once_with(59521, WEATHER)
