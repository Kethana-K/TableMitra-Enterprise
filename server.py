"""Twilio bidirectional Media Streams. English voice, no audio recording."""
import asyncio, audioop, base64, json, os, subprocess
from functools import lru_cache
from pathlib import Path
from aiohttp import web, WSMsgType
from twilio.request_validator import RequestValidator
from vosk import Model, KaldiRecognizer, SetLogLevel
from booking import Desk, WELCOME

SetLogLevel(-1)
@lru_cache(maxsize=64)
def speak(text):
    # Only internally generated replies reach flite. Never pass raw caller text.
    text = ''.join(x for x in text if x.isascii() and (x.isalnum() or x in ' .,?!'))
    return subprocess.check_output(['ffmpeg','-nostdin','-loglevel','error','-f','lavfi',
        '-i',f"flite=text='{text}':voice=slt",'-ar','8000','-ac','1','-f','mulaw','pipe:1'],timeout=8)

GRAMMAR = ['yes','no','yes please','confirm','cancel booking','cancel','cancel my booking','menu','staff','peanut allergy','coffee','allergy','stop','tomorrow','half past','[unk]']
for hour in 'six seven eight nine ten'.split():
    GRAMMAR.extend([hour,'at '+hour,'move to '+hour,hour+' p m'])
    for num in 'one two three four five six'.split():
        GRAMMAR.extend([num+' guests at '+hour, 'table for '+num+' at '+hour, num+' at '+hour, num+' guests'])
class Ear:
    def __init__(self,model):
        self.asr=KaldiRecognizer(model,16000,json.dumps(GRAMMAR))
        self.state=None
    def hear(self,raw):
        pcm,self.state=audioop.ratecv(audioop.ulaw2lin(raw,2),2,1,8000,16000,self.state)
        if self.asr.AcceptWaveform(pcm):
            return json.loads(self.asr.Result())['text']
        return ''

def make_app(origin,token,model,db):
    validator=RequestValidator(token)
    app=web.Application(client_max_size=65536)
    def verify(req,fields):
        if not token or not origin.startswith('https://') or req.query_string:
            raise web.HTTPForbidden()
        signature=req.headers.get('X-Twilio-Signature','')
        if not signature or not validator.validate(origin+req.path,fields,signature):
            raise web.HTTPForbidden()
    async def voice(req):
        verify(req,await req.post())
        return web.Response(content_type='text/xml',text=(
            '<Response><Connect><Stream url="wss://'+origin[8:]+'/stream"/></Connect></Response>'))
    async def stream(req):
        verify(req,{})
        ws=web.WebSocketResponse(max_msg_size=65536,receive_timeout=35)
        await ws.prepare(req)
        sid=None
        async def say(text):
            audio=await asyncio.to_thread(speak,text)
            await ws.send_json(dict(event='media',streamSid=sid,media=dict(
                payload=base64.b64encode(audio).decode())))
        try:
            async with asyncio.timeout(240):
                async for msg in ws:
                    if msg.type!=WSMsgType.TEXT: break
                    event=msg.json()
                    if event['event']=='start' and sid is None:
                        sid=event['start']['streamSid']
                        desk=await asyncio.to_thread(Desk,db)
                        ear=await asyncio.to_thread(Ear,model)
                        await say(WELCOME)
                    elif event['event']=='media' and sid and event.get('streamSid')==sid:
                        raw=base64.b64decode(event['media']['payload'],validate=True)
                        words=await asyncio.to_thread(ear.hear,raw)
                        if words:
                            await ws.send_json(dict(event='clear',streamSid=sid))
                            await say(await asyncio.to_thread(desk.respond,words))
                    elif event['event']=='stop': break
        except (TimeoutError,ValueError,KeyError):
            pass
        finally:
            await ws.close()
        return ws
    async def home(req):
        return web.FileResponse(Path(__file__).with_name('index.html'))
    app.router.add_get('/',home)
    app.router.add_post('/voice',voice)
    app.router.add_get('/stream',stream)
    return app

if __name__=='__main__':
    web.run_app(make_app(os.environ['PUBLIC_ORIGIN'].rstrip('/'),os.environ['TWILIO_AUTH_TOKEN'],
        Model(os.getenv('MODEL','vosk-model-small-en-us-0.15')),os.getenv('DB','service.sqlite')),
        port=int(os.getenv('PORT','8080')),access_log=None)
