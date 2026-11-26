#!/usr/bin/env python3
"""Tests for tools/mcp/savagewind_mcp.py against a fake control socket (no game needed)."""
import json
import os
import socketserver
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, 'mcp', 'savagewind_mcp.py')
TOKEN = 'test-token-0123456789'
seen = []
failures = 0


class Game(socketserver.StreamRequestHandler):
    def handle(self):
        first = self.rfile.readline().decode().rstrip('\n')
        if first != 'auth ' + TOKEN:
            return
        self.reply({'ok': True, 'data': {'authenticated': True}})
        for raw in self.rfile:
            line = raw.decode().rstrip('\n')
            seen.append(line)
            if line == 'version':
                self.reply({'ok': True, 'data': {'version': '0.6.0-alpha.6'}})
            elif line == 'state':
                self.reply({'ok': True, 'data': {'frame': 10, 'fps': 60}})
            elif line == 'set upscaler nope':
                self.reply({'ok': False, 'error': 'upscaler must be off|fsr1|fsr3|dlss|fsr4'})
            elif line.startswith('set '):
                self.reply({'ok': True, 'data': {line.split()[1]: line.split(' ', 2)[2], 'applied': 'live'}})
            elif line == 'save':
                self.reply({'ok': True, 'data': {'saved': True}})
            else:
                self.reply({'ok': True, 'data': {'echo': line}})

    def reply(self, obj):
        self.wfile.write((json.dumps(obj) + '\n').encode())


def check(name, condition, detail=''):
    global failures
    if not condition:
        failures += 1
        print(f'FAIL {name}: {detail}')


def mcp(messages, token=TOKEN, port=0):
    env = dict(os.environ, SAVAGEWIND_HOST='127.0.0.1', SAVAGEWIND_CONTROL=str(port), SAVAGEWIND_TIMEOUT='2')
    env.pop('SAVAGEWIND_CONTROL_TOKEN', None)
    if token:
        env['SAVAGEWIND_CONTROL_TOKEN'] = token
    text = ''.join(json.dumps(m) + '\n' for m in messages)
    out = subprocess.run([sys.executable, SERVER], input=text, capture_output=True, text=True, env=env, timeout=20).stdout
    return [json.loads(line) for line in out.splitlines()]


def tool(name, arguments, **kwargs):
    reply = mcp([{'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': arguments}}],
                **kwargs)[0]['result']
    text = reply['content'][0]['text']
    return reply['isError'], text if reply['isError'] else json.loads(text)


def main():
    game = socketserver.ThreadingTCPServer(('127.0.0.1', 0), Game)
    port = game.server_address[1]
    threading.Thread(target=game.serve_forever, daemon=True).start()

    replies = mcp([{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
                   {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                   {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
                   {'jsonrpc': '2.0', 'id': 3, 'method': 'nope'}], port=port)
    check('initialize', replies[0]['result']['serverInfo']['name'] == 'savagewind-mcp', replies[0])
    names = [t['name'] for t in replies[1]['result']['tools']]
    check('tools/list', names == ['status', 'get_settings', 'set_settings', 'apply_preset', 'frames', 'report',
                                  'position', 'command'], names)
    check('no handler leaks', all('handler' not in t for t in replies[1]['result']['tools']))
    check('unknown method', replies[2]['error']['code'] == -32601, replies[2])

    failed, out = tool('status', {}, port=port)
    check('status', not failed and out == {'version': {'version': '0.6.0-alpha.6'}, 'state': {'frame': 10, 'fps': 60}}, out)

    seen.clear()
    failed, out = tool('set_settings', {'settings': {'upscaler': 'dlss', 'vsync': False, 'fps': 120}}, port=port)
    check('set_settings sends in order and saves', seen == ['set upscaler dlss', 'set vsync false', 'set fps 120', 'save'], seen)
    check('set_settings result', not failed and out['saved'] is True and set(out['applied']) == {'upscaler', 'vsync', 'fps'}
          and out['failed'] == {}, out)

    seen.clear()
    failed, out = tool('set_settings', {'settings': {'upscaler': 'nope', 'fps': 60}, 'save': False}, port=port)
    check('rejected setting is reported', not failed and out['failed'] == {'upscaler': 'upscaler must be off|fsr1|fsr3|dlss|fsr4'}
          and 'fps' in out['applied'] and 'saved' not in out, out)
    check('save false sends no save', seen == ['set upscaler nope', 'set fps 60'], seen)

    seen.clear()
    failed, out = tool('apply_preset', {'preset': 'smooth_120'}, port=port)
    check('preset', seen == ['set upscaler dlss', 'set upscale_quality quality', 'set fps 120', 'save'], seen)
    failed, out = tool('apply_preset', {'preset': 'nope'}, port=port)
    check('unknown preset', failed and 'preset must be one of' in out, out)

    seen.clear()
    failed, out = tool('command', {'words': ['goto', 'shrine', 'oman au', 'q"uote\\']}, port=port)
    check('command quotes words', seen == ['goto shrine "oman au" "q\\"uote\\\\"'], seen)
    failed, out = tool('command', {'words': ['a\nb']}, port=port)
    check('newline rejected', failed and 'newlines' in out, out)

    failed, out = tool('status', {}, port=port, token='wrong-token-0123456789')
    check('wrong token', failed and 'token' in out, out)
    failed, out = tool('status', {}, port=1)
    check('game not running', failed and 'cannot reach Savage Wind' in out, out)
    failed, out = tool('nope', {}, port=port)
    check('unknown tool', failed and 'Unknown tool' in out, out)

    print(f'{"FAILED" if failures else "ok"}: savagewind_mcp ({failures} failed)')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
