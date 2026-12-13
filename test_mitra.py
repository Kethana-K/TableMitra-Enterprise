import base64
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from aiohttp.test_utils import TestClient, TestServer
from server import Desk,make_app,RequestValidator,Model,speak

class BookingTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=tmp.name+'/test.sqlite'
        self.d=Desk(self.db)
    def rows(self):
        c=sqlite3.connect(self.db)
        try: return c.execute('select hour,party from seats').fetchall()
        finally: c.close()
    def test_race_for_last_table(self):
        # At eight only one table seats six.
        desks=[self.d,Desk(self.db)]
        for d in desks: self.assertIn('Confirm',d.respond('six guests at eight'))
        with ThreadPoolExecutor(2) as pool:
            result=list(pool.map(lambda d:d.respond('confirm'),desks))
        self.assertEqual(sum('Confirmed' in r for r in result),1)
        self.assertEqual(self.rows(),[(8,6)])
    def test_move_and_cancel(self):
        r=self.d.respond
        self.assertIn('8 P M',r('table for four at seven'))
        r('eight');r('confirm')
        r('move to nine');r('no')
        self.assertEqual(self.rows(),[(8,4)])
        r('move to nine');r('confirm')
        self.assertEqual(self.rows(),[(9,4)])
        other=Desk(self.db)
        other.respond('cancel');other.respond('yes')
        self.assertEqual(self.rows(),[(9,4)])
        r('cancel booking');r('confirm')
        self.assertEqual(self.rows(),[])
    def test_no_blind_confirmation(self):
        for words in ['yes','four guests at seven','confirm','menu','peanut allergy','yes']:
            self.d.respond(words)
        self.assertEqual(self.rows(),[])

class Phone(unittest.IsolatedAsyncioTestCase):
    async def test_stream(self):
        with tempfile.TemporaryDirectory() as tmp:
            base='https://example.invalid'
            key=os.urandom(12).hex()
            def signed(path):
                return {'X-Twilio-Signature':RequestValidator(key).compute_signature(base+path,{})}
            model=Model(os.getenv('MODEL','vosk-model-small-en-us-0.15'))
            app=make_app(base,key,model,tmp+'/test.sqlite')
            async with TestClient(TestServer(app)) as client:
                self.assertEqual((await client.post('/voice')).status,403)
                self.assertEqual((await client.get('/stream')).status,403)
                resp=await client.post('/voice',headers=signed('/voice'))
                self.assertIn('wss://example.invalid/stream',await resp.text())
                ws=await client.ws_connect('/stream',headers=signed('/stream'))
                await ws.send_json({'event':'start','start':{'streamSid':'local'}})
                self.assertEqual((await ws.receive_json(timeout=10))['event'],'media')
                for utterance,expected in [
                    ('four guests at seven','That table is unavailable. Try 8 P M or 6 P M.'),
                    ('eight','Confirm 4 guests at 8 P M? Say yes or no.'),
                    ('confirm','Confirmed for 4 at 8 P M. Table 3.')]:
                    data=speak(utterance)+bytes([255])*12000
                    for pos in range(0,len(data),160):
                        await ws.send_json({'event':'media','streamSid':'local',
                            'media':{'payload':base64.b64encode(data[pos:pos+160]).decode()}})
                    self.assertEqual((await ws.receive_json(timeout=10))['event'],'clear')
                    event=await ws.receive_json(timeout=10)
                    if base64.b64decode(event['media']['payload'])!=speak(expected):
                        self.fail('unexpected reply for '+utterance)
                await ws.send_json({'event':'stop'})
                await ws.close()

if __name__=='__main__': unittest.main()
