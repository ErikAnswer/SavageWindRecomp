#!/usr/bin/env python3
"""MCP server (stdio) for a running Savage Wind: reads and changes its settings over the control socket.

The game must run with SAVAGEWIND_CONTROL=<port>; from another machine also with SAVAGEWIND_CONTROL_BIND and
SAVAGEWIND_CONTROL_TOKEN (docs/CONTROL.md). This server reads:

  SAVAGEWIND_HOST            where the game runs (default 127.0.0.1)
  SAVAGEWIND_CONTROL         the port (default 7777)
  SAVAGEWIND_CONTROL_TOKEN   the token, when the game asks for one
  SAVAGEWIND_TIMEOUT         connect and reply timeout in seconds (default 5)

Python 3.8 or later, no extra packages.
"""
import json
import os
import socket
import sys

MAX_REPLY = 1024 * 1024
PRESETS = {
    'quality_60': {'upscaler': 'dlss', 'upscale_quality': 'quality', 'fps': '60'},
    'smooth_120': {'upscaler': 'dlss', 'upscale_quality': 'quality', 'fps': '120'},
    'safe_30': {'fps': '30'},
}


class ControlError(Exception):
    pass


def endpoint():
    host = os.environ.get('SAVAGEWIND_HOST') or '127.0.0.1'
    port = os.environ.get('SAVAGEWIND_CONTROL') or '7777'
    if not port.isascii() or not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ControlError('SAVAGEWIND_CONTROL must be a port from 1 to 65535')
    return host, int(port)


def quote(word):
    word = str(word)
    if '\n' in word or '\0' in word:
        raise ControlError('arguments cannot contain newlines or NUL')
    if word and not any(c in word for c in ' \t\r"\\'):
        return word
    return '"' + word.replace('\\', '\\\\').replace('"', '\\"') + '"'


def read_line(conn):
    chunks = []
    size = 0
    while True:
        chunk = conn.recv(65536)
        if not chunk:
            raise ControlError('the game closed the connection (wrong or missing token?)')
        before, end, _ = chunk.partition(b'\n')
        chunks.append(before)
        size += len(before)
        if size > MAX_REPLY:
            raise ControlError('reply too large')
        if end:
            return json.loads(b''.join(chunks).decode('utf-8'))


def run(commands):
    """Run each command (a list of words) on one connection; returns the reply of each."""
    host, port = endpoint()
    timeout = float(os.environ.get('SAVAGEWIND_TIMEOUT') or 5)
    token = os.environ.get('SAVAGEWIND_CONTROL_TOKEN')
    try:
        with socket.create_connection((host, port), timeout=timeout) as conn:
            if token:
                conn.sendall(('auth ' + token + '\n').encode('utf-8'))
                read_line(conn)
            replies = []
            for words in commands:
                conn.sendall((' '.join(quote(w) for w in words) + '\n').encode('utf-8'))
                replies.append(read_line(conn))
            return replies
    except OSError as exc:
        raise ControlError(f'cannot reach Savage Wind at {host}:{port}: {exc}. Is the game running with '
                           'SAVAGEWIND_CONTROL (and SAVAGEWIND_CONTROL_BIND and SAVAGEWIND_CONTROL_TOKEN)?') from exc


def data(reply):
    if not reply.get('ok'):
        raise ControlError(reply.get('error') or 'the game answered with an error')
    return reply.get('data') or {}


def one(*words):
    return data(run([list(words)])[0])


def tool_status(_args):
    version, state = run([['version'], ['state']])
    return {'version': data(version), 'state': data(state)}


def tool_get_settings(args):
    key = args.get('key')
    return one('get', key) if key else one('get')


def apply(settings, save):
    if not isinstance(settings, dict) or not settings:
        raise ControlError('settings must be an object of setting names and values')
    commands = [['set', key, json.dumps(value) if isinstance(value, bool) else value] for key, value in settings.items()]
    if save:
        commands.append(['save'])
    replies = run(commands)
    result = {'applied': {}, 'failed': {}}
    for key, reply in zip(settings, replies):
        if reply.get('ok'):
            result['applied'][key] = reply.get('data')
        else:
            result['failed'][key] = reply.get('error')
    if save:
        result['saved'] = bool(replies[-1].get('ok'))
    return result


def tool_set_settings(args):
    return apply(args.get('settings'), args.get('save', True))


def tool_apply_preset(args):
    name = args.get('preset')
    if name not in PRESETS:
        raise ControlError('preset must be one of ' + ', '.join(PRESETS))
    return apply(PRESETS[name], args.get('save', True))


