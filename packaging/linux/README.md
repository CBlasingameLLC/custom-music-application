# Music Toolkit as a server (Raspberry Pi OS, Debian, Ubuntu)

Runs the same app as the Windows desktop one, without a window, so that every device at home (and, over a private network, away from
home) uses the library that lives on this computer. It is written for a Raspberry Pi 5 with an external drive, but any Linux computer
with Python 3.11 or newer will do (x86-64 and arm64 are both tested in CI).

**What it is not yet**: there are no accounts. One token signs a device in, and anyone who has it can use everything in the app,
including moving and deleting files. Reach it only from your own network or a private network such as Tailscale, and **never forward a
port from the internet to it** (the server refuses a request that came through Tailscale Funnel, which is that). There are no accounts of its
own: whoever is signed in can do everything. A device is signed in by the token, or, behind `tailscale serve`, because Tailscale says it belongs to an account
you listed (see *Sign in with Tailscale*).

## What goes where

| What | Where |
|---|---|
| The program | `/opt/musictoolkit/venv` |
| Its data (config, database, logs, caches, the token file) | `/var/lib/musictoolkit` (owner `mtk`). Keep it on the system disk, not on the music drive |
| Copies of the database | `/var/lib/musictoolkit/backups` (system disk) and `/srv/music/backups` (the music drive, another device): see *Back up the database* |
| The music drive | mounted at `/srv/music`; the library is `/srv/music/library`; new music goes into the library (a folder of its own, `/srv/music/library/_new`, keeps it apart until it is tidied: see *Add new music*); conversions go to `/srv/music/exports` (never inside the library) |
| The account it runs as | `mtk` (no login), in the group `music`, which the share that copies music over also uses |

## Install

```bash
sudo apt install -y python3-venv git
git clone --depth 1 --branch v0.43.0 https://github.com/CBlasingameLLC/custom-music-application.git
cd custom-music-application
sudo groupadd -f music
sudo useradd --system --home-dir /var/lib/musictoolkit --shell /usr/sbin/nologin --groups music mtk
sudo install -d -o mtk -g mtk -m 0750 /var/lib/musictoolkit
sudo python3 -m venv /opt/musictoolkit/venv
sudo /opt/musictoolkit/venv/bin/pip install .
```

On a Raspberry Pi every dependency installs from a ready-made arm64 wheel (nothing is compiled), on Python 3.11 (Raspberry Pi OS
"Bookworm") and 3.13 ("Trixie").

The drive: format it ext4 (`sudo mkfs.ext4 -L music -m 0 /dev/sdX1`, which **erases it**), and mount it by label at boot:

```
LABEL=music /srv/music ext4 defaults,noatime,nofail,x-systemd.device-timeout=30 0 2
```

Make the mount's top folder `root:music` with mode `2775`, and create `library` and `exports` in it, group `music`, mode `2775`. (Earlier copies of this guide had an
`inbox` folder made too. The program has no inbox: it looks for music only in the library folders, so an empty `inbox` can be removed.)
(The first one is so that the program can make the per-drive trash folder the Linux "move to trash" uses; the others so that both the
program and whoever copies music over can write.)

## Configure

Copy `packaging/linux/config.example.toml` to `/var/lib/musictoolkit/config.toml` (`sudo install -o mtk -g mtk -m 0640 ...`) and edit it. The part that matters:

```toml
[server]
host = "127.0.0.1"
port = 4533
allowed_hosts = ["musicpi.local"]
```

- `host`: `"127.0.0.1"` when a program on this computer (Tailscale Serve) passes requests on to the app, `"0.0.0.0"` to listen for other
  devices directly. The server **refuses to start** on any address but this computer's own without `allowed_hosts`.
- `allowed_hosts`: every name the devices reach it by, written exactly: `musicpi.local`, the Tailscale name from `tailscale status`
  (`musicpi.tail1234.ts.net`), an IP address. No wildcards, no ports. A request that names anything else gets `403 forbidden host`
  (this is what stops a web page on another site from using the app through your browser).
- `rescan_hours`: look for new songs by itself this often (0: only when the server starts, and when you press Refresh).
- `login_days`: how long a device that opened the sign-in link stays signed in (90).
- `ffmpeg`, `transcode_cache_mb`, `transcode_jobs`: songs at a lower bitrate for a phone on mobile data (see *Songs at a lower bitrate*).
- `tailscale_logins`: the Tailscale accounts that are signed in without the token (see *Sign in with Tailscale*). Empty: only the token signs a device in. It needs
  `host = "127.0.0.1"`, and the server refuses to start with it on any other address.

```toml
[database]
backup_hours = 24
backup_keep = 7
backup_folders = ["/srv/music/backups"]
```

- `backup_hours`: a copy of the database by itself this often (0: none by itself). `backup_keep`: the newest this many copies are kept in each folder. `backup_folders`:
  the folders besides `/var/lib/musictoolkit/backups` that get each copy. The server **refuses to start** with a value of the wrong kind, and says which. See
  *Back up the database*.

## Run it as a service

```bash
sudo cp packaging/linux/musictoolkit.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now musictoolkit
curl -s http://127.0.0.1:4533/healthz        # {"status":"ok","version":"…","library":{"folders":1,"available":1},"backups":"ok"}
journalctl -u musictoolkit -f                # what it says; the app's own log is /var/lib/musictoolkit/logs/musictoolkit.log
```

`/healthz` needs no token and tells nothing but the version, whether the library folders are there (`"status":"degraded"` when the
drive is not mounted) and whether the copies of the database are being made (`"backups":"ok"`, `"off"`, or `"overdue"`, which also makes the status `degraded`):
point a monitor at it.

**The token.** At its first start the server makes a random token and keeps it in `/var/lib/musictoolkit/server.token` (readable by `mtk`
only); it is never printed in a log. Show the link that signs a device in:

```bash
sudo -u mtk /opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml token --url https://musicpi.tail1234.ts.net
```

