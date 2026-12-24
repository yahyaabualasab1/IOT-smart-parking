"""Exercise the real Node-RED flow with an isolated broker and synthetic P1 data."""
from pathlib import Path
from tempfile import TemporaryDirectory
import contextlib, json, secrets, shutil, socket, subprocess, time
import httpx
import paho.mqtt.client as mqtt

root = Path(__file__).resolve().parent
mosq = Path('C:/Program Files/mosquitto')

def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]

@contextlib.contextmanager
def child(command, folder):
    p = subprocess.Popen(command, cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        yield p
    finally:
        p.terminate()
        p.wait(timeout=10)

def check():
    with TemporaryDirectory(prefix="p1-monitor-") as tmp, contextlib.ExitStack() as stack:
        base = Path(tmp)
        service, broker = base/'node-red', base/'backend/.mqtt-dev'
        broker.mkdir(parents=True)
        service.mkdir()
        bp, hp = port(), port()
        assert bp != hp and {bp,hp}.isdisjoint({18883,1880,8001})
        topic = 'parking/v1/spaces/P1/telemetry'
        key = secrets.token_urlsafe(32)
        (broker/'observer.key').write_text(key)
        (base/'backend/.env.mqtt').write_text('PARKING_ENV=development\nPARKING_DEV_VIEWER_TOKEN=test-only')
        (broker/'pw').write_text('node-red-p1:'+key+'\nsource:'+key+'\n')
        subprocess.run([mosq/'mosquitto_passwd.exe','-U','pw'],cwd=broker,check=True,capture_output=True)
        (broker/'acl').write_text(f'user node-red-p1\ntopic read {topic}\nuser source\ntopic write {topic}\n')
        (broker/'conf').write_text(f'listener {bp} 127.0.0.1\nallow_anonymous false\npassword_file pw\nacl_file acl\n')
        stack.enter_context(child([mosq/'mosquitto.exe','-c','conf'],broker))
        for f in ('settings.js','observer.cjs','flows.json'):
            text=(root/f).read_text(encoding='utf-8-sig')
            if f=='settings.js': text=text.replace('uiPort:1880',f'uiPort:{hp}')
            if f=='flows.json': text=text.replace('"18883"',f'"{bp}"')
            if f=='observer.cjs': text=text.replace('127.0.0.1:8001','127.0.0.1:0')
            (service/f).write_text(text,encoding='utf8')
        proc=stack.enter_context(child(['node',root/'node_modules/node-red/red.js','--settings','settings.js','--userDir','.runtime'],service))
        api=stack.enter_context(httpx.Client(base_url=f'http://127.0.0.1:{hp}',trust_env=False,timeout=2))
        def wait(k,v,seconds):
            until=time.monotonic()+seconds
            while time.monotonic()<until:
                assert proc.poll() is None,'Test Node-RED stopped'
                try:
                    d=api.get('/api/status').raise_for_status().json()
                    if d['state'].get(k)==v:
                        print(k,v,flush=True)
                        return d
                except httpx.HTTPError:
                    pass
                time.sleep(.4)
            raise AssertionError((k,v))
        wait('mqtt','online',45)
        pub=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        pub.username_pw_set('source',key)
        pub.connect('127.0.0.1',bp)
        pub.loop_start()
        stack.callback(pub.loop_stop)
        stack.callback(pub.disconnect)
        def send(state):
            msg=dict(v=1,device_id='park-01',space_id='P1',sensor_status=state,observed_at_ms=int(time.time()*1000))
            pub.publish(topic,json.dumps(msg),qos=1).wait_for_publish(3)
            return wait('P1',state,4)
        send('EMPTY')
        time.sleep(1)
        assert send('OCCUPIED')['entries']==1
        assert wait('P1','STALE',20)['percent']>0
        assert send('EMPTY')['events'][0]['prev']=='STALE'
        print('PASS: isolated telemetry, occupancy, timeout and recovery')
if __name__=='__main__':
    check()
