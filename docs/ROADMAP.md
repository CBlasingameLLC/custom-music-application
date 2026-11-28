# Roadmap

What is built, what comes next, and what is known and not known about it. Written 2026-11-28, after 0.17.0.

## Built in this round

| Release | What | Where to look |
|---|---|---|
| 0.16.0 | The phone's lock screen is given the buttons of what is playing; lyrics that follow the music and hold still; Now Playing as four pages that snap; a solid top bar; swipe on the mini-player and on shelves | `player.js` (`registerLockScreen`), `views/nowplaying.js`, Settings > Diagnostics |
| 0.17.0 | **Continue listening** on Home and on the Podcasts page, **Resume** on a show's page, a show can be heard oldest first; and **What to get** (Discover): the albums that would bring the most of what is played into the library, from the history and from Spotify's account data | `podcasts/store.py` (`continue_listening`), `views/podcasts.js`; `recommend/planner.py`, `views/plan.js` |

## Next: 0.18, Auto-DJ without any AI

`mixes.radio` already picks songs that were played in the same sittings as a seed, of the same genre, era and artist, with a limit per artist. The DJ is that, made endless and explained:

1. **Endless.** An auto-DJ queue tops itself up (`POST /api/dj/next`) when three songs are left; the seed is the last few songs played plus a taste profile from the history.
2. **Reasons.** Each song carries a `why` ("played together with X 14 times", "you played it 41 times last year and not since March", "same era and genre as X") that Now Playing shows. This is also what the voice of the later stages reads from, so it has to be true by construction: every reason is a query over the history, not text made up.
3. **Skips teach.** A play made here is written down (with how long it lasted) only once it has counted as a play, so a song that was skipped is not written down at all. Record those too, in a table of their own (the song, when, how long it was heard); a song left inside ten seconds then counts against that song and, a little, against its artist for the sitting.
4. **A slider**, Familiar / Mixed / New to you, sets the share of songs played often, songs not played for 180 days or more (the rediscoveries), and songs never played.
5. **Time of day.** Songs are weighted by the hours they were played at (the stats code already buckets plays by hour).

Acceptance: with a fixed seed the queue is the same; never the same artist twice in a row; no more than a third of 30 songs from one artist; the share of familiar, rediscovered and new songs within ten points of the slider over 50 songs; no song twice inside 60. No new dependency and no model.

## Next: 0.19, Jam (passengers control the music in the car)

**What Spotify's Jam does:** the host starts a session, others join with a code or by scanning one, everyone adds songs, the host keeps control and can remove people. The music plays on the host's device.

**What is different here:** the music is on the Pi, which answers only inside the tailnet. A passenger's phone is not in the tailnet. Three ways to let it in, and the one to build:

| Way | Verdict |
|---|---|
| Put every passenger in the tailnet (an invite, or sharing the Pi's node with ACLs that allow one port) | Works, and exposes nothing new, but every passenger installs Tailscale and signs in. Not "scan and go". Keep it as the fallback for a regular passenger. |
| A cloud relay (a free serverless function that the host and the guests all talk to) | Needs no inbound door, but adds an account, a third party that sees the song names, and something to keep running. Rejected for a local-first app. |
| **A small guest gateway on one port, published with Tailscale Funnel** | Build this. Details below. |

**The design**

- The host taps *Jam* on Now Playing. The server makes a session (`POST /api/jam`): an 8-character code (about 40 bits), a join link with a QR code, an expiry (12 hours, or when the host ends it), and a queue that lives on the server.
- The guest page is a small static page served by a **second FastAPI app on its own local port** (for example 8765) that mounts only the Jam routes and accepts no cookie or token of the main app. It can: show what is playing and what is next, search (two characters at least, twenty results, titles and artists only: no audio, no files, no covers), add a song, and vote to skip. `tailscale funnel --bg --https=8443 8765` publishes that port and nothing else (the flags changed in Tailscale 1.52: check them against `tailscale funnel --help` on the Pi); the main app stays on `tailscale serve` (port 443, tailnet only).
- **Playback stays on the host's phone** (Bluetooth or CarPlay to the car), as it is today. Guests never receive audio, so Funnel's bandwidth limits do not matter.
- **The queue is on the server**, because the host's page is not reliably awake: while it plays audio, iOS keeps it running, so it polls the session every few seconds and calls the player's existing "add to queue" for what the guests asked for. If a poll is missed the requests wait on the server.
- Controls on the host: approve or auto-add; at most three waiting songs per guest; a skip vote needs a majority of the guests present, and the host always can; remove a guest; end the Jam (every guest token stops working at once).

**What to get right**

- Funnel's documentation lists what it does not say: it names no bandwidth numbers, and it does not say whether the visitor's address reaches an HTTP backend (the PROXY protocol, which does carry it, is documented for TCP forwarding only). So **do not rate-limit by address**: limit by code and by guest token, with a global ceiling and a switch that turns the gateway off.
- The gateway is the only part of the app that the internet can reach. Keep it small enough to read in one sitting, check the `Host` header against the funnel name, cap request sizes, and test the paths and methods it must refuse. A later step could make it a separate process that has no write access to the library database.
- Funnel is **beta** (Tailscale says so), needs Tailscale 1.38.3 or later, HTTPS and MagicDNS on in the tailnet, and a `funnel` node attribute in the policy; it can listen only on ports 443, 8443 and 10000, over TLS; one port cannot be both Serve and Funnel.

Effort: about the size of 0.15, the streaming quality release (a store, a second app, a host panel, a guest page, a QR code made on the server with a small library such as `segno`, and tests of everything the gateway must refuse).

## Next: 0.20, the voice and a small model (optional, and only if 0.18 is used)

**The model is never the DJ's memory.** Every fact in what the DJ says comes from the history (the `why` of 0.18). A model, if there is one, only puts those facts into a sentence, and its answer is checked: it may use no number and no name that was not in what it was given, or the template's text is spoken instead.

**Speech.** Piper (offline, ONNX voices) makes the clip; ffmpeg (already used for streaming quality) makes it small; it joins the queue as an item of its own kind between two songs, so it plays through the same audio element as everything else and the lock screen works. A clip is made while the song before it plays (three or four minutes of room), kept by a hash of its text and voice, and deleted after it plays. Not measured: one guide reports a real-time factor near 0.19 on a Pi 5, which has not been checked here. Benchmark the voice that will be used before building on it.

**The model, if wanted.** `llama.cpp`'s server on 127.0.0.1 as a systemd service, called through its OpenAI-compatible endpoint; the address is a setting, so it can also point at a bigger machine at home that is on at the time, and nothing is spoken by a model when none answers. What is known about the speed: a paper that measured Ollama with q4_K_M models on an 8 GB Pi 5 reports **5 to 15 tokens per second for models up to 1.5 billion parameters, 2 to 5 for 3 billion, and over 20 below 360 million**, with about 10 W at the peak, and recommends the Pi 5 for models up to 1.5 billion. Decoding is limited by memory bandwidth (Arm measures 13.8 GB/s on the Pi 5), which is why the size of the model is what counts. For a clip of 40 tokens that is roughly 3 to 8 seconds at 1.5 billion, and 8 to 20 at 3 billion: both fit inside the length of one song when the clip is started in time, but the larger one leaves little room when the Pi is also converting songs for a phone, so the model runs at a lower priority than streaming and the template is always the fallback. The time to read the prompt was not measured.

**Requests in words** ("something mellow for a night drive") are turned by the model into a *query over the library* (genres that exist, years, play counts, not played since), written as JSON the grammar of the server forces to be valid, and then run by the app. The model chooses filters; it does not choose songs, so it cannot invent one.

**Not decided:** which model (check its licence before choosing), whether the voice should be a person-like one, and whether voice requests (a local speech-to-text such as whisper.cpp, which has not been measured on this Pi) are wanted at all; the phone's own dictation key already fills a text box.

## What is not verified anywhere in this list

- Nothing from 0.16.0 has been run on an iPhone: the lock screen buttons, the feel of the pages and the snapping are tested in Chromium and, for the page's state, in Safari's engine; the Diagnostics row in Settings says what the lock screen was given.
- The layout of `YourLibrary.json` was written from what Spotify's help page says it holds (saved songs, albums, artists, shows and episodes) and from the usual field names; it has not been read from a real export. The import shows what it found, so a file it cannot read says so.
- Speeds of models and voices on the Pi are the figures of others, quoted above, until they are measured on this Pi.

## Sources

- Tailscale Funnel: <https://tailscale.com/kb/1223/funnel> and <https://tailscale.com/docs/reference/tailscale-cli/funnel> (last validated January 2026)
- Models on a Raspberry Pi 5: "An Evaluation of LLMs Inference on Popular Single-board Computers", section 4.1, <https://arxiv.org/html/2511.07425v1>; memory bandwidth: <https://learn.arm.com/learning-paths/cross-platform/llm-decode-roofline/how-decode-uses-memory/>
- What Spotify's data export holds: <https://support.spotify.com/us/article/understanding-your-data/>