Open that link once on each device; it keeps the device signed in for `login_days` (90 by default), and the page then takes the
token out of the address, so a bookmark of the page is just the page. A device that has only the address (or whose cookie ended) is shown a page with a
box for the token: paste what `mtk token` prints there. (The cookie is `HttpOnly` and `SameSite=Lax`. The app also keeps a key in the browser's own storage, and
a device whose browser has lost the cookie but kept the key is signed in again before the page asks for anything: see *The Dock or Home Screen app asks for the
token again* below. *Settings, How this device signs in* has a button that signs a device out, key and cookie.) Anyone who has the link or the token has the app, so do not post either anywhere.
Eight wrong tokens in a minute make the server refuse every token for the rest of the minute (a device that is already signed in is not
affected). If you would rather choose the token yourself, put `MTK_TOKEN=<openssl rand -hex 32>` in
`/etc/musictoolkit.env` (mode 0600, owned by root): it wins over the file, and the link is then
`https://NAME/?token=<that value>` (`mtk token` shows only the token file's).

**If the token was ever shown where others could read it** (a log, a screen shared in a call, a chat), treat it as spent. Make a new one:

```bash
openssl rand -hex 32                                   # a new token: copy it
sudoedit /etc/musictoolkit.env                         # MTK_TOKEN=<the new token>   (or, without MTK_TOKEN: sudo rm /var/lib/musictoolkit/server.token)
sudo systemctl restart musictoolkit                    # every device is signed out; open the new link on each
sudo journalctl --rotate && sudo journalctl --vacuum-time=1s   # forget the old token in the journal (this clears the older journal of the whole computer, not only this service's)
```

A monitor should ask `/healthz` (it needs no token); `/` answers `401` to a device that is not signed in, `HEAD` requests are answered like `GET`.

## Back up the database

The ratings, favorites, plays and playlists live only in `/var/lib/musictoolkit/data/library.db`, on the system disk. The music files can be copied over again from
anywhere; the database cannot. The server copies it by itself once a day: a whole copy, looked over before it is kept, into `/var/lib/musictoolkit/backups` and into every
folder of `backup_folders`. A copy on the system disk does not survive the system disk, so put one on the music drive, which is another device:

```bash
sudo install -d -o mtk -g music -m 2775 /srv/music/backups   # the server never makes this folder itself: a drive that is not mounted is not a place to make one
sudoedit /var/lib/musictoolkit/config.toml                    # [database] backup_folders = ["/srv/music/backups"]  (the example config has it)
sudo systemctl restart musictoolkit                           # a first copy is made a minute after the start
sudo -u mtk /opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml backup now        # a copy now: says where each copy went, and why a folder failed
```

A copy is the size of the database (96 MB for 100,000 songs and 300,000 plays), and each folder keeps the newest `backup_keep` (7) and touches nothing else in it. A folder that is
not there (the drive is not mounted) is skipped, said in the journal, and given the newest copy within the hour after it is back.

- **See them.** `mtk backup list`, or Settings, *Data*, in the app: each folder, how many copies, how big, and how long ago the newest was made. `mtk backup check FILE` says
  whether a copy is sound and what it holds: `…db: sound. 100,000 songs, 300,000 plays, 4 playlists, 812 favorites. Layout 16 (this app's is 16).`
- **A monitor.** `/healthz` has `"backups":"overdue"` (and `"status":"degraded"`) when any folder has had no copy newer than three times `backup_hours`, a folder that is not
  there included: that is a copy you asked for and are not getting.
- **Put one back** (the file was damaged, a change went wrong, the disk was replaced):

  ```bash
  sudo systemctl stop musictoolkit
  sudo -u mtk /opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml backup list
  sudo -u mtk /opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml backup restore /srv/music/backups/library-20261126-030000.db            # says what it would do, and changes nothing
  sudo -u mtk /opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml backup restore /srv/music/backups/library-20261126-030000.db --yes
  sudo systemctl start musictoolkit
  ```

  What the database held before is first kept as `library-before-restore-….db` in `/var/lib/musictoolkit/backups` (pruning never takes it away), so a restore can be undone by
  restoring that. A copy that is damaged, is not this app's database, or was made by a newer version of the app is refused, and nothing is changed. With a new system disk:
  install the server, copy the config over, and run the restore: it makes the database.
- **Away from the house too.** The Pi and its drive are in the same room, so now and then copy the newest file to another computer, for example from a Mac or a PC on the
  tailnet: `rsync -a you@musicpi.tail1234.ts.net:/srv/music/backups/ ~/musicpi-backups/` (the copies hold what you listened to, so they can be read by `mtk` and the group `music` only: your account on the Pi has to be in that group).

## A server that runs `mtk dashboard` (0.9.0 and earlier)

`mtk dashboard` is the desktop app's server: it listens on this computer only, makes the token it is given in `MTK_TOKEN`, and (up to 0.10.0) **printed the
link that signs in, with the token in it, every time it started**, so a service that ran it wrote the token into the journal. `mtk serve` never
prints it, and from 0.10.1 `dashboard` prints the link only when its output is a terminal. To move such a service over:

1. Update the program to the release (`git fetch --tags && git checkout v0.43.0` in the folder it was installed from, then `pip install --upgrade .` with the service's
   virtual environment).
2. In the unit file (`systemctl cat musictoolkit`), end the command with `serve` instead of `dashboard --port 4533`, keep `EnvironmentFile=` (the `MTK_TOKEN` in it is
   used as it is), and put in `config.toml` the address and the names the devices reach it by, written exactly:
   `[server]` `host = "127.0.0.1"`, `port = 4533`, `allowed_hosts = ["musicpi.tail1234.ts.net"]`.
3. `sudo systemctl daemon-reload && sudo systemctl restart musictoolkit`, and make a new token and clear the journal as above: the old token is in it.

## From outside the house: Tailscale

[Tailscale](https://tailscale.com) makes a private network between your devices (the free plan is for personal use). On the server:

```bash
curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up
sudo tailscale serve --bg 4533        # the syntax differs between versions: `tailscale serve --help`
```

Turn on *HTTPS certificates* and *MagicDNS* in the Tailscale admin page, add the machine's name to `allowed_hosts`, keep `host =
"127.0.0.1"`, and restart the service. The page is then `https://musicpi.<your tailnet>.ts.net`, with a real certificate (a browser
needs one to install the app on a phone's home screen). Tailscale publishes the machine's name, not anything it serves, in public
certificate logs. The cookie that keeps a device signed in is marked Secure when the proxy says (`X-Forwarded-Proto: https`) that the page came over https; check it
in the browser's developer tools if you care.

## Sign in with Tailscale (no token on any of your devices)

With `tailscale serve` in front of the server, Tailscale tells it which of your accounts each request came from, in the header `Tailscale-User-Login` (it deletes any
such header that a client sent, and writes none for a request from a tagged device or from Funnel). A server that is told to believe it signs that account in with
no token: your phone and your Mac open the app and it is simply there.

1. Have the HTTPS address working (the section above) and `host = "127.0.0.1"` in `[server]`, with the Tailscale name in `allowed_hosts`.
2. On a device of yours, open the server's `https://NAME.<your tailnet>.ts.net` address in a browser. The page that asks for the token now also says
   *Tailscale says this device belongs to you@example.com* and shows the line to add. (Without that page: the account is the one you sign in to Tailscale with.)
3. Add the line to the `[server]` section of `config.toml`, and restart the service:

   ```toml
   tailscale_logins = ["you@example.com"]
   ```
   ```bash
   sudo systemctl restart musictoolkit
   ```
4. Open the address again: no token is asked for. Settings, *How this device signs in*, says *Tailscale signs this device in as you@example.com*. Do the same on every
   device (nothing to type on them: each is in as soon as it is on your tailnet).

What to know:

- **Every listed account can do everything**, like the token. List your own accounts only. A person you *share* the Pi with in Tailscale is another account and is not signed
  in unless you list it (and is then signed in fully).
- **Taking an account off the list signs its devices out** on their next request, and so does changing the token (the devices that Tailscale still vouches for sign in again by
  themselves, with a new cookie). The cookie a device gets is made from the token and the account, not the token itself.
- **A tagged device** (a server of yours that has a Tailscale tag, not a person) carries no account: it signs in with the token. So does anything that reaches the server
  by another address than the `tailscale serve` one (its local name, its IP address): there Tailscale says nothing.
- **A page of another site cannot use it.** A browser says (`Sec-Fetch-Site`) whether the app's own page or another site's made a request, and only the app's own
  page, or you typing or tapping the address, is signed in. A browser too old to say (Safari before 16.4) is not signed in this way; it uses the token. A program that
  is not a browser (a phone app that speaks the Subsonic protocol, later) is signed in by the account.
- **The server must listen on this computer only** (`host = "127.0.0.1"`), because whatever can reach it directly could write the header and be anyone. For the same
  reason keep other people's programs and accounts off the Pi: anything on it that can open `127.0.0.1:4533` can say who it is.
- **Funnel is refused**: a request that came through `tailscale funnel` (the public internet) gets `403 this server is not available through Tailscale Funnel`, whatever it
  asks for. If you see that, Funnel is on for this port: turn it off (`sudo tailscale serve reset`, then `sudo tailscale serve --bg 4533` again).
- **Use `tailscale serve` as the proxy, and no other** in front of the app on this computer for this. A proxy that passes on every header a client sends (most do) would
  pass on a `Tailscale-User-Login` that the client wrote, and the client would be whoever it said. Tailscale deletes such headers; another proxy has to be told to.
- The log says how many accounts are signed in this way, never which.

## A Jam: passengers add songs from their own phones (0.19.0)

A Jam lets the people in the car add songs to the music from their own phones. They scan a code with the camera and a small page opens: no app to install, no Tailscale on
their phones, no account. **The music keeps playing on your phone**; the guests never receive audio, they only add songs and vote.

A guest's phone is not on your tailnet, so the page it opens has to be on the internet. The app does that with **Tailscale Funnel, for one small separate page, and only
while a Jam runs**. Everything else stays as it was: the app itself is still reachable only inside your tailnet (`tailscale serve`, port 443), and it refuses anything that
comes through Funnel.

**What is on the internet while a Jam runs:** a second, small web app of its own (`musictoolkit/jam/gateway.py`, about 280 lines) listening on `127.0.0.1:8765`, published by
Funnel at `https://<your server>.<your tailnet>.ts.net:8443/j/<code>`. It has no cookie and no sign-in of the main app, and no way into it. A guest can see what is playing
and what is next, search the library by title, artist and album (two letters at least, twenty results; no files, no audio, no covers), ask for a song (three waiting at once),
vote to skip and leave. It answers only to the server's own name, refuses bodies over 2 KB and every method but GET and POST, and limits how often a guest may ask (by the
guest's token: Tailscale does not document that the visitor's address reaches the app) and how many wrong codes are tried (30 a minute for everybody together: a code is eight
letters and digits, about 40 bits).

### Once, at home, with a terminal

1. **Tailscale with HTTPS certificates and MagicDNS** on the server, as above (the same you did for `tailscale serve`). Tailscale 1.38.3 or later.
2. **Let the app change Funnel**, which only the root user or Tailscale's "operator" may do:

   ```bash
   sudo tailscale set --operator=mtk
   ```

   (`mtk` is the user the service runs as in `musictoolkit.service`. Settings, Jam, says the exact line for the user the app runs as, with a button that copies it.)
3. **In the app (any device), Settings, Jam, press *Try it now*.** It brings the guests' page up, turns Funnel on, and takes both down again, and says what happened. The
   first time, Tailscale says that Funnel has to be approved for this server (and puts the `funnel` attribute in your policy): the app shows the link it was given; open it in
   any browser, approve, and press *Try it now* again. When it says *It works*, you are done: nothing about a Jam needs a terminal again.

### On the road

*Home, Jam, Start a Jam* (or *Jam* in the menu). Choose whether the guests' songs are added straight away or wait for your yes. The page shows a code, a picture to scan, and a
link to copy or share; the guests' songs go into the queue of your phone after the song that is playing (and after the guests' songs that are waiting), under their names.
*Take out* removes a guest; *End the Jam* lets every guest go and takes the page off the internet. A Jam that nobody ends is taken down after twelve hours, and so is one that is
running when the server stops (and if the server is stopped hard, the next start finds a small file, `jam-funnel.on`, beside `config.toml` and turns Funnel off).