def tool_frames(args):
    return one('frames', int(args.get('seconds', 5)))


def tool_report(_args):
    return one('report')


def tool_position(_args):
    return one('pos')


def tool_command(args):
    words = args.get('words')
    if not isinstance(words, list) or not words:
        raise ControlError('words must be a list: the command and its arguments')
    return run([words])[0]


SAVE = {'type': 'boolean', 'description': 'Also write the settings file, so they survive a restart (default true).'}
TOOLS = [
    {'name': 'status', 'handler': tool_status,
     'description': 'Check that Savage Wind is running and reachable: version, frame number, uptime, fps and hour of day.',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'get_settings', 'handler': tool_get_settings,
     'description': 'Read every setting of the running game, or one (key).',
     'inputSchema': {'type': 'object', 'properties': {'key': {'type': 'string', 'description': 'One setting, e.g. upscaler, fps, vsync.'}}}},
    {'name': 'set_settings', 'handler': tool_set_settings,
     'description': 'Change settings of the running game, in the order given (set upscaler before upscale_quality). '
                    'Enums take names (upscaler: off|fsr1|fsr3|dlss|fsr4), booleans true/false, fps a rate the game '
                    'offers. Each setting reports applied live or needs_restart; rejected ones come back under failed.',
     'inputSchema': {'type': 'object', 'required': ['settings'],
                     'properties': {'settings': {'type': 'object', 'description': 'Setting names and values.'}, 'save': SAVE}}},
    {'name': 'apply_preset', 'handler': tool_apply_preset,
     'description': 'Apply a preset: quality_60 (DLSS Quality, 60 fps), smooth_120 (DLSS Quality, 120 fps) or safe_30 '
                    '(30 fps, for a mechanic that breaks at a higher rate).',
     'inputSchema': {'type': 'object', 'required': ['preset'],
                     'properties': {'preset': {'type': 'string', 'enum': list(PRESETS)}, 'save': SAVE}}},
    {'name': 'frames', 'handler': tool_frames,
     'description': 'Frame pacing of the last seconds: fps average, frame time p50/p95/p99/max and slow frame counts.',
     'inputSchema': {'type': 'object', 'properties': {'seconds': {'type': 'integer', 'minimum': 1, 'maximum': 60}}}},
    {'name': 'report', 'handler': tool_report,
     'description': 'The block for a bug report: version, graphics card, processor, memory, frame rate, position and every setting.',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'position', 'handler': tool_position,
     'description': "Link's position and the place line that says where a bug happened.",
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'command', 'handler': tool_command,
     'description': 'Run any control command (docs/CONTROL.md; "help" lists them): time, weather, goto, shot, give... '
                    'Developer commands change the game or its memory: use them only when asked to.',
     'inputSchema': {'type': 'object', 'required': ['words'],
                     'properties': {'words': {'type': 'array', 'items': {'type': 'string'},
                                              'description': 'The command and its arguments, one word each.'}}}},
]
HANDLERS = {tool['name']: tool['handler'] for tool in TOOLS}


def send(message):
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + '\n')
    sys.stdout.flush()


def call(params):
    handler = HANDLERS.get(params.get('name'))
    try:
        if not handler:
            raise ControlError('Unknown tool: ' + str(params.get('name')))
        text, failed = json.dumps(handler(params.get('arguments') or {}), ensure_ascii=False, indent=2), False
    except (ControlError, ValueError, TypeError) as exc:
        text, failed = 'Error: ' + str(exc), True
    return {'isError': failed, 'content': [{'type': 'text', 'text': text}]}


def handle(request):
    request_id, method, params = request.get('id'), request.get('method', ''), request.get('params') or {}
    if request_id is None:
        return
    if method == 'initialize':
        result = {'protocolVersion': params.get('protocolVersion') or '2024-11-05', 'capabilities': {'tools': {}},
                  'serverInfo': {'name': 'savagewind-mcp', 'version': '1.0.0'}}
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = {'tools': [{k: v for k, v in tool.items() if k != 'handler'} for tool in TOOLS]}
    elif method == 'resources/list':
        result = {'resources': []}
    elif method == 'prompts/list':
        result = {'prompts': []}
    elif method == 'tools/call':
        result = call(params)
    else:
        send({'jsonrpc': '2.0', 'id': request_id, 'error': {'code': -32601, 'message': 'Method not found: ' + method}})
        return
    send({'jsonrpc': '2.0', 'id': request_id, 'result': result})


def main():
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(request, dict):
            handle(request)


if __name__ == '__main__':
    main()
