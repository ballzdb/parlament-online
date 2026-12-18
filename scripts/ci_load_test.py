"""Isolated, synthetic PostgreSQL benchmark. Never connects to a live host."""
import asyncio
import json
import math
import os
from pathlib import Path
import secrets
import string
import sys
import time
from urllib.parse import urlparse

STAGES = (25, 50, 100, 250, 455)
HOST, PORT = '127.0.0.1', 8000
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
db = urlparse(os.environ.get('DATABASE_URL', ''))
if (os.environ.get('ENV') != 'ci-load'
        or db.scheme not in ('postgresql', 'postgres')
        or db.hostname != HOST or db.path != '/parlament_loadtest'):
    raise SystemExit('Refusing: an isolated loopback PostgreSQL benchmark is required.')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()

from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.auth.hashers import make_password
from django.contrib.sessions.backends.db import SessionStore
from django.utils import timezone
from accounts.models import User
from ideas.models import Idea, IdeaVote
from appeals.models import Appeal

db_config = settings.DATABASES['default']
if db_config['HOST'] != HOST or db_config['NAME'] != 'parlament_loadtest':
    raise SystemExit('Refusing unexpected resolved database configuration.')


def seed(path):
    if User.objects.exists() or Idea.objects.exists() or Appeal.objects.exists():
        raise SystemExit('Refusing to seed a non-empty database.')
    now = timezone.now()
    users = User.objects.bulk_create([
        User(email=f'load-{i}@example.invalid', display_name=f'Synthetic {i}',
             grade=7 + i % 5, is_active=True, email_verified_at=now,
             password=make_password(None))
        for i in range(455)
    ])
    ideas = Idea.objects.bulk_create([
        Idea(author=users[i], title=f'Synthetic idea {i}', body='Synthetic test content.',
             moderation_status=Idea.ModerationStatus.APPROVED)
        for i in range(30)
    ])
    Appeal.objects.bulk_create([
        Appeal(author=users[i], subject=f'Synthetic appeal {i}', body='Synthetic test content.',
               visibility=Appeal.Visibility.PUBLIC if i % 2 == 0 else Appeal.Visibility.PRIVATE,
               public_approved=(i % 2 == 0))
        for i in range(20)
    ])
    sessions = []
    for user in users:
        session = SessionStore()
        session[SESSION_KEY] = str(user.pk)
        session[BACKEND_SESSION_KEY] = 'django.contrib.auth.backends.ModelBackend'
        session[HASH_SESSION_KEY] = user.get_session_auth_hash()
        session.create()
        sessions.append(session.session_key)
    # This file contains ONLY temporary synthetic sessions and is never an artifact.
    with open(path, 'w', encoding='utf-8') as handle:
        os.chmod(path, 0o600)
        json.dump({'sessions': sessions, 'ideas': [x.pk for x in ideas]}, handle)


async def request(method, path, session, expected):
    start = time.perf_counter()
    writer = None
    code = 0
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(HOST, PORT), 30)
        csrf = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(32))
        body = 'vote=1' if method == 'POST' else ''
        raw = (f'{method} {path} HTTP/1.1\r\nHost: {HOST}:{PORT}\r\n'
               f'Cookie: sessionid={session}; csrftoken={csrf}\r\n'
               f'X-CSRFToken: {csrf}\r\nConnection: close\r\n'
               f'Content-Type: application/x-www-form-urlencoded\r\n'
               f'Content-Length: {len(body)}\r\n\r\n{body}')
        writer.write(raw.encode('ascii'))
        await asyncio.wait_for(writer.drain(), 30)
        response = await asyncio.wait_for(reader.read(), 60)
        code = int(response.split(b'\r\n', 1)[0].split()[1])
    except (OSError, asyncio.TimeoutError, ValueError, IndexError):
        pass
    finally:
        if writer:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
    return (time.perf_counter() - start) * 1000, code, code == expected


async def stage(n, sessions, idea_id, method):
    routes = ('/', '/ideas/', '/ideas/events/', '/appeals/')
    started = time.perf_counter()
    results = await asyncio.gather(*[
        request(method, routes[i % len(routes)] if method == 'GET' else f'/ideas/{idea_id}/',
                sessions[i], 200 if method == 'GET' else 302)
        for i in range(n)
    ])
    elapsed = time.perf_counter() - started
    times = sorted(r[0] for r in results)
    pct = lambda q: round(times[max(0, math.ceil(q * len(times)) - 1)], 2)
    statuses = {}
    for _, code, _ in results:
        statuses[str(code)] = statuses.get(str(code), 0) + 1
    return {'concurrent_requests': n, 'scenario': 'read' if method == 'GET' else 'vote',
            'duration_s': round(elapsed, 3), 'requests_per_s': round(n / elapsed, 2),
            'p50_ms': pct(.5), 'p95_ms': pct(.95), 'p99_ms': pct(.99),
            'errors': sum(not r[2] for r in results), 'statuses': statuses}


async def benchmark(data):
    rows = []
    for idx, n in enumerate(STAGES):
        rows.append(await stage(n, data['sessions'], data['ideas'][idx], 'GET'))
        rows.append(await stage(n, data['sessions'], data['ideas'][idx], 'POST'))
    return rows


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] not in ('seed', 'run'):
        raise SystemExit('Usage: ci_load_test.py seed|run <synthetic-session-file>')
    mode, path = sys.argv[1:]
    if mode == 'seed':
        seed(path)
    else:
        with open(path, encoding='utf-8') as handle:
            data = json.load(handle)
        rows = asyncio.run(benchmark(data))
        integrity = []
        for idx, n in enumerate(STAGES):
            idea = Idea.objects.get(pk=data['ideas'][idx])
            votes = IdeaVote.objects.filter(idea=idea).count()
            integrity.append({'expected': n, 'votes': votes, 'counter': idea.vote_count,
                              'ok': votes == n == idea.vote_count})
        report = {'scope': 'CI loopback PostgreSQL and synthetic accounts only',
                  'workload': 'one simultaneous authenticated request per user per scenario',
                  'results': rows, 'vote_integrity': integrity}
        Path('benchmark-results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report, indent=2))
        if any(row['errors'] for row in rows) or not all(row['ok'] for row in integrity):
            raise SystemExit('Benchmark or integrity check failed.')
