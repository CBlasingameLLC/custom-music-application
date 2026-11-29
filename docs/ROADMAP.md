# Roadmap

What is built, what comes next, and what is known and not known about it. Written 2026-11-29, after 0.19.0.

## Built in this round

| Release | What | Where to look |
|---|---|---|
| 0.16.0 | The phone's lock screen is given the buttons of what is playing; lyrics that follow the music and hold still; Now Playing as four pages that snap; a solid top bar; swipe on the mini-player and on shelves | `player.js` (`registerLockScreen`), `views/nowplaying.js`, Settings > Diagnostics |
| 0.17.0 | **Continue listening** on Home and on the Podcasts page, **Resume** on a show's page, a show can be heard oldest first; and **What to get** (Discover): the albums that would bring the most of what is played into the library, from the history and from Spotify's account data | `podcasts/store.py` (`continue_listening`), `views/podcasts.js`; `recommend/planner.py`, `views/plan.js` |
| 0.18.0 | **DJ**: an endless queue from your listening (started on Home, or the DJ switch above any queue) with a reason for every song, a Familiar / Mixed / New to you slider, the time of day, and skips that teach it. No model | `recommend/dj.py`, `dj.js`, `views/dj.js`, Settings > DJ |
| 0.19.0 | **Jam**: passengers add songs to the music from their own phones. The app starts it (a code, a picture to scan, a link), publishes one small page of its own with Tailscale Funnel only while it runs, and takes it down again; the guests' songs go into the queue of the phone that plays. No terminal on the road | `jam/` (`store.py`, `gateway.py`, `funnel.py`, `manager.py`), `web/routers/jam.py`, `jam.js`, `views/jam.js`, `static/jam/`, Settings > Jam |

## Built: 0.19, Jam (passengers add songs from their own phones)

**What Spotify's Jam does:** the host starts a session, others join with a code or by scanning one, everyone adds songs, the host keeps control and can remove people. The music plays on the host's device.

**What is different here:** the music is on the Pi, which answers only inside the tailnet, and a passenger's phone is not in the tailnet. Putting every passenger in the tailnet works but is not "scan and go", and a cloud relay adds an account and a third party that sees the song names. So: **a small guest gateway on one port, published with Tailscale Funnel**, and only while a Jam runs.

**What was built** (the setup is in `packaging/linux/README.md`, "A Jam"):

- **The host taps *Jam* on Home** (a server only). `POST /api/jam` brings up a second FastAPI app on its own local port (`127.0.0.1:8765`) that has only the guests' routes, points Funnel at it (`tailscale funnel --bg --https=8443 http://127.0.0.1:8765`), and only then makes the Jam, so that a Funnel that will not turn on leaves nothing behind. Ending goes the other way: the Jam first (no guest can do anything more), then Funnel off, then the guests' app. The program writes a small file when it turns Funnel on and removes it when it turns it off; a start that finds it turns Funnel off, so a power cut cannot leave a Jam published.
- **No terminal on the road.** Every way Funnel can refuse is said in words with what to do about it (the one line to run once, `sudo tailscale set --operator=<user>`, the approval link, HTTPS certificates, a busy port), and *Settings, Jam, Try it now* runs a whole round (on, then off) before anybody is waiting.
- **The code** is eight letters and digits without look-alikes (about 40 bits), with a picture made on the server (`segno`: nothing is sent anywhere to make it) and a link.
- **Guests** hold a token in a header (no cookie, nothing of the main app): at most three songs waiting each; a skip needs most of the guests who asked in the last half minute and the host can always skip; the host can ask first, take a guest out, and end it. Titles of an episode or a station are never sent to the guests.
- **Playback stays on the host's phone.** It tells the server what is playing and what is next every three seconds and is told, in the same answer, what the guests asked for. Those songs go into its queue after the song that is playing and after the guests' songs already waiting, under the guest's name, and wait their turn when something else is played or the DJ changes its mix. A skip the guests voted for is done there and is not written down as the host's own skip.
- **Limits** are by the guest's token and by a ceiling for all together, with wrong codes counted for everybody (not by address: Funnel's documentation does not say that the visitor's address reaches an HTTP backend); bodies over 2 KB, any method but GET and POST, and any name but the server's are refused.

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
- **Nothing of the Jam was run on a real tailnet.** It was run against a stand-in for the `tailscale` command (`tests/fake_tailscale.py`) that prints what Tailscale's documentation says the command prints, and in Chromium with a second browser as the guest. What `tailscale funnel` prints when it refuses (the approval address, a permission denied, HTTPS not on) is looked for in its words: a change of those words would show the raw message instead of the nicer one, and `status --json` is read for `CapMap` and `CertDomains` only where they are there. The commands, the ports (443, 8443, 10000) and `set --operator` are from Tailscale's documentation. That `funnel ... off` turns off only the 8443 listener and leaves the app's `tailscale serve` on port 443 as it was follows from the documented command (it names the port) and was not tried.
- **No iPhone was used**, as the host or as a guest (Chromium made to look like one was). Whether an iPhone keeps the host's page running, and talking to the Jam every three seconds, while music plays with the screen locked, and for how long, is not known; a missed poll leaves the guests' songs waiting on the server and the guests are told that the music is not answering.
- Funnel's own behavior: how long a name takes to be reachable from outside the first time, and its bandwidth limits (the guests' page is a few kilobytes and carries no audio, so they should not matter).

## Sources

- Tailscale Funnel: <https://tailscale.com/kb/1223/funnel> and <https://tailscale.com/docs/reference/tailscale-cli/funnel> (last validated January 2026)
- Models on a Raspberry Pi 5: "An Evaluation of LLMs Inference on Popular Single-board Computers", section 4.1, <https://arxiv.org/html/2511.07425v1>; memory bandwidth: <https://learn.arm.com/learning-paths/cross-platform/llm-decode-roofline/how-decode-uses-memory/>
- What Spotify's data export holds: <https://support.spotify.com/us/article/understanding-your-data/>
