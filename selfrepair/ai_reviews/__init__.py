"""AI Reviews: private, ready-to-copy reviews of pull and merge requests.

Nothing here can write to a provider: `reader.py` is the only client, and it
only sends GET requests. A person copies the draft and posts it themselves.
"""
