import asyncio,tempfile,unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
from test_audio import audio
class GapTest(unittest.IsolatedAsyncioTestCase):
 async def test_waits_full_duration_plus_fifteen_seconds(self):
  with tempfile.TemporaryDirectory() as td:
   playback=AsyncMock();service=audio.AudioService(Path(td)/'s',Path(td)/'c',[1999],playback)
   f=Path(td)/'segment.ulaw';f.write_bytes(b'\xff'*8000)
   with patch.object(audio.asyncio,'sleep',new_callable=AsyncMock) as wait:
    await service._play_segment(1999,f,{},override_timeout=False)
    playback.assert_awaited_once_with(1999,f.with_suffix(''))
    wait.assert_awaited_once_with(16)
   self.assertEqual(audio.SEGMENT_SECONDS,150)
   self.assertEqual(audio.GAP_SECONDS,15)
 async def test_gap_remains_interruptible(self):
  with tempfile.TemporaryDirectory() as td:
   playback=AsyncMock();service=audio.AudioService(Path(td)/'s',Path(td)/'c',[1999],playback)
   f=Path(td)/'segment.ulaw';f.write_bytes(b'\xff'*800)
   with patch.object(audio.asyncio,'sleep',side_effect=asyncio.CancelledError):
    with self.assertRaises(asyncio.CancelledError):await service._play_segment(1999,f,{})
