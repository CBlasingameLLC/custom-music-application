# Roadmap

What is built, what comes next, and what is known and not known about it. Written 2026-11-29, after 0.20.0.

## Built in this round

| Release | What | Where to look |
|---|---|---|
| 0.16.0 | The phone's lock screen is given the buttons of what is playing; lyrics that follow the music and hold still; Now Playing as four pages that snap; a solid top bar; swipe on the mini-player and on shelves | `player.js` (`registerLockScreen`), `views/nowplaying.js`, Settings > Diagnostics |
| 0.17.0 | **Continue listening** on Home and on the Podcasts page, **Resume** on a show's page, a show can be heard oldest first; and **What to get** (Discover): the albums that would bring the most of what is played into the library, from the history and from Spotify's account data | `podcasts/store.py` (`continue_listening`), `views/podcasts.js`; `recommend/planner.py`, `views/plan.js` |
| 0.18.0 | **DJ**: an endless queue from your listening (started on Home, or the DJ switch above any queue) with a reason for every song, a Familiar / Mixed / New to you slider, the time of day, and skips that teach it. No model | `recommend/dj.py`, `dj.js`, `views/dj.js`, Settings > DJ |
| 0.19.0 | **Jam**: passengers add songs to the music from their own phones. The app starts it (a code, a picture to scan, a link), publishes one small page of its own with Tailscale Funnel only while it runs, and takes it down again; the guests' songs go into the queue of the phone that plays. No terminal on the road | `jam/` (`store.py`, `gateway.py`, `funnel.py`, `manager.py`), `web/routers/jam.py`, `jam.js`, `views/jam.js`, `static/jam/`, Settings > Jam |
| 0.20.0 | **The DJ's voice**: a few words before one song in four, built from what the DJ counted (the title, the artist and the reason), made on the server by a program of your choice (Piper, for example) and put in the queue as a clip of its own right before the song; an optional small model may put the same facts in other words and is checked, and the DJ's own sentence is said when it fails the check. Nothing waits for it | `voice/` (`words.py`, `model.py`, `speaker.py`, `settings.py`), `web/routers/voice.py`, `voice.js`, `views/voice.js`, `items.js` (kind `voice`), `player.js`, Settings > DJ voice |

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

## Built: 0.20, the DJ's voice

**The rule from the plan held: the model is never the DJ's memory.** Every fact in what is said comes from the library (the title and artist, read on the server from the song's number and not taken from the page) and from the reason the DJ gave for choosing the song. `voice/words.py` builds the sentence from those facts (*Up next: Glacier, by Aurora Vale. You played it 41 times in 2023.*), and that is what is said when there is no model, when the model does not answer in time, and when the model's answer does not pass.

**What was built** (the setup is in `packaging/linux/README.md`, "The DJ's voice"):