What to know:

- **Keep the app open on the phone that plays**: it is the one that tells the Jam what is playing, every three seconds, and takes the guests' songs into its queue. The songs wait on
  the server if it is away for a while. Whether an iPhone keeps the page running while music plays with the screen off was not tried (see "Not verified" in `docs/ROADMAP.md`).
- **A skip needs most of the guests who are here** (a guest who asked in the last half minute); you can always skip. A skip the guests voted for is not held against the song.
- **Funnel is in beta** (Tailscale says so) and can listen on 443, 8443 and 10000 only. A name that is published for the first time may take a little while before every phone
  can find it; that was not measured here.
- **A Jam is in memory**: it does not survive a restart of the server.
- Settings are in `[jam]` of `config.toml` (`enabled`, `port`, `funnel_port`, `tailscale`, `hours`, `max_guests`, `max_waiting`); `config.example.toml` explains each.

## The DJ's voice (0.20.0)

With a voice, the DJ says a few words before one song in four, as a clip of its own in the queue, right before the song: *Up next: Glacier, by Aurora Vale. You played it 41 times in
2023 and not since March.* The sentence is built from what the DJ counted (the title and artist are read from the library, and the reason is the one shown under the song). The
sound is made on this computer by a program that you install once; nothing is sent anywhere. It is off until `speak_command` says which program, and each device then switches it on
in *Settings, DJ voice*.

**What it asks of a Raspberry Pi 5 with 8 GB.** The voice program runs only while a clip is being made (one at a time, at a low priority: `nice -n 10`), so it is a few seconds of one
core every few songs, and a few hundred megabytes while it runs. A small model is optional and is the heavy part: a 4-bit model of 1.5 billion parameters is about a gigabyte on
disk and one to two gigabytes in memory while its server runs, and a Pi's processor answers in seconds, not milliseconds; a model of 3 billion parameters or more is too slow to be
worth it here (it has to answer within `model_timeout`, or the DJ says its own sentence). These are sizes and expectations, not measurements made on a Pi 5: *Try it now* in
Settings says how long each part took on yours.

### 1. The voice program (Piper)

[Piper](https://github.com/OHF-Voice/piper1-gpl) turns text into speech on the processor, with no account (it is a separate program with its own license, GPL-3.0: the app only runs
it). The app gives it the sentence on its **standard input**, as one line, and the name of the WAV file it has to write. Do not install it under `/home` (the service cannot see
`/home`: `ProtectHome=yes`).

```bash
sudo mkdir -p /opt/piper && sudo chown $USER /opt/piper && cd /opt/piper
python3 -m venv venv && venv/bin/pip install piper-tts                       # the program
venv/bin/python -m piper.download_voices en_US-lessac-medium                  # a voice: two files, en_US-lessac-medium.onnx and .onnx.json, in this folder
echo 'Up next: a test.' | venv/bin/python -m piper -m /opt/piper/en_US-lessac-medium.onnx -f /tmp/test.wav    # reads the text on its input, writes the file
sudo chmod -R a+rX /opt/piper                                                 # the service's user has to be able to read it
```

(The flags are the ones in Piper's own command-line page: `-m` the voice, `-f` the file to write, `--length-scale` for slower or faster speech and `--volume` (1.0 is as it comes: a voice that
sounds louder than your songs can be given `--volume 0.7`; songs are levelled by ReplayGain, a clip is not). If `pip` has no build for your
Python on the Pi, the project's releases also have a program for a 64-bit Raspberry Pi 4, `piper_arm64.tar.gz`, which expects the text on its standard input in the same way; it
was not tried here.) Then, in `config.toml`:

```toml
[voice]
speak_command = "/opt/piper/venv/bin/python -m piper -m /opt/piper/en_US-lessac-medium.onnx -f {out}"
```

`{out}` is where the app says the file goes: it must be in the command (the server does not start without it). Restart the service, open *Settings, DJ voice*, press **Try it now**:
it makes a clip of a made-up song, plays it, and says how long the voice took for how long a clip. Then switch on *Let the DJ speak on this device*, and start the DJ from Home:
the words come before the fourth song it adds, then the eighth, and so on (`every`), a few seconds after they are added.

### 2. Optional: a small model that puts the facts in other words

Without a model the DJ says its own sentence, the same each time but for how it begins. A model on this computer can say the same facts differently. **Whatever it says is read before
anybody hears it**, and is thrown away, and the DJ's own sentence said, if it has a number that is not in the facts (in digits or in words), a name or a place that is not in them,
a character that is not a letter, a digit or ordinary punctuation, an address, if it does not say which song, or if it is too short or too long. A model that is not running, is slow or
answers nonsense costs nothing. What the check cannot do is tell a wrong use of right words (*this week* for *in 2023*): that is why the model is off unless you set it up.
*Try it now* shows the sentence that was said and, if the model's was thrown away, why.

