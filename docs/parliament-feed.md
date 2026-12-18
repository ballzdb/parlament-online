# Parliament activity feed

- Verified signed-in accounts can read the event schedule, archive and approved posts. Guests never receive event details. No public photo URLs or automatic third-party embeds.
- Members, commission heads and secretaries submit posts with optional event, HTTPS video and material links, and up to three photos. New uploads replace prior photos.
- A different secretary or moderator approves content after checking consent, safety and links. Edits hide the post until reapproved; moderators can unpublish or remove it. Author and reviewer can access nonpublic content.
- JPEG/PNG/WebP images are decoded, resized, re-encoded as JPEG without metadata, and stored in PostgreSQL (up to 300 KiB per photo). This avoids Render ephemeral storage and extra hosting accounts. Monitor database usage and backup retention; deletion does not immediately purge backups. No video file uploads.
- Apply migration 0005 (creates two tables). No existing records are modified by the migration. Before production deployment, confirm backups, school approval and a real-account smoke test. Do not publish children's identifiable images without appropriate authorisation. External links are reviewed by humans, not automatically scanned.
