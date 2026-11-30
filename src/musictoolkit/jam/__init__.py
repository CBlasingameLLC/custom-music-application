"""Jam: passengers in the car add songs to the music from their own phones.

The music plays on the host's phone (Bluetooth or CarPlay to the car), as it does without a Jam. What a Jam adds is a small page that a guest opens by scanning a code, from which the
guest can see what is playing, look for a song, add it, and vote to skip. Guests never receive audio, files or covers: only titles and artists.

* `store`: a Jam as it is kept (the guests, the songs they asked for, the votes) and the rules that apply to it. No network, no clock of its own: tested to the letter.
* `funnel`: turning Tailscale Funnel on for the guests' page while a Jam runs and off when it ends (the only part of the app that the internet can reach).
* `gateway`: the guests' side of the app, a second small web app on its own port that serves the guests' page and nothing else.
* `manager`: starts and ends a Jam (the store, the gateway, the Funnel) and is what the host's side of the app talks to.
"""