[llama.cpp](https://github.com/ggml-org/llama.cpp)'s server answers the chat requests the app sends (`/v1/chat/completions`, and `/health` for the check in Settings). Build it, or
take a build of it for Linux ARM64, and get a model in its `.gguf` form that is small and has a chat template (an "instruct" model of 1.5 billion parameters or less, for example
Qwen2.5-1.5B-Instruct at 4 bits, from Hugging Face). Run it on this computer only, with a small context (the question is a few lines), as a service of its own so that it can be
stopped on its own:

```ini
# /etc/systemd/system/llama-server.service
[Unit]
Description=A small model for the DJ's words
After=network.target

[Service]
User=mtk
Group=mtk
Nice=10
MemoryMax=2500M
ExecStart=/opt/llama.cpp/build/bin/llama-server -m /opt/models/qwen2.5-1.5b-instruct-q4_k_m.gguf --host 127.0.0.1 --port 8081 -c 1024 -t 3 --no-webui
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```toml
[voice]
model_url = "http://127.0.0.1:8081/v1/chat/completions"
model_name = ""                 # the name the server expects: "" if it takes any (llama.cpp's does)
model_timeout = 20              # seconds it has before the DJ says its own sentence
```

The server needs a minute to read the model in; until then `/health` says 503 and Settings says *still loading the model*. Keep `-t` below the number of cores (this gives the music the
rest), and keep the address on `127.0.0.1`: the title, the artist and the reason go to whatever is at `model_url`, so point it at another computer only if you mean to.

### The settings (`[voice]`)

| Setting | Default | What it is |
|---|---|---|
| `speak_command` | `""` (no voice) | The program that makes the sound, and its arguments, written as in a shell (a path with spaces in quotes). It reads the sentence on its standard input and writes a WAV file to `{out}` |
| `model_url` | `""` (no model) | The chat address of a small model's server, `http://` or `https://` |
| `model_name` | `""` | The `model` the server expects in the request ("" if it takes any) |
| `model_timeout` | `20` | Seconds the model has, 1 to 120 |
| `speak_timeout` | `60` | Seconds the voice program has for a clip, 5 to 300 |
| `every` | `4` | A word before every this many of the songs the DJ adds, 1 to 50 |
| `cache_mb` | `64` | Room for the clips (`cache/voice` in the data folder; the oldest are thrown away), 1 to 2048 |

Nothing over HTTP can read or change them: `speak_command` names a program that is run. A wrong value stops `mtk serve` from starting and the message says which and how it should be.

What to know:

- **The switch is per device** (it is kept in that browser): the phone in the car can have the DJ speak and the computer not.
- **A clip that is not ready in time is not played**, and the music never waits for it. They are asked for as the songs are added, so they are ready long before their turn unless
  the voice or the model is very slow.
- **A clip is said only before the song it is about.** If that song was taken out, or the queue was shuffled or moved, the clip is passed over. *Previous* skips it, the count of songs in the
  queue does not include it, and it is not a listen (nothing goes into your history).
- **Songs put in the queue while the DJ speaks** (what a guest of a Jam asks for, or *Play next*) go after the song it is speaking of, never between the words and that song; and a Jam's
  guests are shown that song as the one that is playing for those seconds, not that nothing is.
- **A reload keeps the queue but not the words** (they were about a moment). The clips themselves stay in `cache/voice`, so a song that comes round again with the same reason is not made again.
- **Not verified:** a real Piper voice and a real model on a Pi 5 (the speeds above are what the stand-ins cannot say), and an iPhone playing a clip with the screen off (it is the same
  audio element and the same way of going on to the next item as for a song; whether *Try it now* starts playing by itself on an iPhone depends on its rules, and it has the usual play button).

## On the phone and on the Mac

The app is a web page that can be installed: it opens from an icon of its own, with no browser around it. It needs the `https` address above (a phone
gives a Home Screen app its own worker only over `https`; over plain `http` the page can still be put on the Home Screen, but it opens like a bookmark).

**iPhone or iPad**

1. Put the Tailscale app on the phone and sign in to the account the server is on. Leave it connected: it uses next to nothing when nothing is sent.
2. In Safari open `https://musicpi.<your tailnet>.ts.net`. If you did *Sign in with Tailscale*, it opens signed in. Otherwise the page asks for the token, once
   (`mtk token` shows it; copy it on a Mac or another iPhone and paste it, the clipboard is shared), or open the link
   `mtk token --url https://musicpi.<your tailnet>.ts.net` prints.
3. Press Share, then **Add to Home Screen**. From iOS 17 Safari copies the site's cookies to the new app, so it opens signed in; if it asks for the token anyway,
   paste it once more (the app keeps its cookies apart from Safari's). It then stays signed in for `login_days`. With *Sign in with Tailscale* the app signs
   itself in whenever it is opened (there is nothing to copy, and no `login_days` to run out).
4. Open **Music Kit** from the Home Screen.

What an iPhone does and does not do:

- The songs play with the screen locked. The lock screen shows the song, its cover and the buttons for play and pause, previous and next (an episode has skip back 15 seconds and
  forward 30 instead). The page plays through the plain audio element, not through Web Audio, which Safari stops when the screen locks.
- The volume is the phone's own buttons, and the equalizer, the loudness levelling (ReplayGain), the crossfade and the gapless join are not there: they are made of Web Audio. The
  next song is loaded when a song ends, so there is a short gap (a fraction of a second on a good connection).
- What cannot be promised from here: how long iOS lets a Home Screen app keep running with the screen locked. If the music stops between two songs after the phone has
  been locked for a long time, that is iOS stopping the page, and an iPhone app that speaks the Subsonic protocol (next section) is the way to be sure.
- The phone is away from the server, so everything is streamed: on mobile data a song is its whole file unless you choose a lower quality (Settings, *Streaming quality*, and
  *Songs at a lower bitrate* below).

**Mac.** Safari (macOS Sonoma or later): *File, Add to Dock*. Chrome and Edge: the menu, then *Install*. It opens in a window of its own and answers the media keys.
A Dock app is a browser of its own: Safari copies the site's cookies (not its storage) into it when it is added, and from then on the two are separate. If it asks for the token
the first time, paste it once. It then stays signed in for `login_days`, and also after it is quit and opened again: the cookie lasts that long, and the app keeps a key that signs
the device in again if the cookie is lost. The app's *Application URL* (the app's menu, *Settings*) should be the plain address, `https://musicpi.<your tailnet>.ts.net/`, not
the sign-in link.

## An app that speaks Subsonic (iPhone, iPad, Mac)

The server also answers the Subsonic / OpenSubsonic protocol at `/rest`, which a whole family of music apps speaks: on an iPhone, for example, Amperfy, play:Sub,
Substreamer and Narjo; on a Mac, Supersonic and Feishin. A native app is the sure way to have the music go on with the screen locked, and some bring CarPlay and
downloads for offline listening. **None of these apps has been tried against this server yet** (the tests use a client library of the protocol and the schemas of the
OpenSubsonic project): if one of them does not work, the app and what it says is what is wanted.

In the app's settings for a server:

| Box | What to write |
|---|---|
| Server address | `https://musicpi.<your tailnet>.ts.net` (the same address as for the web page: with `https`, with no port and nothing after the name). The phone needs Tailscale on |
| User name | Anything you like (`me`). The server has no users; it is shown as the name of the person who listens |
| Password | The token (`mtk token` shows it). Some apps have an *API key* box instead: the token goes there, and then the user name is left empty |
| Salted password, "legacy" or "token" authentication | Either works. Leave the app's own choice alone |

With *Sign in with Tailscale* (above), a phone that is on the tailnet is let in without the token: the app still wants something in the password box, and anything will do. A
wrong password is only counted when the server needs the password.

What an app can do: browse by artist, album, genre and year and by the lists (newest, most played, recently played, random, starred); search; play a song (the original file,
and seeking inside it); show covers (in the size it asks for) and lyrics (from the file, a `.lrc` beside it, or lrclib.net if you turned that on in Settings); star and
rate songs (a star is a favorite, in the web page as well); count a listen (it goes into the history, and to ListenBrainz if that is on, once even if the app sends it twice with the same time on it);
make, change and delete playlists (a smart playlist can be played, and not changed from an app); list the radio stations kept in the app; and ask for a scan.

What an app can ask for beyond that: a smaller file (its streaming-quality setting is sent as `maxBitRate`; see *Songs at a lower bitrate*).

What an app cannot: keep a play queue that follows you from one device to
another, bookmarks, podcasts, sharing; rate an album (a rating belongs to a song); read an artist's biography (there is none). A Subsonic player that is a web page of another site cannot use the server
(it answers no other site: that is what keeps a page you visit from using your library).

The ids an app shows are the server's own and mean nothing outside it.

## Songs at a lower bitrate (a phone on mobile data)

A FLAC is about 900 kbps, which is 400 MB an hour on mobile data. The server can send a song at a lower bitrate: it converts the file with **ffmpeg**, to MP3 (every player
there is plays MP3, an iPhone included).

```bash
sudo apt install ffmpeg                  # nothing is converted without it, and nothing breaks: the song is sent as it is stored
sudo systemctl restart musictoolkit      # (it looks for ffmpeg once, when it is first asked)
```

Settings (on the phone, *Streaming quality*) says whether the server found ffmpeg, and with what.

- **Where to choose.** In the web app: Settings, *Streaming quality*, on that device (kept by the device; it applies from the next song). In a Subsonic app: its setting for the
  streaming quality or bitrate (often one for Wi-Fi and one for mobile data), which it sends as `maxBitRate`; some also send `format=mp3`. Choose the highest you will not notice,
  128 or 160 kbps, or 64 on a slow connection.
- **What is converted.** A song is converted when it is more than 10% above what was asked for (a 128 kbps MP3 asked for at 128 is sent as it is), to the highest of 32, 48, 64,
  96, 128, 160, 192, 256 and 320 kbps that is not above the number asked for. It is MP3 at a constant bitrate, 44.1 kHz stereo, with no tags and no picture (the app has the
  tags). `format=raw`, `download` and a quality of "original" are always the file.
- **How long it takes.** ffmpeg is several times quicker than the song plays, so the first bytes go out at once and a song starts without waiting. The converted song is kept
  (`/var/lib/musictoolkit/cache/transcode`), and the next time, at that quality, it is a plain file. Safari asks for a part of the song before it plays anything and wants its length in the
  answer: for a song that is not kept yet the server holds that question until the song is whole (a few seconds), then answers it. On the PC this was built on, a
  four-minute FLAC is made in 3.9 seconds (the first bytes after a tenth of a second), 62 times quicker than it plays; a Raspberry Pi 5 is slower, and what it does there has
  not been measured.
- **What it costs.** At most `transcode_jobs` songs (2) are converted at once, at a low priority, and the cache is kept to `transcode_cache_mb` megabytes (2048) by taking away the
  songs that were played longest ago. A song is kept in memory while it is made (a song of an hour at 320 kbps is 144 MB).
- **When it cannot.** No ffmpeg, an ffmpeg without MP3, every place taken for more than five seconds, a file ffmpeg cannot read: the song is sent as it is stored, and the
  journal says `Song N is sent as it is`. A song that failed is not tried again for ten minutes, so a listener who was cut off in the middle of one and asks again is sent the file.

```toml
[server]
ffmpeg = ""                # the path of ffmpeg, or "" to find it
transcode_cache_mb = 2048  # how much room the converted songs may take
transcode_jobs = 2         # how many songs are converted at once (a Pi 5 has four cores)
```

To see it work from the Pi itself (the token is in `server.token`; the number is a song's number in the library):

```bash
curl -s -o /dev/null -w '%{http_code} %{content_type} %{size_download} bytes\n' -H "x-mtk-token: $(sudo cat /var/lib/musictoolkit/server.token)" 'http://127.0.0.1:4533/api/tracks/1/stream?kbps=64'
ls -lh /var/lib/musictoolkit/cache/transcode
```

## Move the library over from the Windows PC

1. Copy the music with its dates kept (the next scan then finds every song unchanged and reads no tags). The folder is wherever the Windows app has
   its library: often a folder of the user's own (`C:\Users\you\Music`), sometimes another drive (`D:\Music`); Settings, Music folders, shows it:
   `robocopy C:\Users\you\Music \\musicpi\music\library /E /COPY:DAT /DCOPY:DAT /R:2 /W:5 /MT:8`
2. Stop the Windows app, copy `%USERPROFILE%\.musictoolkit\data\library.db` to `/var/lib/musictoolkit/data/library.db` (owner `mtk`),
   and stop the service on the server.
3. Tell the database where the music is now (a dry run first; it only says what it would do):

   ```bash
   sudo -u mtk /opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml library reroot --from 'C:\Users\you\Music' --to /srv/music/library
   sudo -u mtk /opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml library reroot --from 'C:\Users\you\Music' --to /srv/music/library --apply --update-config
   ```

   `--from` has to be the folder as the database has it. Capitals and slashes do not matter, but the folder does: if no song is in it the command says so and prints
   `the database has its songs in: ...` with the folders that do hold them. Every song keeps its number, rating, plays and playlists; a copy of the database as it was is
   kept next to it.
4. Start the service. The first scan reports the songs as *Unchanged* when their size and time were kept; a song whose time was not is
   read again and keeps everything else.

## Add new music (zips from a store, ripped CDs, folders)

The program looks for music only inside the library folders it has been told about (Settings, Music folders; here `/srv/music/library`), and **Organize files** moves
only songs that it already knows, inside that folder. So new music goes **into the library folder**, in a folder of its own called `_new`, and is opened and tidied there.
Every step after the copying is a button in the app, on a phone too: *Library tools, Add music*.

1. **Put it on the drive without taking the drive out.** The drive is ext4 (see *Install*): Windows cannot read it and offers to *format* it, which erases it. Copy over the
   network instead, into `/srv/music/library/_new`. From Windows, through the share below (`\\musicpi\incoming` is that folder, and nothing else of the drive):
   `robocopy "D:\Incoming" \\musicpi\incoming /E /R:2 /W:5 /MT:8` (or let the browser save straight into the share: map it to a drive letter and set the browser's download folder to
   that; the half-finished file is made there, not on the PC, and Add music leaves it alone until it is whole). From any other computer: `scp -r "Album folder" you@musicpi:/srv/music/library/_new/` (your account has to be in the group
   `music`). From a Mac: Finder, Go, Connect to Server, `smb://musicpi/incoming`, and drag the zips in. From an iPhone or iPad: Files, the three dots, Connect to Server, the same address (away from home use the Pi's name on the tailnet), then copy or move the zips in; a Safari download can be saved there too (Settings, Safari, Downloads, Other). A gigabit cable moves about 100 MB/s (400 GB an hour), Wi-Fi 25 to 60. The app makes the folder (*Add music, Make the folder*: open to the group `music`, so that the share
   can write into it); by hand it is `sudo install -d -o mtk -g music -m 2775 /srv/music/library/_new`.
2. **In the app: *Library tools, Add music, Unpack*.** Every zip in `_new` is opened into a folder of its own, named after the zip, and the new songs are looked for. A zip is opened
   **whole or not at all**: if anything is wrong it is left where it was, with the reason, and what was written for it is taken away again; the other zips are done. What is
   refused: a name that points outside the folder (`../x`, `/etc/x`, `C:\x`), a password, a file that is damaged (each file's checksum is checked as it is copied), a zip with no song in it,
   more than 5,000 files, a file that was shrunk more than 200 times (a zip bomb), and one that would not fit on the drive (512 MB is kept free). What is left out: links, and everything
   that is not a song, a picture, a lyrics or cue file, a PDF or a text file: a store's zip holds no program, and one that does has it left out. Nothing is written over: a folder that is
   there already makes the new one `Name (2)`. Zips that are still being copied (`.part`, `.crdownload`, `.tmp`) are left alone, and the page notices a zip by itself once its copy is done. If the power goes in the middle of an unpacking, the folder it was writing carries a hidden mark (`.unpacking`) and is taken away the next time, with the zip still where it was (a zip is put in the trash only after its folder is whole).
   What becomes of a zip once all of it is unpacked is your choice: *Move it to the trash* (the first time), *Delete it*, or *Keep it in _unpacked*.
   **The trash of this server is on the drive**: a zip in it still takes its room, in `/srv/music/.Trash-<number>` until it is emptied. From 0.26.0 *Add music* says how much it holds (and `sudo du -sh /srv/music/.Trash-*` still does) and has **Empty the trash…**: type `delete` and what is in the trash of that drive is deleted for good (only that: the `files` and `info` inside a folder called `.Trash-<number>` at the top of the drive of a library folder; a link in it is removed, never followed; what this account may not remove is left and told).
   On a drive that is filling up choose *Delete it* once the first batch has been checked: a zip is deleted only after every song in it has been written and checked.
3. **Fix albums** (*Library tools*), when an album shows up as many (one per guest, one per disc, or one per song): *Look for albums to fix* shows, for each album, what would be written to which songs. Tick the ones that are right and **Write**: it is one batch, undone with one tap (the *Updated tags* message, or *Recent changes* on that page). It joins what the files say belongs together (the artist that most songs have, one spelling of the name, a disc in the name) and writes "Various Artists" for a compilation (songs of one folder that share an album and have no artist in common, most of them with a track number). Songs whose Album is empty or only their own title (a store's single, a download from a video site) are *suggested* an album from your Spotify listening history (import it first: *History, Import Spotify history*), unticked until you tick them. **From 0.37.0, where the history has nothing for a song, *Ask MusicBrainz about N songs* (on the same page, once the contact address is in Settings) asks, in the background and one song a second, which album each was first released on**: the first official album or EP it is on, with the number of the song on it, its disc (when it is not the first) and the year the album came out, as a suggestion that is unticked too (*Fix everything* has a step for the same, *Albums of songs that have none, from MusicBrainz*, which also starts unticked). The answers are kept, so that a song is not asked about twice. An album whose songs have the same disc and track number twice is left alone, and told. **From 0.38.0 a deluxe, expanded or anniversary edition is an album of its own** (a remaster, a mono or stereo mix or an explicit version is still part of the album it is a copy of), and a song that joins an album takes the year most of that album's songs have. **From 0.43.0 a title that starts with the number of the song itself** (`01 - Intro` on track 1, which a program that names files by number leaves in the tag) **is a kind of card of its own**: each song that changes is listed with its title before and after, the number is taken out (`Intro`) only when it is the number of that song (`99 Problems` and `7 Rings` stay), and it is written, like the rest, as one batch with its own Undo. It replaces a title that is there, so *Fix everything* only counts these songs and leaves them to this page. From 0.35.0 **Fix everything** (*Library tools*, the first card) does this and the other tag fixes in one go, in the order in which each helps the next (names from file names, missing tags, albums and artists, years, what each album holds): it looks first and says what each step would do, you tick the steps, and each step is one batch with its own Undo. It does not run Organize files (the next step), which moves files and so shows its own preview.
4. **Organize files** (*Library tools*) on the library folder. The preview shows only the new songs moving into your layout and the rest as unchanged; apply it as one batch (Undo is
   there). Lyrics and cover pictures go with the songs, and the album folders that are left empty are removed; `_new` itself stays, so the share and the next zips have their place.
5. **Check:** the number of songs and albums, and `df -h /srv/music` for the room that is left. A single drive is one copy of what you bought: keep a second one (another drive and
   `rsync -a /srv/music/library/ /path/to/second/drive/library/` now and then, or an online backup).

The share (once; standard Samba settings, not run on a Pi from here). Run the lines one at a time: a password prompt swallows lines that are pasted after it.

```bash
sudo apt install -y samba
sudo usermod -aG music "$USER" && sudo smbpasswd -a "$USER"
sudo install -d -o mtk -g music -m 2775 /srv/music/library/_new
printf '\n[music]\n   path = /srv/music\n   read only = no\n   valid users = @music\n   force group = music\n   create mask = 0664\n   directory mask = 2775\n\n[incoming]\n   path = /srv/music/library/_new\n   read only = no\n   valid users = @music\n   force group = music\n   create mask = 0664\n   directory mask = 2775\n' | sudo tee -a /etc/samba/smb.conf >/dev/null
sudo systemctl restart smbd
```

`music` is the whole drive (to look at the library, or to copy the Windows library over); `incoming` is only the folder that Add music looks at, so that a download cannot end up in the wrong place. Samba answers on every network the Pi is on. If the Pi is ever somewhere you do not trust, put `interfaces = lo eth0` and `bind interfaces only = yes` under `[global]`.

## When something is wrong

| You see | It means |
|---|---|
| `403 forbidden host` | The name in the address is not in `allowed_hosts`. Add it (exactly, without the port), restart |
| `403 this server is not available through Tailscale Funnel` | The request came through Funnel (the public internet). Turn Funnel off for this port: `sudo tailscale serve reset`, then `sudo tailscale serve --bg 4533` |
| `Cannot start the server: [server] tailscale_logins needs host = "127.0.0.1"` | The list is set and the server would listen on another address, where a program on the network could write the header and be anyone. Listen on this computer only and reach it through `tailscale serve`, or empty the list |
| The page asks for the token although the account is listed | Tailscale is not naming the account in this visit. Check: the address is the `https://....ts.net` one (not the local name or an IP); the device is not a tagged one; the page was not opened from a link on another site (open the address itself); the browser is not older than Safari 16.4; the service was restarted after the line was added. The page itself says *Tailscale says this device belongs to ...* when it sees an account, and nothing when it does not |
| The sign-in page says *Tailscale says this device belongs to X. This server does not sign in that account* | X is not on `tailscale_logins`. Add it exactly as shown (capitals do not matter), restart |
| `401 unauthorized`, or the page with the box for the token | The device is not signed in: open the link from `mtk token --url ...`, or paste the token (`mtk token`) into the box |
| "Too many wrong tokens. Try again in N seconds." (`429`) | Eight wrong tokens came in within a minute (a typo, a program with an old token). Wait; devices that are signed in are not affected |
| A page that says **Can't reach your music server**, with a *Try again* button | The phone or Mac got no answer from the server (the installed app shows this instead of the browser's own error). The page says how: *did not get an answer within 8 seconds* (nothing came back: a tunnel that is switched on but carries nothing, or a server that is off) or *could not even start a connection* (it failed at once: no network, or the name was not found). It looks again by itself every few seconds and opens the app when the server answers, and it says when the device last got through. If the server is well, see *The phone cannot reach the server, and the server is well* below |
| The app on the Home Screen asks for the token | Its cookies are not Safari's: before iOS 17 they are not copied when the app is added, and a cookie that was cleared is gone. Paste the token once; the app then stays signed in for `login_days` |
| A Jam says **The app is not allowed to change Tailscale's settings** | The user the service runs as is not Tailscale's operator. Run, once, `sudo tailscale set --operator=mtk` (Settings, Jam, shows the line for the right user) |
| A Jam says **Funnel has not been approved for this server yet**, with a link | Open the link in any browser and approve Funnel for this server (once), then start the Jam again |
| A Jam says **HTTPS is not turned on for this tailnet** | In Tailscale's admin console, DNS page: turn on MagicDNS and HTTPS certificates |
| A Jam says **Another program is using port 8765** | Set `port` under `[jam]` in `config.toml` to a free one (not the `[server]` port), restart |
| The Jam ended, but **Funnel could not be switched off** | Run `sudo tailscale funnel --https=8443 off`, and `tailscale funnel status` to see that nothing is published. If it still shows, `sudo tailscale serve reset` clears everything that is published (then `sudo tailscale serve --bg 4533` for the app again). The guests' page is closed in any case: what is left points at nothing |
| `Cannot start the server: [jam] port is ..., which is the port of the app itself` | `[jam] port` and `[server] port` are the same number: the guests' page needs a port of its own |
| A guest says *Can't reach the Jam* | The guest's phone is offline, the Jam has ended, or Funnel is not published (Settings, Jam, shows what the server knows; *Try it now* tries a whole round) |
| The Dock or Home Screen app asks for the token again after it was quit and opened | Its browser did not keep the cookie, or did not send it (WebKit has open reports of web apps starting without the cookies they were closed with). Since 0.14.1 the app keeps a key in that browser's storage and signs the device in again by itself; the page it shows says *Signing this device in with the key it saved...* for a moment. If it still asks, open *Why does it ask for the token?* on the page and read the line under *For a report*: `cookie=none` means no cookie came with the request, `cookie=refused` that one came and the token was changed since, `preload=yes` that the browser itself made the request for the page. The line is also in the server's log (`journalctl -u musictoolkit \| grep "Sign-in page shown"`), with no token in it |
| The sign-in page says *The key this device saved is no good any more* | The key ran out (90 days since the app was last opened) or the server's token was changed (that signs every device out). Type the token; the app then keeps a new key |
| A Subsonic app says *Wrong username or password* | The password is the token (`mtk token`), or the API key box is the token with the user name empty. Not the Tailscale login |
| A Subsonic app says *Too many wrong passwords. Try again in N seconds.* | Eight wrong ones came in within a minute (an app trying an old token again and again). The same limit as for the web page's sign-in. Wait, then fix the app's password |
| A Subsonic app says *Server must upgrade* or *Client must upgrade* | The app speaks a version of the protocol that is not 1.x, or newer than 1.16. Tell me which app it is |
| A Subsonic app shows no covers or no artists | Covers come from the pictures in the files and from `cover.jpg`/`folder.jpg` beside them; run a scan (Settings, *Scan for new music*, or the app's own *scan* button) so the library knows the files. A file that is only tags is left out of every list |
| A song with a **No audio** mark | The file is only tags (an MP3 with no audio frames, or an empty file): nothing to play. It is left out of queues, mixes and what is copied to a device. Filter on "Has tags but no audio" to list them; the scan counts them apart from errors |
| `Could not read the audio in ...` in the log | The file has more than tags but its audio could not be read (damage). One line, no traceback; the song stays in the library |
| `Cannot start the server: it would listen on 0.0.0.0 ... allowed_hosts is empty` | Listening beyond this computer needs the names; see Configure |
| Settings, DJ voice says **The voice program was not found: ...** | The path in `speak_command` is wrong, or the service cannot see it (it is under `/home`, which the service cannot read, or its folder is not readable by `mtk`). Give the whole path and put the program under `/opt` |
| ... **The voice program failed: ...** | The first line the program wrote to its error output. Run the same command as the service's user to see all of it: `echo 'Up next: a test.' \| sudo -u mtk /opt/piper/venv/bin/python -m piper -m /opt/piper/en_US-lessac-medium.onnx -f /tmp/test.wav` |
| ... **The voice program did not write a WAV file with speech in it** | The program ran and wrote nothing to `{out}`, or wrote something that is not a WAV file. `{out}` has to be where the program takes the name of the file to write (Piper: `-f {out}`) |
| ... **The voice program took more than N seconds** | It is slower than `speak_timeout` (a first run reads the voice in). Raise `speak_timeout`, or take a voice of a lower size (`low`) |
| ... **The small model did not answer** | `llama-server` is not running (`systemctl status llama-server`), or the address in `model_url` is wrong. Empty `model_url` to go without it |
| ... **still loading the model (503)** | The model's server is reading the model in (a minute or so on a Pi). Look again |
| *Try it now* says **the model's answer was not used: ...** | The check threw the model's sentence away for the reason given, and the DJ said its own. A small model does this now and then; if it does it every time, try another model, or empty `model_url` |
| The DJ says nothing | Check, in order: *Settings, DJ voice* shows the program as installed and *Let the DJ speak on this device* is on; the DJ is on; the words come before every `every`th song it adds, so after the fourth (and the first ones take a few seconds to be made); `journalctl -u musictoolkit \| grep "DJ's voice"` says why a clip could not be made |
| `Cannot start the server: [voice] ...` | The setting is of the wrong kind; the message says which and how it should be written (a `speak_command` without `{out}`, a `model_url` that does not start with `http://`, a number out of range) |
| Settings says *This server cannot convert songs* | No ffmpeg (`sudo apt install ffmpeg`, then restart the service), or an ffmpeg without the MP3 encoder (`ffmpeg -encoders \| grep mp3lame` finds nothing: install the one of the system, not a static build without it), or `ffmpeg` in `config.toml` names a file that is not there. Songs are sent as they are stored meanwhile |
| A quality is chosen and the songs are still big | The song is within 10% of it already, or the phone is Wi-Fi at "original", or Settings says the server cannot convert. `journalctl -u musictoolkit \| grep "sent as it is"` says why a song was not converted |
| A song at a low quality takes several seconds to start | The first time: it is being made (Safari waits for the whole song; other browsers and apps start at once). The second time it is a file. A Pi that is busy with a scan is slower: `transcode_jobs = 1` |
| Settings, Diagnostics says **Power supply: could not be asked: ... Permission denied** | The account the service runs as may not open the Pi's firmware, which is how the program asks about power. Run, once, `sudo usermod -aG video mtk` and `sudo systemctl restart musictoolkit` |
| Settings, Diagnostics says **Power supply: under-voltage**, now or since it started | The Pi does not get enough power: use the official supply (5 V, 5 A for a Pi 5) and a short cable. A drive on a weak supply can disconnect, and a disconnected ext4 drive is often put back **read-only** |
| Settings, Diagnostics says **mounted read-only** | The drive hit an error and the system fell back to read-only: nothing can be written to it, not new music and not the copies of the database. Look at its cable and power, `dmesg \| tail -n 40` for the error, then restart the server (and `sudo fsck` the drive, unmounted, if it happens again) |
| Settings, Diagnostics says **the trash holds N GB** | Zips and other files that the app put in the trash are still on the drive, and take their room until it is emptied: `sudo du -sh /srv/music/.Trash-*` shows it, and `sudo apt install trash-cli` once, then `sudo -H -u mtk trash-empty`, empties the trash of that account on every drive. *Add music* can delete a zip instead of trashing it |
| `/healthz` says `degraded`; "The library's drive is not available right now" | The music drive is not mounted. Songs are not forgotten: they play again when it is back |
| A scan reports `1 folder(s) not found` | The same thing; the scan skips a folder that is not there or is empty while the library has songs in it |
| `/healthz` says `"backups":"overdue"` and `degraded` | A folder has had no new copy of the database for three times `backup_hours`. `journalctl -u musictoolkit \| grep "Copy of the database"` says why for each folder, and Settings, *Data*, marks it. `the folder is not there (is the drive connected?)`: the drive is not mounted, or the name in `backup_folders` is wrong, or the folder was never made (see *Back up the database*). `Permission denied`: `mtk` cannot write there (group `music`, mode `2775`). `No space left on device`: the disk is full |
| `Cannot start the server: [database] backup_keep must be a whole number, 1 or more.` (or `backup_hours`, `backup_folders`) | The setting is of the wrong kind; the message says which and how it should be written. The server does not start rather than go without the copies you asked for |
| Settings says **This server cannot update itself yet** | The updater is not on this server. Install it once: *Update from the app*, the block under *Once* |
| **Waiting for the updater to start** for more than half a minute, with *Take the request back* | systemd did not start the updater. `systemctl status musictoolkit-update.path` should say `active (waiting)`; if it does not, `sudo systemctl enable --now musictoolkit-update.path`. The request is the file `/var/lib/musictoolkit/update-request`, in the data folder that `mtk` writes in |
| **The update did not happen** | One of steps 1 to 6 failed, the line says which, and the server runs as it did. *Version X is already installed*, or *is newer than*: the request was for the version it has or an older one. *Could not be downloaded from GitHub*: no connection, or no such release. *What version X needs could not be got*: a package could not be downloaded (the last lines of what pip said are shown). *Not enough room on the disk*: it says how much. *The server would not stop*, or *The database could not be copied* (for a folder in `backup_folders` that is not there, the drive is not connected): the server was started again |
| **The update did not work, and the old version was put back** | The new version was installed and did not load, did not start or did not answer as itself within two minutes. The lines say why (what the server wrote last), and the database is the one from before the update. Look at `journalctl -u musictoolkit` and `journalctl -u musictoolkit-update` |
| **The update failed, and the server may not be running**, or **The updater has said nothing for a long time** | The updater could not finish, or could not put things back, or was stopped in the middle. *If an update stopped in the middle*, above, puts the server back by hand |
| An update says `cd: custom-music-application: No such file or directory` and then `ERROR: Directory '.' is not installable` | The commands ran in a folder that has no clone of the program (it was cloned somewhere else, or deleted: it is only needed to update). Nothing was changed, and the service was started again (the old version is running). Use the block under *Update*: it clones the release into `~/custom-music-application` when it is not there, and stops before the service is stopped if a step fails |

### The phone cannot reach the server, and the server is well

Look before you switch anything off and on again: that erases what there is to see. Three read-only commands on the Pi say which side it is:

```bash
curl -s http://127.0.0.1:4533/healthz     # {"status":"ok","version":...}: the program is answering
sudo tailscale serve status               # https://NAME.ts.net (tailnet only), |-- / proxy http://127.0.0.1:4533: the address the phone uses is published
tailscale ping -c 3 NAME-OF-THE-PHONE     # "pong from ...": the Pi can reach the phone; timeouts: the phone's tunnel carries nothing
```

- **The first two are well and the ping times out:** the phone says *Connected* and carries nothing (iOS can leave the VPN in that state). On the phone, switch Tailscale off and on in its app **and** in Settings, General, VPN & Device Management, VPN; if that is not enough, restart the phone. Run the ping again: `pong` means it is back, and the page opens the app by itself.
- **To tell the phone's tunnel from its lookup of the name,** open `https://100.x.y.z/` (the Pi's Tailscale address, which the Tailscale app shows) in Safari. No worker stands in front of that address, so Safari answers for itself. A certificate or secure-connection error within a few seconds means the tunnel reaches the Pi, and the name is what fails (in the Tailscale app, *Use Tailscale DNS settings* on). A page that keeps loading for half a minute means the tunnel does not.
- **A Jam changes how it looks, not what is wrong.** While a Jam runs, Funnel makes the Pi's name public: Tailscale [sets up public DNS records for it](https://tailscale.com/blog/introducing-tailscale-funnel). A device that is not really on the tailnet then reaches Funnel's relay instead of failing at once. The Pi's log shows it: `journalctl -u tailscaled | grep handleIngress` says `got ingress conn for unconfigured "NAME.ts.net:443"; rejecting` (port 443 is the app's, and only the Jam's own port is published). That is a sign that the connection did not go through the tailnet, not a fault of the app.

## Update from the app (0.23.0)

From 0.23.0 the app can update the server it runs on: **Settings, Update this server** says when a newer version is out (it asks GitHub for this project's latest release, at most once an hour, and sends nothing but a plain name for itself), and one button installs it, from a phone too.

The app cannot do that itself. It runs as `mtk`, which may write its data and the music and nothing else of the computer, and a button that could do more would be a way in. So the app only **asks**: it writes the number of the release, one line such as `v0.26.0`, to `/var/lib/musictoolkit/update-request`. systemd watches that file (`musictoolkit-update.path`) and starts `musictoolkit-update`, a Python program that uses nothing but Python's own library and runs as root. It does the update and reports in `/run/musictoolkit-update/status.json`, in a folder that only root can write in. It takes nothing from the request but a release name (`vNN.NN.NN`) that is **newer** than the installed version; the address it downloads from is fixed in the program (this project's page on GitHub); and it throws away a request that is more than ten minutes old or is not a small ordinary file. Whoever can sign in to the app can ask for an update, and cannot make it do anything else.

### Once: put the updater on the server

This is the last update that needs a terminal. The server has to be on 0.23.0 or newer (if it is not, update it with the block under *Update* below, to `v0.43.0`, first). The block is also shown in Settings, Update this server, on a server that does not have the updater yet:

```bash
cd ~/custom-music-application 2>/dev/null || { cd ~ && git clone https://github.com/CBlasingameLLC/custom-music-application.git && cd custom-music-application; }
git fetch --tags && git checkout v0.43.0
sudo install -m 0755 packaging/linux/musictoolkit-update /usr/local/sbin/musictoolkit-update
sudo install -m 0644 packaging/linux/musictoolkit-update.service packaging/linux/musictoolkit-update.path /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now musictoolkit-update.path
```

Check it with `systemctl status musictoolkit-update.path` (it says `active (waiting)`). Every update that works afterwards refreshes these three files from the release it installs, so a fix to the updater arrives with the next update. It needs room for the program twice, about 1.2 GB free on the disk of `/opt/musictoolkit` (the program is about 210 MB), and it tells how much is needed and how much there is when there is not enough.

### What it does

1. **Checks** the request, which version is installed (a request for the same or an older one is refused), and that the disk has room.
2. **Downloads** the release from GitHub (`git clone --depth 1 --branch vX.Y.Z`) and checks that the program in it says it is that version.
3. **Gets what it needs**: the program and every package it uses are downloaded and built (`pip wheel`), and not installed.
4. **Copies the program**: `/opt/musictoolkit/venv` to `venv.previous`.

Steps 1 to 4 happen while the music goes on playing. A connection that is not there, a release that does not exist, a package that cannot be had and a full disk all end here, **with nothing changed**, and Settings says which.

5. **Stops the server** (the music stops here).
6. **Copies the database** (`mtk backup now`, as `mtk`, now that nothing writes to it). No copy, no update: the server is started again.
7. **Installs** the new version from what step 3 got, without the network, and has the account the server runs as load it once (a package that is missing, or a file it cannot read, is found here and not after the start).
8. **Starts the server and waits** (up to two minutes) for `/healthz` to say that it is the new version, and to go on saying so for five seconds.

The music is silent from step 5 to step 8, about a minute (the install is most of it; a slow card takes longer). **A step from 7 on that fails puts everything back**: `venv.previous` takes the place of the program, the copy of the database made in step 6 is put back (the new version may have changed the layout of the database, which an old version does not know), and the old version is started. Settings then says what went wrong, with the last lines of what the program or the server said. A database that could not be put back is told, with where the copy is.

The page asks for the version it was showing, and only that one is installed: a release that came out in the meantime is shown first. It refuses while a job of the app is running (a scan, an unpacking, a conversion) or a Jam is on, and says which, because an update would cut either off.

### From a terminal, with the same safety

```bash
echo v0.43.0 | sudo -u mtk tee /var/lib/musictoolkit/update-request >/dev/null
journalctl -u musictoolkit-update -f          # what it is doing, step by step
cat /run/musictoolkit-update/status.json      # what Settings shows
```

### What it does not do

It changes the program and, when an update fails, puts the database back. It does not change the service's own unit (`musictoolkit.service`), `config.toml`, the music or Tailscale: a release that needs a change to any of them says so here, under its version. It does not know what the new version does: a version that starts and answers as itself is an update that worked.

### If an update stopped in the middle (the power went)

The updater leaves `/opt/musictoolkit/venv.previous` for as long as an update is in the middle, and takes it away when the update has ended either way. If it is there and the server does not start, that is what the server ran before:

```bash
sudo systemctl stop musictoolkit
ls /opt/musictoolkit                                        # venv, and venv.previous (and venv.failed, the new program as it was left)
sudo rm -rf /opt/musictoolkit/venv && sudo mv /opt/musictoolkit/venv.previous /opt/musictoolkit/venv
sudo -u mtk /opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml backup list     # the newest copy is the one made just before
sudo -u mtk /opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml backup restore /var/lib/musictoolkit/backups/library-YYYYmmdd-HHMMSS.db --yes
sudo systemctl start musictoolkit
```

The last two lines are for when the new version had started and changed the database; without `venv.previous`, the program is as it was, and it is the service that has to be started.

## Update

From 0.23.0 on, *Update from the app* above does this from Settings, and puts the old version back if the new one does not work. This block is for the first update to 0.23.0, and for a server that does not have the updater.

The database is brought up to date by the new version when it starts, so the block begins with a copy of it (the copy is made whole, and checked). Each step after that waits
for the one before it: a step that fails (no copy, no folder, no network, a version that does not exist) ends the block **before the service is stopped**, and the service is
started again whatever happens to the install. `vX.Y.Z` is the version you want (`v0.43.0`).

```bash
sudo -u mtk /opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml backup now \
  && { cd ~/custom-music-application 2>/dev/null || { cd ~ && git clone --depth 1 --branch vX.Y.Z https://github.com/CBlasingameLLC/custom-music-application.git && cd custom-music-application; }; } \
  && git fetch --tags && git checkout vX.Y.Z \
  && sudo systemctl stop musictoolkit \
  && sudo /opt/musictoolkit/venv/bin/pip install --upgrade . ; sudo systemctl start musictoolkit
for i in $(seq 10); do curl -sf http://127.0.0.1:4533/healthz && break; sleep 2; done      # "version" is the one you asked for
```

The last line waits up to 20 seconds for the service to answer. If it prints nothing, `journalctl -u musictoolkit -n 30 --no-pager` says why.

The folder is only needed to update (the program itself is in `/opt/musictoolkit/venv`). If it is not in your home folder (it was cloned somewhere else, or deleted), the block
clones the release again into `~/custom-music-application`; keep that folder for the next update.
