"""Bounded event previews; never fetch third-party media on the server."""

import re
from urllib.parse import parse_qs, urlsplit

from django.db.models import OuterRef, Subquery

from .feed_views import can_read_feed, post_queryset
from .models import Event, ParliamentPost


def youtube_id(url):
    """Only allow recognised HTTPS YouTube URLs and strictly valid video IDs."""
    try:
        parts = urlsplit(url or '')
        if parts.scheme != 'https' or parts.username or parts.password or parts.port not in (None, 443):
            return ''
        host = parts.hostname
        path = parts.path.strip('/').split('/')
        if host == 'youtu.be' and len(path) == 1:
            candidate = path[0]
        elif host in {'youtube.com', 'www.youtube.com', 'm.youtube.com',
                       'www.youtube-nocookie.com', 'youtube-nocookie.com'}:
            if path == ['watch']:
                candidate = parse_qs(parts.query).get('v', [''])[0]
            elif len(path) == 2 and path[0] in {'shorts', 'embed', 'live'}:
                candidate = path[1]
            else:
                return ''
        else:
            return ''
        return candidate if re.fullmatch(r'[A-Za-z0-9_-]{11}', candidate) else ''
    except (ValueError, TypeError):
        return ''


def attach_event_media(user, events):
    """Attach the latest approved photo gallery, video and link for each event.

    At most three posts per visible event; photos are loaded as metadata only.
    Separate selections mean a new text or video report cannot hide older photos.
    """
    events = list(events)
    if not events or not can_read_feed(user):
        return events
    published = ParliamentPost.objects.filter(
        event_id=OuterRef('pk'), status=ParliamentPost.Status.PUBLISHED,
    ).order_by('-published_at', '-pk')
    selection = list(Event.objects.filter(pk__in=[event.pk for event in events]).annotate(
        photo_post_id=Subquery(published.filter(photos__isnull=False).values('pk')[:1]),
        video_post_id=Subquery(published.exclude(video_url='').values('pk')[:1]),
        link_post_id=Subquery(published.exclude(link_url='').values('pk')[:1]),
    ).values('pk', 'photo_post_id', 'video_post_id', 'link_post_id'))
    ids = {row[key] for row in selection for key in
           ('photo_post_id', 'video_post_id', 'link_post_id') if row[key] is not None}
    posts = {post.pk: post for post in post_queryset().filter(
        pk__in=ids, status=ParliamentPost.Status.PUBLISHED,
    )}
    by_event = {row['pk']: row for row in selection}
    for event in events:
        row = by_event.get(event.pk, {})
        for attribute, key in (('preview_photo_post', 'photo_post_id'),
                               ('preview_video_post', 'video_post_id'),
                               ('preview_link_post', 'link_post_id')):
            post = posts.get(row.get(key))
            setattr(event, attribute, post if post and post.event_id == event.pk else None)
        event.preview_youtube_id = youtube_id(
            event.preview_video_post.video_url if event.preview_video_post else ''
        )
    return events
