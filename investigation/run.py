"""Run one frozen study case. No network access unless --live is explicitly set."""
import argparse
import json
import os
from pathlib import Path
import time
from datetime import datetime, timezone

from study import INDEX, MODEL, execute, sha

MODEL_MODES = ('autonomous', 'matched', 'shared-draft', 'review-order')
GROUP = {'matched': 'B', 'shared-draft': 'C', 'review-order': 'D'}
STOP = {'completed', 'unresolved', 'unaccepted', 'triage', 'abstain'}


def save(path, obj):
    with path.open('x', encoding='utf8') as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2, allow_nan=False)


class Transport:
    """Send only model input to the documented host. Credentials never enter the journal."""
    def __init__(self, root):
        self.root = root
        self.n = 0
        self.failed = False

    def __call__(self, body):
        from http.client import HTTPSConnection
        self.n += 1
        connection = HTTPSConnection('api.deepseek.com', timeout=90)
        data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        item = {'sent_at': datetime.now(timezone.utc).isoformat(), 'model': body['model'],
                'request_sha256': sha(data), 'call': self.n}
        began = time.monotonic()
        try:
            connection.request('POST', '/v1/chat/completions', data, {
                'Content-Type': 'application/json',
                'Authorization': 'Bearer ' + os.environ['DEEPSEEK_API_KEY']})
            response = connection.getresponse()
            item['http_status'] = response.status
            if response.status != 200:
                raise RuntimeError('Model service HTTP ' + str(response.status))
            payload = json.load(response)
            item.update(usage=payload.get('usage'), response_model=payload.get('model'))
            return payload
        except Exception as exc:
            item['error_class'] = type(exc).__name__
            self.failed = True
            raise RuntimeError('Transport failed. See local call metadata.') from None
        finally:
            connection.close()
            item['elapsed_seconds'] = time.monotonic() - began
            save(self.root / f'call-{self.n:02d}.json', item)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('fixed', 'scripted', *MODEL_MODES))
    parser.add_argument('--case', default='S10105-L495')
    parser.add_argument('--arm', choices=('single', 'multi'))
    parser.add_argument('--task', choices=('yield', 'risk'))
    parser.add_argument('--out', type=Path, help='New output directory. Required for live calls.')
    parser.add_argument('--live', action='store_true', help='Explicitly allow paid DeepSeek calls.')
    parser.add_argument('--retry-once', action='store_true', help='Allow one additional model attempt.')
    args = parser.parse_args()
    mode, case = args.mode, args.case
    if case not in INDEX:
        parser.error('Unknown case. See packets/manifest.json.')
    group = INDEX[case]['group']
    if mode in GROUP and GROUP[mode] != group:
        parser.error(f'{mode} requires a group {GROUP[mode]} case.')
    if mode == 'autonomous' and group == 'C':
        parser.error('Group C only used shared-draft review.')
    if args.task and mode not in ('autonomous', 'scripted'):
        parser.error('--task applies only to autonomous or scripted investigation.')
    if args.task == 'risk' and group != 'D':
        parser.error('The risk prompt was used on group D only.')
    if args.arm and mode not in ('autonomous', 'scripted', 'matched'):
        parser.error('This mode does not take an arm.')
    if args.retry_once and mode not in ('autonomous', 'matched'):
        parser.error('Only autonomous or matched runs allow a retry.')
    if mode in MODEL_MODES:
        if not (args.live and args.out and os.environ.get('DEEPSEEK_API_KEY')):
            parser.error('This mode requires --live, --out and a DEEPSEEK_API_KEY environment variable.')
    elif args.live:
        parser.error('An offline mode cannot be used with --live.')
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
    arm, task = args.arm or 'single', args.task or 'yield'
    for n in range(1, 3 if args.retry_once else 2):
        if args.out:
            dest = args.out / f'attempt-{n}'
            dest.mkdir()
            save(dest / 'start.json', {'case': case, 'group': group, 'mode': mode, 'task': args.task,
                                       'arm': args.arm, 'live': args.live,
                                       'model': MODEL if args.live else None})
        transport = Transport(dest) if args.live else None
        began = time.monotonic()
        try:
            result = execute(case, mode, arm, task, transport)
        except Exception as exc:
            if not args.live:
                raise
            result = {'status': 'runner_error', 'error_class': type(exc).__name__}
        elapsed = time.monotonic() - began
        summary = dict(case=case, group=group, mode=mode, attempt=n, seconds=round(elapsed, 3),
                       model_calls=transport.n if transport else 0)
        for field in ('ranking', 'protocol_test_only', 'status', 'metrics', 'error_class'):
            if field in result:
                summary[field] = result[field]
        if 'records' in result:
            summary['stages'] = {k: r['status'] for k, r in result['records'].items()}
        if args.out:
            save(dest / 'result.json', result)
            save(dest / 'summary.json', summary)
        print(json.dumps(summary, indent=2))
        if transport and transport.failed:
            raise SystemExit('Transport error. The client stops without a paid retry.')
        if not args.live or mode in ('shared-draft', 'review-order') or result['status'] in STOP:
            return
    raise SystemExit('Attempt limit reached.')


if __name__ == '__main__':
    main()
