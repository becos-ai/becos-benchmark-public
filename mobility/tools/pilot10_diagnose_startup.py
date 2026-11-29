"""Free startup-only diagnosis in the same read-only/writable-home sandbox.

No model prompt, upstream constructor or real API key. Preserve all artifacts.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
import urllib.request


def main(image):
    root = Path(tempfile.mkdtemp(prefix='pilot-startup-diagnose-', dir='/tmp/opencode'))
    name = 'mobility-first10-startup-' + secrets.token_hex(6)
    password = secrets.token_urlsafe(24)
    env = {'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']}

    def docker(*args, input=None, check=True, extra=None):
        result = subprocess.run(['docker', *args], input=input, text=True, capture_output=True,
                                env={**env, **(extra or {})}, timeout=45)
        if check and result.returncode:
            raise RuntimeError(result.stderr.replace(password, '[redacted]'))
        return result.stdout.replace(password, '[redacted]')

    report = {'container': name, 'image': image, 'paid_calls': 0, 'probes': []}
    try:
        docker('network', 'create', '--internal', name + '-network')
        docker('run', '-d', '--name', name, '--init', '--network', name + '-network',
               '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
               '--pids-limit', '512', '--cpus', '2', '--memory', '4g', '--tmpfs', '/tmp:rw,mode=1777',
               '--tmpfs', '/home/agent:rw,uid=1000,gid=1000,mode=700',
               '--mount', f'type=volume,src={name}-code,dst=/testbed', image)
        config = subprocess.check_output(['bun', '-e',
            'import {arm1Config} from "./driver/src/run-pilot.ts"; console.log(JSON.stringify(arm1Config("http://127.0.0.1:1/api/v1")))'],
            text=True, env=env)
        docker('exec', '-i', name, 'python', '-c',
               "import pathlib,sys; p=pathlib.Path('/home/agent/.config/opencode'); p.mkdir(parents=True); (p/'opencode.json').write_text(sys.stdin.read())", input=config)
        docker('exec', '-d', '-e', 'OPENROUTER_API_KEY', '-e', 'OPENCODE_PASSWORD', name,
               'sh', '-c', 'exec /opt/pilot/opencode serve --hostname 0.0.0.0 --port 4096 >/tmp/server-stdio.log 2>&1',
               extra={'OPENROUTER_API_KEY': 'unused-fixture-key', 'OPENCODE_PASSWORD': password})
        info = json.loads(docker('inspect', name))[0]
        ip = info['NetworkSettings']['Networks'][name + '-network']['IPAddress']
        header = 'Basic ' + base64.b64encode(('opencode:' + password).encode()).decode()
        loopback = '''import base64,json,sys,urllib.request
p=json.load(sys.stdin)
h='Basic '+base64.b64encode(('opencode:'+p['password']).encode()).decode()
try:
 r=urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request('http://127.0.0.1:4096/api/info',headers={'Authorization':h}),timeout=1); print(json.dumps({'status':r.status}))
except Exception as e: print(json.dumps({'status':0,'error':type(e).__name__,'detail':str(e)}))
'''
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(8):
            inside = json.loads(docker('exec', '-i', name, 'python', '-c', loopback,
                                       input=json.dumps({'password': password})))
            try:
                response = opener.open(urllib.request.Request(f'http://{ip}:4096/api/info', headers={'Authorization': header}), timeout=1)
                with response:
                    outside = {'status': response.status}
            except Exception as error:
                outside = {'status': 0, 'error': type(error).__name__, 'detail': str(error)}
            report['probes'].append({'container_loopback': inside, 'host_direct': outside})
            if inside['status'] == 200:
                break
            time.sleep(0.5)
        (root / 'server-stdio.log').write_text(docker('exec', name, 'cat', '/tmp/server-stdio.log', check=False))
        (root / 'processes.log').write_text(docker('top', name, '-eo', 'pid,args', check=False))
    finally:
        docker('stop', '--time', '5', name, check=False)
        (root / 'diagnosis.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'directory': str(root), **report}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True)
    main(parser.parse_args().image)
