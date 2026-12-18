# Data dictionary

## users
- email: unique user login, stored in lowercase.
- display_name: visible name in the UI.
- role: one of student, member, moderator, secretary.
- grade: school grade 5–11.
- class_letter: optional class letter.

## ideas
- title: short title up to 120 characters.
- body: description up to 2000 characters.
- status: submitted, under_review, in_progress, done, rejected.
- author: user who submitted the idea.
- vote_count: cached count of votes.

## appeals
- kind: review or proposal.
- visibility: public or private.
- status: new, in_progress, resolved, declined.
- subject: short summary.
- body: full message content.
