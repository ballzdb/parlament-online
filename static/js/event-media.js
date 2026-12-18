// Explicit user activation only: no YouTube request before clicking the video.
document.addEventListener('click', function (event) {
  if (!(event.target instanceof Element)) return;
  const link = event.target.closest('a[data-youtube-id]');
  if (!link || event.defaultPrevented || event.button !== 0 ||
      event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  const id = link.dataset.youtubeId;
  if (!/^[A-Za-z0-9_-]{11}$/.test(id)) return;
  const frame = link.closest('.event-video-frame');
  if (!frame) return;
  event.preventDefault();
  const player = document.createElement('iframe');
  player.title = 'Відео події — YouTube';
  player.src = 'https://www.youtube-nocookie.com/embed/' + id + '?autoplay=1';
  player.allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen';
  player.allowFullscreen = true;
  player.referrerPolicy = 'strict-origin-when-cross-origin';
  player.className = 'event-video-player';
  // Preserve the original external link as an accessible fallback.
  const fallback = link.cloneNode(true);
  fallback.removeAttribute('data-youtube-id');
  fallback.className = 'event-media-caption event-video-fallback';
  fallback.textContent = 'Відкрити відео на YouTube ↗';
  frame.replaceChildren(player, fallback);
  player.focus();
});