- **A clip is a queue item of its own kind (`voice`)**, so it plays through the same audio element as everything else and the lock screen has the buttons of a song. The browser asks for the clip of a DJ song as the songs are added (`POST /api/voice/prepare`, one song in `every`, 4 by default), looks every two seconds whether it is ready, and puts it in the queue right before its song if that song has not begun; a clip that is not ready by its turn is never played. It is not a listen, the queue does not count it as a song, *Previous* does not go back to it, and a reload does not keep it.
- **A clip is said only before the song it is about.** It carries the number of the song, and the player passes over a clip whose next item is not that song (taken out, shuffled, moved): the one way this feature could say something false.
- **The sound is made by a program the owner names** (`[voice] speak_command`, the sentence on its standard input, the file to write at `{out}`): Piper reads the text from its standard input and takes `-m` for the voice and `-f` for the file (read from its source and command-line page, not run here). One at a time, in the background, at `nice -n 10`, with a time limit; what comes out must be a WAV file with sound in it, or the clip is said to have failed, in the first line the program wrote to its error output, and tried again after a minute. Clips are named by what they say and who says them, kept in `cache/voice` and thrown away oldest first over `cache_mb`.
- **The model is optional and its answer is checked** (`voice/model.py`, `voice/words.problem`): one request to an OpenAI-style chat address (llama.cpp's server), a time limit, and then the answer is thrown away if it has a number (in digits or in words) or a name that is not in the facts, a character that is not a letter, a digit or ordinary punctuation, an address, if it does not say which song, or if it is too short or too long. A model that is not running or is slow costs nothing. What the check cannot do is tell a wrong use of right words (*this week* for *in 2023*).
- **Settings, DJ voice, *Try it now*** makes a clip of a made-up song on the spot, plays it, says whether the sentence was the model's or the DJ's own (and why not, if the model's was thrown away), and how long the model and the voice took for how long a clip: the measurement this roadmap said to make before building on any figure of others.
- **The switch is per device** (kept in the browser). `[voice]` is checked like `[jam]`: a wrong setting stops `mtk serve` with a message, and nothing over HTTP can read or change it.

**What is different from the plan above, and why:**

- **No ffmpeg step.** The plan had ffmpeg make the clip small. A clip is a WAV of a few seconds (a few hundred kilobytes), the cache is capped, and one fewer program is one fewer thing to go wrong; it can be added if clips over mobile data turn out to matter.
- **Clips are kept, not deleted after they play**: the same song with the same reason is the same clip, so a song that comes round again costs nothing. The cache is pruned by size.
- **Requests in words were not built.** They stay next (below).

**Requests in words** ("something mellow for a night drive") are turned by the model into a *query over the library* (genres that exist, years, play counts, not played since), written as JSON the grammar of the server forces to be valid, and then run by the app. The model chooses filters; it does not choose songs, so it cannot invent one. That needs a model that is good at following a grammar and a measurement of how well a 1.5-billion-parameter one does it, so it comes after the voice has been used.

## Next: 0.21, requests in words (if wanted)

**Not decided:** which model (check its licence before choosing), whether the voice should be a person-like one, and whether voice requests (a local speech-to-text such as whisper.cpp, which has not been measured on this Pi) are wanted at all; the phone's own dictation key already fills a text box. What is known about the speed of models on the Pi is a paper that measured Ollama with q4_K_M models on an 8 GB Pi 5 and reports **5 to 15 tokens per second for models up to 1.5 billion parameters, 2 to 5 for 3 billion, and over 20 below 360 million**, with about 10 W at the peak; decoding is limited by memory bandwidth (Arm measures 13.8 GB/s on the Pi 5), which is why the size of the model is what counts. For a clip of 40 tokens that is roughly 3 to 8 seconds at 1.5 billion and 8 to 20 at 3 billion: those are the figures of others, to be replaced by what *Try it now* says on this Pi.

## What is not verified anywhere in this list

- Nothing from 0.16.0 has been run on an iPhone: the lock screen buttons, the feel of the pages and the snapping are tested in Chromium and, for the page's state, in Safari's engine; the Diagnostics row in Settings says what the lock screen was given.
- The layout of `YourLibrary.json` was written from what Spotify's help page says it holds (saved songs, albums, artists, shows and episodes) and from the usual field names; it has not been read from a real export. The import shows what it found, so a file it cannot read says so.
- Speeds of models and voices on the Pi are the figures of others, quoted above, until they are measured on this Pi (*Settings, DJ voice, Try it now* does it).
- **The voice was run against a stand-in for the voice program and for the model's server** (`tests/fake_speak.py`, `tests/fake_model.py`), in Chromium. Piper's flags (`-m`, `-f`, the text on its standard input) and llama.cpp's (`-m`, `--host`, `--port`, `-c`, `-t`, `--no-webui`, `/health`, `/v1/chat/completions`) are from their own source and documentation, and were not run here. Whether `pip install piper-tts` has a build for the Python on a Pi, whether a real model's sentences pass the check often enough to be worth having, and how a clip sounds were not tried.
- **No iPhone played a clip.** It is the same audio element and the same way of going on to the next item as for a song, so it should behave like one, but that was not tried.
- **Nothing of the Jam was run on a real tailnet.** It was run against a stand-in for the `tailscale` command (`tests/fake_tailscale.py`) that prints what Tailscale's documentation says the command prints, and in Chromium with a second browser as the guest. What `tailscale funnel` prints when it refuses (the approval address, a permission denied, HTTPS not on) is looked for in its words: a change of those words would show the raw message instead of the nicer one, and `status --json` is read for `CapMap` and `CertDomains` only where they are there. The commands, the ports (443, 8443, 10000) and `set --operator` are from Tailscale's documentation. That `funnel ... off` turns off only the 8443 listener and leaves the app's `tailscale serve` on port 443 as it was follows from the documented command (it names the port) and was not tried.
- **No iPhone was used**, as the host or as a guest (Chromium made to look like one was). Whether an iPhone keeps the host's page running, and talking to the Jam every three seconds, while music plays with the screen locked, and for how long, is not known; a missed poll leaves the guests' songs waiting on the server and the guests are told that the music is not answering.
- Funnel's own behavior: how long a name takes to be reachable from outside the first time, and its bandwidth limits (the guests' page is a few kilobytes and carries no audio, so they should not matter).

## Sources

- Tailscale Funnel: <https://tailscale.com/kb/1223/funnel> and <https://tailscale.com/docs/reference/tailscale-cli/funnel> (last validated January 2026)
- Models on a Raspberry Pi 5: "An Evaluation of LLMs Inference on Popular Single-board Computers", section 4.1, <https://arxiv.org/html/2511.07425v1>; memory bandwidth: <https://learn.arm.com/learning-paths/cross-platform/llm-decode-roofline/how-decode-uses-memory/>
- What Spotify's data export holds: <https://support.spotify.com/us/article/understanding-your-data/>
