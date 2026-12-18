# Music Toolkit

A local-first music player and library manager for Windows. It plays your own
files (MP3, FLAC, M4A, Ogg, Opus, WAV), organizes them, learns your taste from
your listening, and suggests new music, with no account, no subscription and no
cloud. The long-term goal is to replace a streaming subscription with a library
you own.

Desktop app = Electron window + a Python (FastAPI) backend bound to
`127.0.0.1`. Everything lives under `~/.musictoolkit/`.

## Install (Windows)

Download `MusicToolkit-Setup-<version>.exe` from the
[latest release](https://github.com/CBlasingameLLC/custom-music-application/releases/latest)
and run it. No Python, Node or build tools needed. The installer is unsigned, so
SmartScreen shows "unrecognized publisher" once; that is expected.

First launch: **Add music folder**, pick your library, done. The app re-scans your
folders each time it starts.

From 0.3.0 on the app **updates itself**: it checks this project's GitHub releases
shortly after it starts and every few hours, downloads a newer version in the
background, and installs it when you close the app (or right away from
Settings, Updates, "Restart and install"). Switch it off in the same card.
Installs of 0.2.0 or older have no updater: install 0.3.0 once by hand.

## What it does (v0.52.0)

| Area | Features |
|---|---|
| **Playback** | In-app player: queue (drag to reorder, play next, save as playlist), shuffle (a Shuffle button, or Play while shuffle is on, opens with any song that can be played, not always the first of the list; a song you press still opens its list), repeat all/one, seek, volume, ReplayGain loudness leveling, gapless playback and crossfade (up to 12 s), 10-band equalizer with presets, sleep timer, resume where you left off, keyboard media keys (desktop app) |
| **Mini player** | A small window of its own for what is playing (the button beside the queue's, or `P`): the picture, title and artist, a heart, the place in the song (drag it to seek), previous, play or pause, next, shuffle, repeat and the volume. **Drag its edges to make it any size and it changes shape to fit**: from 72 px high a single line (the picture, what plays, play and next), then a bar with the place in the song (and the volume beside the buttons from 480 px wide), and from 230 px high a card with a large picture above the buttons (and the volume from 420 px high). In the desktop app it is a second window without a frame that **stays on top of the other windows** (the pin in it turns that off) and is remembered with its place and size; it is in the tray's menu too. **In Chrome and Edge** (on a computer, at an https address or this computer's own) it is a **picture-in-picture window**: it stays on top of the other windows and has **no address bar**, only the browser's own thin strip with the way back to the app's tab and close, so the player has no buttons of its own for those and its bar uses the whole width. A web page cannot take that strip away; the desktop app's window has none at all. In any other browser (Firefox, Safari) it is a pop-up window, which the browser places and sizes. It plays nothing itself: the main window plays, tells it what is playing a few times a second and does what it asks, and it says so when that window is gone. It follows the theme and accent chosen in the app |
| **Browse** | Home shelves, Songs (virtualized; timed against a synthetic library of 100,000 songs and 300,000 plays with `scripts/perf_synthetic.py`: Home, Songs, Albums, Artists, mixes and radio answer in under half a second), Albums, Artists, Favorites, Recently played, instant search. **An artist's page** ends with **Fans also like** (from 0.42.0): the artists whose songs you played in the same sittings as this artist's, and the artists that are of the same kind of music, each card saying why |
| **Filters** | Genre, rating, year, favorites, never played, recently added, plus a rule builder (any/all of: text, number, date and yes/no fields). Save any filter as a **smart playlist** |
| **Playlists** | Manual and smart playlists, drag-to-reorder, import / export `.m3u8`. **Recommended** (from 0.42.0), below the songs of a playlist you made: songs that go with it and are not in it, found the way a song radio finds them for each of the six songs of the playlist you care for most (the ones you starred, then the ones you play most), added up, with no more than a third of the list by one artist; each has a button that adds it to the playlist. The list is **new every day and the same all day**, and *Show others* asks for another. A smart playlist fills itself and has none. **Smart Shuffle** (from 0.46.0, beside *Shuffle* on a playlist you made): the playlist in a new order each time with **one recommended song after every three of its own** (the best of the list above first), each marked in the queue and on Now Playing, where **Add to playlist** keeps it |
| **Library** | Star ratings, favorites, song details, cover art (embedded or `cover.jpg`/`folder.jpg`), lyrics (embedded, a `.lrc` file beside the song, or, if you turn it on, lrclib.net; synced highlighting), folders added from Settings |
| **Stats** | Your listening in numbers: hours listened, plays, artists, songs, longest streak, and your most played artist, song, busiest day and hour. Charts of plays by month, by hour and by weekday, a grid of every day for up to a year, and top artists, songs, albums and genres, for the last 30 days, the last 12 months, any year, or all time. Every chart has a table version, and every mark answers the pointer and the arrow keys. The first look at years of history takes a few seconds (300,000 plays: about four); the answer is then kept until the history changes. **Year in review** (from a year on Stats, and on Home in December and January): the year in a few big facts (listening time and how it compares with the year before, the top artist and their share of your plays, the top five artists and songs, the top genre, the biggest month, the favourite day and hour, the longest streak, the artists new to you, the first song of the year), with the year's top songs to play or keep as the playlist *Your Top Songs YYYY* (the 50 most played that are in your library) |
| **Mixes** | A "Made for you" shelf on Home, new every day: On repeat, Rediscover, On this day, New in your library, Never played, Your favorites, and **mixes of one kind of music and of one decade**. Those two are **strict**: a song is in the *Rock Mix* only when it is known to be rock (its own genre, in any of the dozens of names for it (*Hard Rock*, *Alternative Rock*, *Indie*); or what most of its artist's songs are; or what MusicBrainz says of the artist), and in *The 1990s* only when the year it came out is known and is in them (1970, which only means that a program did not know the date, and the year of a collection such as *Greatest Hits*, are not years; when MusicBrainz knows the year a song first came out, that is the one used for a reissue). A song that is not known is left out, never put in by luck, and the page of a mix says how many of its songs are known in which way. Each of them is **a new draw every day** (the same all day), leaves the songs of the day before until the others are used up, holds at most two thirds of a kind that has few songs (so that tomorrow's is not the same songs in another order), holds no more than a few songs of one artist, never plays an artist twice in a row, and likes your favorites and what you have played; and a few of the kinds and decades are on the shelf each day (the bigger ones more often), the rest under **More mixes**. Open one to play it, shuffle it or save it as a playlist; the play button on a card plays the mixes that are only the day's draw (Never played, Your favorites, kinds and decades) shuffled, so that they do not open with the same song all day, and the ones with an order of their own (On repeat, On this day, New in your library) in it. **Start radio** (a song's menu, or the player bar) queues songs that go with it: when the kind of music of the song is known only songs of that kind, by the same artist or from the same sitting of your history, nearest in time first. **This Is <artist>** (from 0.42.0; a button on the page of any artist with five different songs or more): the songs of that artist that you care for most, in that order (the ones you starred, then the most played, then the best rated; what is still level changes with the day), **each song once** (a song that is on an album, on a compilation and live, or as a remaster, is one song), at most 50, with a line that says how it was made. From 0.46.0 **Home has a *This Is* shelf** (and the Mixes page a section) with one for each of the eight artists you play most (then the ones whose songs you starred most) that have five different songs or more. **Daylist** (from 0.48.0), first on the shelf: what you play at this part of the day on your clock (morning from 5, afternoon from 12, evening from 17, night from 21) in the last 120 days, the most played first, a play on the same day of the week counting three times; it is named after the moment (*Daylist: Friday evening*) and changes with it |
| **DJ** | An endless queue from what you play, started from Home (or switched on above any queue). It plays in **sets** of three to five songs that belong together for a reason it counted (an album in the artist's own order, more of one artist, a genre, a decade, what you played within twenty minutes of what is playing, songs you played in one year and not since, what you added lately), then another set for another reason, and never two sets of one kind in a row. Each song says which set it is in and why ("From the album “Atom” (2 of 4): You played it 41 times in 2024 and not since March", "Added 3 days ago and not played yet"). A slider, Familiar, Mixed or New to you, sets how many songs are ones you play a lot, ones you have not played for 180 days or more, and ones you have never played, and which kinds of set it leans to; a song you skip is passed over. It uses no account and no model, only your history (Settings, DJ switches the sets off, for one song at a time). On a server with a voice set up (a program that turns a sentence into sound: Piper, for example) it also says a few words before one song in four, made of what it counted (the title, the artist and the reason). See below |
| **Jam** | Passengers add songs to the music from their own phones. On a server (Raspberry Pi), tap *Jam* on Home: a code, a picture to scan and a link appear. A guest opens the page with no app, no account and no Tailscale, looks a song up by title, artist or album, asks for it, and votes to skip. The songs go into the queue of the phone that plays, after the song that is playing and under the guest's name; you can say yes first, take a guest out, and end it. Tailscale Funnel publishes one small page of its own, only while a Jam runs, and the app turns it on and off by itself (one line to run once, at home). See below |
| **Remote** | Every screen with the app open, signed in to the same server, is a *speaker* the others can see and control, like a remote: on your phone, open **Remote** (under Listen) and choose a screen to see what it plays, with Play/Pause, Previous, Next, a place in the song, volume, shuffle and repeat, and what is up next. **Play it on this device** takes the music over from where it is (and pauses it there); **Move this device's music there** does the opposite. Each screen is named in Settings, *Remote*, and can be set to show what it plays without taking orders. A button acts within about a second while Remote is open. **The Windows app** keeps its own server on the computer, which a phone cannot reach: in its Settings, *Remote*, *Also be a speaker on another server*, give the Pi's address and the Pi's token (the one its sign-in link carries) and it shows up on the Pi as a screen too, so the phone works it from there. Settings says whether it is connected, and why not when it is not (no answer, a wrong token, a Pi too old for the remote) |
| **History** | Every listen is logged locally, with top-artist stats. **Import your Spotify history** (the extended streaming history ZIP; a phone or any browser sends the file to the server, so no terminal and no path is needed) to start with years of data, and the **account data** ZIP for the albums you saved, the songs you liked and the artists you follow; optionally send the plays to ListenBrainz |
| **Discover** | **What to get** works out, from what you play, the albums that would bring the most of your listening into your library: each album's gain is the plays of the songs you do not have yet, taken one album after another with what the ones before it brought in already counted, so you see how much of what you play you would have after the top 10, 25 or 100 albums. Songs you liked and albums you saved count for more, you can set an album aside (*I have this*, *Not interested*), and the list can be copied as text or saved as a spreadsheet (names and counts, nothing about you). **New releases** by artists you play (the release radar: albums, EPs and singles from the last two months or announced for the next six weeks, from ListenBrainz or MusicBrainz), and new-music suggestions from ListenBrainz / Last.fm, minus what you own. A wishlist, plus links to listen or buy. It never downloads music |
| **Radio** | Live internet radio through the app: your favorite stations, recently played ones, **Browse** the free Radio Browser directory (search by name, kind of music or country; sort by listeners, votes, name or sound quality) and **Add by address** (a stream, or the playlist file a station publishes). The song a station says is on shows in the player bar, the window title, the tray and the media-key overlay. A stream that drops is joined again; a station that cannot be played says why. Nothing is recorded or downloaded. See below |
| **Podcasts** | Find shows in Apple's free podcast directory or follow any RSS feed. New episodes are looked for by themselves about every six hours (switch it off in Settings) or with a button, and **New episodes** lists what you have not heard. **Continue listening** (the top of Podcasts, and Home) offers the episode you were in the middle of, with what is left, and the next new episode of each show you keep up with; a show's page says **Resume** and can list its episodes oldest first. Episodes start a few seconds before where you stopped, skip back 15 s and forward 30 s, play at 0.75 to 2 times speed, and count as heard near the end. See below |
| **Devices** | Copy music to a Walkman, phone, SD card or USB stick, whether it shows up as a drive or not (phones and players in MTP mode, experimental): choose what goes on it, preview, copy only what changed. See below |
| **Discs** | **Rip an audio CD** into the library as FLAC (exactly what is on the disc) or MP3 (320, 256, 192 or 128 kbps): the album is found on MusicBrainz from the disc itself, every song is read twice and compared, and it lands in your library with names, tags, cover and a history you can undo. **Burn** songs onto a music CD (with no gap between the songs if you like, and M4A, AAC and WMA songs too), a data disc (CD, DVD or Blu-ray) or into an ISO file, and erase a rewritable disc. Both are experimental until they have met your drive. See below |
| **Convert** | Make copies of songs in another format, for a car, a phone or a player that wants one: **MP3** (320, 256, 192 or 128 kbps), **Ogg Vorbis**, **Opus**, **FLAC** or **WAV**. Choose the music as for a device (the whole library, favorites, a playlist, a genre, a rating, recently added), preview what happens to every song, and the copies go to a folder of your own, never into the library. Tags and cover come along, a song that is already in the format is copied as it is, and a whole batch can be undone. See below |
| **Accounts** | ListenBrainz, Last.fm and MusicBrainz, each with a **Test connection** button. Plays from the app are sent to ListenBrainz in the background when you turn that on |
| **Diagnostics** | Settings, Diagnostics checks the library, folders, drives, accounts and media keys and writes a report to copy when something does not work (never includes tokens or keys). On a server it also says what the computer says of itself, so that a phone can look where a terminal was needed: a Raspberry Pi's model, how long it has been up, its load, memory and temperature, whether it gets the power it needs (under-voltage and throttling, now and since it started), the file system of each music drive (and whether it has fallen back to read-only), what the trash on that drive holds (it takes room until it is emptied), and whether Tailscale is running and online, with what it warns of |
| **Backups** | The ratings, favorites, play history and playlists live only in the library database, so the app copies it by itself: a whole, checked copy every day, the newest 7 kept, in the app's own folder and in any other folders you name (the music drive of a server, a second disk). Settings lists the copies and how old they are, and has a button for one now; `mtk backup check` looks a copy over, and `mtk backup restore` puts one back and keeps what was there. A server's health check says when the copies have stopped. See below |
| **Look** | Dark and light themes, an accent colour (eight presets or any colour you pick; the colours derived from it are always kept readable, at least 4.5:1), comfortable or compact density, responsive down to a narrow window. Settings, Appearance |
| **Accessibility** | Everything can be done from the keyboard (a skip link, dialogs that keep the focus, menus and tables you walk with the arrow keys), screens are labelled for screen readers and say which page you moved to, text meets WCAG AA contrast in both themes, and the app follows Windows' *reduce motion*, *more contrast* and high-contrast themes. Checked automatically with axe on every screen; see below |
| **Library tools** | Everything that changes your files shows a preview first, runs as a job with progress and a Cancel button, and can be undone. See below |
| **Desktop** | A tray icon by the clock with Play/Pause, Next, Previous and Quit; closing the window keeps the music playing from the tray (or quits: your choice in Settings, Window and tray); the window opens where you left it; **Open with** in Explorer, and files or folders dropped on the window, are added to the library and played |
| **Updates** | Checks GitHub releases, downloads in the background, installs when you close the app |
| **Phone and Mac** | The app can be put on a phone's Home Screen or a Mac's Dock and opens like any other app, with no browser around it. On a phone it is laid out for one: a row of tabs (Home, Songs, Albums, Playlists, More), a small player over them that opens the whole player (swipe it to the left for the next song and to the right for the one before), songs that play when tapped, menus and dialogs that come up from the bottom, and sizes made for a thumb with the notch and the home bar kept clear. Nothing there is a long page to scroll: Now Playing is four pages that snap, one screen each (Player, Lyrics, Up next, Sound; a swipe or a tap on a tab goes from one to the next, and the timed lyrics keep the line that is sung where the eye looks for it, leave a person who scrolls them alone, and have a button to go back), and the shelves of the home page stop on a card and run to the edge of the screen. On an iPhone the songs play through the plain audio element so that the music carries on with the screen locked, and the lock screen shows the song, its cover and the buttons (the song before and after for a song, skipping back 15 and forward 30 seconds for a podcast episode: a phone shows one pair or the other, and Settings, Diagnostics says which the page gave it; volume is the phone's own, and the equalizer, loudness levelling and crossfade are off there). A server that cannot be reached shows a page that says so and how it failed (no answer in eight seconds, or no connection at once), when the device last got through, and a button to try again; it also looks again by itself every few seconds and opens the app when the server answers. Settings, Diagnostics, says how the device reaches the server and how fast it answers. See below |
| **Streaming quality** | On a phone away from home, Settings, *Streaming quality* says how much of a song the phone asks for (320 down to 32 kbps), and a Subsonic app says the same with its own bitrate setting. A song that is bigger is converted to MP3 by the server (with ffmpeg) as it is sent, starts at once, is kept for the next time, and is sent as it is stored whenever the conversion cannot be done. See below |
| **Server** | Run the same app on a Raspberry Pi or any Linux computer (`mtk serve`) and use it from every device at home, and from outside through a private network such as Tailscale. It answers only to the names you list, one token signs a device in for 90 days, a library folder that is not mounted is never taken for deleted songs, new songs are found by themselves every few hours, and `mtk library reroot` carries a Windows library over with its ratings, plays and playlists. Behind `tailscale serve` it can sign in the Tailscale accounts you list, so that your own devices need no token at all. It also speaks the Subsonic / OpenSubsonic protocol (`/rest`), so the iPhone and Mac apps made for that protocol can play from it. There are no accounts of its own: whoever is signed in can do everything, so reach it only from your own network or a private one. See below |

### Library tools (Library tools in the sidebar)

| Tool | What it does |
|---|---|
| **Update** | On a server, Settings, *Update this server* says when a newer version is out (it asks GitHub for this project's latest release, at most once an hour) and one button installs it, from a phone too, so that an update needs no terminal. The app cannot change its own program (it runs as an account that may write its data and the music and nothing else), so it only asks: it writes the number of the release, and a small program that runs as root, installed once from the Linux guide, does the update. It downloads the release and every package it needs while the music still plays, so a missing connection or a full disk changes nothing; then it stops the server, copies the database, installs without the network and starts the new version, and waits for the server to say that it is that version. If it does not, the old program and the database as it was are put back, and Settings says what went wrong. It takes nothing from the request but the name of a newer release of this project, and refuses while a job or a Jam is running. See the Linux guide |
| **Fix everything** | One button for the fixes below, in the order in which each helps the next: **names from file names** (only what the names say for sure: the guesses stay in *Fill in from file names*), **missing tags** (looked up on MusicBrainz, and the matches of 90% or more are written: the others wait in *Fix missing tags*), **albums of songs that have none** (from 0.37.0: MusicBrainz is asked which album each song whose Album is empty or only its name was first released on, and the album, the number of the song on it, its disc (when it is not the first) and the year are written; it is what a database says and not what the files say, so **this is the one step that starts unticked**, and *Fix albums* shows the same songs one by one if you want to look first), **albums and artists** (artists written two ways, albums in pieces, compilations and the years that the songs themselves give: the albums that the listening history suggests stay in *Fix albums*, and so do (from 0.52.0) the titles that start with the number of the song, which replace a title that is there: the look counts them and says where they are), **years** (MusicBrainz is asked the year of the albums whose songs say 1970) and **what each album holds** (for *Complete albums*; nothing is written to the songs). It **looks first** (counts for each step, nothing is written, and what MusicBrainz would be asked is said with how long it takes: a question takes a second or more), and you tick the steps; the four that ask MusicBrainz need the contact address (Settings) and say so when it is missing. One job runs the ticked steps in order and writes each as **one batch of tag edits with an Undo of its own**; *The last run* keeps what each step did and its Undo (it is still there after the page is left, or the app closed). A step that fails, or whose lookups MusicBrainz does not answer, is told and the next step is done; a stop ends the run where it is, and what was written stays written and can be undone. *Organize files*, *Find duplicates*, *Convert songs* and *Files that cannot be played* are **not** part of it: they move, copy or delete files, so each keeps its own preview. From 0.47.0 a look also **suggests the albums cut into pieces** (an artist whose every part of a work is an album of its own): how many artists and how many albums fewer, the first five by name, each with **Look**, which opens it in *Mark and fix by hand*. Fix everything never writes those itself, because a title with a colon is often only a title. |
| **Add music** | Albums from a music store come as zips. Put them in the `_new` folder that the app makes inside a library folder (copy them over the network to a server, or save them there), and **Unpack** opens every one into a folder of its own, as a job with progress and a Cancel button: a name that points outside the folder, a link, a program, a password, a damaged file (every file's checksum is checked as it is copied), a zip with no song in it, a file shrunk far more than music can be, or one that would not fit on the drive is refused or left out, with the reason, and a zip is opened whole or not at all. Nothing is written over (a taken name becomes `Name (2)`), and a copy that is still going on is left alone. The zip then goes to the trash, is deleted, or is kept, as you choose (the page says what the trash of the drive holds, which keeps its room until it is emptied, and **Empty the trash…** empties it after you type `delete`: only the trash of that drive, for good); the songs are found by themselves, ready for **Organize files**, which never removes `_new`. It works from a phone, so new music needs no terminal. See the Linux guide |
| **Edit tags** (right-click a song, or select several) | Write title, artist, album artist, album, genre, year and track/disc numbers into MP3, FLAC, M4A, Ogg and Opus files, for one song, a selection or a whole album. Every save is one batch; **Undo** puts the old tags back |
| **Fix missing tags** | Songs with no title, artist or album are looked up on MusicBrainz in the background (about one per second, survives a restart). You review the matches (confidence shown), apply the ones you trust, or "Apply all 90%+". Fills empty tags by default; replacing existing ones is an explicit switch |
| **Fill in from file names** | Songs with no title, track number, artist or album get them from the names of their files and folders (`Pink Floyd/The Wall/02 - The Thin Ice.mp3` is the song *The Thin Ice*, track 2, of *The Wall*), as a look first and then one batch that is written into the files and undone with one tap. **Only blanks are filled**: a tag that has a value is never replaced. The title is the file's name without the track number it starts with (`01 - `, `01. `, `01) `, `(01) `, `1-03 - `, `Track 01 - `) and, when the folder's files are named `Artist - Title`, without the artist; a name that is only a number or `Track 01` or `Untitled` says no title, and the song is left alone and told. A number is taken for a **track number** only when the folder agrees on it (two thirds of its files start with one and no two are alike: `99 Problems` and `7-Eleven` stay titles), and the **disc** comes from `1-03` or a folder called `CD 2`, `Disc 2`. The **album** is the folder (without the year or the format it carries: `The Wall (1979) [FLAC]`), and the **artist** the folder above it or the one the file names say; a song that is in a folder whose other songs have an artist or an album is given theirs. What the names make sure of (an artist the library already has, an album when the library is filed by album, a number the folder agrees on) is written **ticked**; what a name only suggests (an artist that nothing confirms) is a **guess**, listed apart and **unticked**. Files that are only tags and formats whose tags cannot be written (`wma`, `wav`, `aiff`, `ape`) are left out and counted |
| **Fix albums** | Finds albums that the library holds in pieces and makes each one album, by writing into the files, with every change shown first and a whole batch undone with one tap. The library files a song under its **Album artist and Album**, or under its Artist when it has no Album artist. **From 0.32.0 the library keeps every name it reads tidy** (no space or invisible mark at the ends or inside a name, an accent in one piece) and **files a song with a guest under the artist before the guest** (`Kanye West feat. Jamie Foxx`, `(ft. …)`, `[with …]`, `A; B` and, from 0.36.0, `A/B/C`, which is how a tag of ID3 version 2.3 names the artists of a song, are Kanye West's songs, as the file is read, with nothing written; the few artists whose name has a slash, such as `AC/DC`, are left whole), so a song no longer makes an artist of its own; and the first scan after an update reads every file again, so that a song the library was behind on is corrected. **Artists written two ways** (`Metallica` and `Metallica🤘`, `METALLICA`, `Beyonce` and `Beyoncé`: two artists, two profiles, songs that sort apart) are a kind of their own: the spelling most songs use (never one with a symbol at its end) is written to the others. A song that the file already says right but the library did not is brought in line instead of being offered again for ever. An album whose songs name their guests after a comma (`Kanye West`, `Kanye West, Jamie Foxx`) is an album per credit, the discs of one album named in its name (`The Wall [Disc 1]`, `[Disc 2]`) are two albums, and a compilation with no Album artist is an album per song. **A re-release in the name is not part of it** (`Dirt` and `Dirt (2022 Remaster)`, `[Remastered 2011]`, `- Remastered`, `(Mono)`, `(Explicit)`, `(Standard Edition)`): they are one album, written with the name most of its songs use (of equals, the one without the edition), while `Dirt (Live)`, `Dirt II` and `Dirt Remixes` are other albums; two editions that number their songs differently are left alone, with the reason. **A deluxe, expanded or anniversary edition, or one with bonus tracks, is an album of its own (from 0.38.0)**: `The Wall` and `The Wall (Deluxe Edition)` stay two albums, because the deluxe edition has songs the album does not, and a song they share is on both (see *Complete albums*); `(Deluxe Edition)`, `[Deluxe]` and `- Deluxe Version` name one edition. **Years that cannot be right** (1970, which is what a program writes when it does not know the date; a year before 1900 or after next year) are a kind of their own, because the library lists an album with the earliest year of its songs: the songs are given the year that most of the other songs of the album have (at least four in five of those that have a year agree, and most of them are not wrong), or, for an album that nothing in its songs dates, the year of its first release at **MusicBrainz**, which the page asks for in the background (one album a second, once the contact address is in Settings), keeps, and does not ask again for a month when it had nothing. An album of 1970 that MusicBrainz says is of 1970 is left alone, and so is an album whose songs say different years (a compilation); both are told. It joins them from what the files say: the Album artist is the artist that at least 70 percent of the songs have (alone, among guests or before a "feat."), never a made-up one; three or more songs of one folder that share an album and have no artist in common, most of them with a track number (a folder of single songs has none), become "Various Artists"; the disc is taken out of the name into the disc number; two different songs with the same disc and track number mean more than one album, and that album is left alone, with the reason; **the same song twice** (the same disc, number and title: an album that was downloaded twice, a copy in the folder) is not that, and the album is joined with its copies, which are told (**Find duplicates** moves the extra copy away). **Songs with no album of their own** (the Album is empty, or only the song's name, as with a store's single or a download from a video site; not the song that an album is named after, when the library holds other songs of that album, which is part of it) are looked up in your Spotify listening history, which says on which album each song was played: that album is *suggested* (unticked, with how often it was played on it). **What the history has nothing for, MusicBrainz is asked (from 0.37.0)**: the page says how many songs have lost their album and the history does not say which, and *Ask MusicBrainz about N songs* asks in the background (one song a second, once the contact address is in Settings; every answer is kept, so that a song is not asked again, and a song it had nothing for is asked again after a month) for **the first official album or EP the song is on**: not a single, a compilation, a live album, a soundtrack, a remix album or a demo, not one by Various Artists, and not one that only repeats the name of the song. The song is the right one when its title is the song's own (case, accents, a `(feat. …)` or `- Remastered 2011` aside), the artist before its guests is one of the artists the recording is credited to (a pair such as `Jay-Z & Kanye West` is the song of each of them; a guest, `feat.` or `with`, is not), MusicBrainz is at least 90 percent sure of it and, when both lengths are known, the recording is within six seconds of the file (a radio edit or a live take is not the song). The album, **the number of the song on it, its disc (when it is not the first) and the year the album came out** are *suggested* too (unticked, and so is an album in pieces that has such a song in it: it says so on its card), and a song that MusicBrainz has no such album for is left as it is. **A song that joins an album the library already has is given that album's year** (the year most of its songs agree on, from 0.38.0), not the year of the release MusicBrainz found, so that one album is never left with two years (a year that only looks wrong is not something *Years* can put right). **A title that starts with the number of the song itself** (`01 - Intro` on track 1, which is what a program that names files by number leaves in the tag; from 0.52.0, after 0.38.0 read past it for *Complete albums* and *Find duplicates*) is a kind of its own, and the number is taken out (`Intro`) **only when it is the song's own track number**: `3. Touch the Sky` on track 3 is `Touch the Sky`, while `99 Problems`, `7 Rings`, `5 - Hey Mama` on track 6 and a number of more than three digits stay as they are; only the first number goes (`01 - 01 - Twice` is `01 - Twice`), a song whose title would be left empty is skipped, and so is a file that cannot be written to (it is told). **Every song that changes is listed with its title before and after**, in a card for the album, and the card starts ticked like the other fixes that replace what is there. It replaces a title that is there, so *Fill in from file names* (which fills only what is blank) never does it, and *Fix everything* only counts these songs and leaves them to this page. You tick what is right, **Write** it as one batch of tag edits, and **Undo** from the message or from *Recent changes* on the page. Writing looks at the library again and writes only what is still exactly what was shown |
| **Organize files** | Pick a folder and a layout (presets or your own, with live examples), preview every move, apply as one batch. Lyrics (`.lrc`) follow the song, folder art is copied so albums keep covers, emptied folders are removed, nothing is overwritten (name clashes are listed), Windows rules are enforced (reserved names, 260-character paths). **Undo** restores files, lyrics and covers |
| **Convert songs** | Change songs to MP3, Ogg Vorbis, Opus, FLAC or WAV, into a folder of your own outside the library (so nothing turns up twice). You see what happens to every song first (converted, copied as it is, left out, and why), then it runs as a job with progress and a Cancel button. Tags, lyrics and the cover come along; nothing is overwritten. **Undo** deletes the files a conversion made, unless you have changed them since |
| **Find duplicates** | Finds the same song by MusicBrainz ID, by artist + title + length (the artist before the guests, and the title without the number it starts with when that is its own track number: `Kanye West feat. Jamie Foxx` / `Gold Digger` and `Kanye West` / `05 - Gold Digger` at track 5 are one song, from 0.38.0), and optionally by file content. You pick the copy to keep (best quality is suggested). The rest move to a `_duplicates_review` folder inside your library folder, hidden from the library; their plays, playlist entries, rating and favorite go to the copy you keep, and come back if you restore. Emptying the review folder sends files to the Recycle Bin after you type DELETE |
| **Missing files** | Songs whose files cannot be found (usually an unplugged drive), grouped by folder. They keep their plays and playlists until you choose to forget them |
| **Files that cannot be played** | Songs whose file is only tags, with no audio in it (an MP3 that is just an ID3 tag, or an empty file: a download that went wrong), are in the library and have nothing to play. The page lists them **by album**, and says whether the whole album cannot be played or only some of its songs, with the room they take; tick the albums and **Move to the trash** takes their files (and the lyrics file of a song) to the trash and forgets the songs, so that the music can be added again with **Add music**. Only a file that is marked as having no audio and has none *now* (it is read again) and is inside a library folder is moved; it goes to the trash (the Recycle Bin of a computer, the trash of the drive of a server, which **Add music** empties) and is never deleted for good; a folder that is left empty is tidied away; a file that cannot be moved is left where it is and told, with the reason. A move is one job with progress and a Cancel button |
| **Library spreadsheet** | The whole library as a spreadsheet, to keep track of what you own: an **Excel workbook** (`.xlsx`) with a sheet for the **albums** (first), one for the **songs** and one for the **artists**, or each table as a **CSV** file (UTF-8 with the mark Excel looks for; a name that starts like a formula, `=` `+` `-` `@`, gets a `'` in front so that opening the file runs nothing). **Albums**: artist, album, year, songs, songs on the album and songs missing (for the albums that *Complete albums* has a tracklist for), **songs on other albums** (songs that are tracks of this album and are filed under another one, from 0.38.0), files without audio, length, size, formats, genres, plays, last played, added, folder. **Songs**: the tags as they are (an empty cell is a missing tag, which a filter finds), disc and track, length, format, bitrate, size, rating, favorite, plays, last played, added, whether the file has audio, **the other albums it is a track of** (*Also on albums*, from 0.38.0), folder and file name. **Artists**: albums, songs, length, size, plays, last played, first added. The albums and artists are the ones the Albums and Artists pages show; songs whose files cannot be found are left out. The first row stays on the screen, every column has a filter, dates are dates and lengths are lengths (they sort and add up). *Say where each file is* can be turned off to leave the folders and file names out. It is made when it is asked for and nothing is kept or changed; it downloads like any file, so it works from a phone |
| **Better mixes** | Shows how much of the library the mixes of a kind of music and of a decade can use (for example 1,435 of 2,539 songs have a kind of music, 2,013 a decade), and asks MusicBrainz, in the background, one question a second and keeping each answer, **the kind of music of every artist that has a song with no genre** (the tags that people gave the artist) and **the year a song first came out** for the songs with no year that can be right and for the ones on a remaster or a deluxe edition, whose tags may carry the year of the reissue. Nothing in the files is changed: the answers are kept in the library's database, a song that MusicBrainz knows nothing of is asked about again after a month, and the genre in a song's own tag always comes before what MusicBrainz says of the artist. The page of the mixes says how many songs are in no mix of a kind of music and points here. **It also asks by itself**, from the first time you ask (or always, or never: Settings, Online lookups), whenever new music brings artists or songs that no mix can place: never during a scan or anything else that writes the library, and with a wait after each time (half an hour; six hours when MusicBrainz did not answer; a day when you stopped it). The page has a switch for it and says what the last time came to |
| **Mark and fix by hand** | For what you know and the files do not say. **Albums cut into pieces**: classical files from a store often come named “Work: Part” (“12 Études, Op. 10: No. 1 in C Major”) with the Album tag copied from the title, so that every part is an album of one song (an artist of 66 songs has 65 albums). The page lists the artists whose albums are like that (those that would have at least four albums fewer), and **Look** (for any artist you pick, too) shows **an album for each work**: the songs of one work **by one performer** (two recordings of one work stay two albums, the second named with its performer), named after the album its songs already have when they all agree on one, else after the work, and **numbered in the order of the parts** (a roman numeral, a number before the name, “No. 10” after “No. 9”, an Aria or a Theme first, a da Capo or a Finale last), with what each song is given shown side by side. Tick the albums and **Write** puts the album name and the numbers into the files as one batch that **Undo** takes back (an album that changed since you looked is skipped and told; the numbers the songs already have are kept when every song has its own; a disc number is written only where the songs of an album are on different discs; a work with one song is left alone). It is never run by itself, because a title with a colon is often only a title. **Marks**: find an artist, an album or a song and say that it is of **one kind of music** (one of fifteen) or of none, and that it came out in **one year** or that it is of no decade: the mixes use a mark over the tags and over what MusicBrainz says (a song's mark over its album's, an album's over its artist's), nothing is written to a file, and **Remove** takes it back. The pages of an artist and of an album have a **Mark or fix** button that opens this page with it ready |
| **One song by hand** | From any song's menu (right-click, or the ⋯ button; several selected songs at once too). **Remove from library…** asks how: **Hide from the library** (the file stays where it is, scans leave it out, and opening it by name brings it back) or **Move to the trash** (the file, and a lyrics file beside it, go to the trash of the computer, or of the drive on a server, which is the way back; only files inside a library folder). For a song that is broken or does not belong. **Move to another album…** writes the Album (and, when given, the Album artist) tags as one edit that **Undo** takes back, suggests the albums the artist already has, and marks the song as placed by hand: **the fixes of albums leave it there** (Fix albums and Fix everything count it apart, as placed by hand). *Mark and fix by hand* lists the songs hidden (**Show again**) and the songs placed (**Let the fixes change it**) |
| **Complete albums** | Asks MusicBrainz what each album holds, so that an album you have only some of lists **every song, with the ones you do not have greyed out** (*Not in your library*), and its songs come **in the order the artist chose**, which no tag says when the songs have no track numbers (they were in the order of their file names). One tap looks up every album of two songs or more, in the background, one request a second (an hour or two for a thousand albums), and keeps each answer as it comes: a stop, or a lost connection, keeps what was done, and the next tap goes on with the albums that are left (three answers that fail in a row stop it, and it says so). It needs the contact address that MusicBrainz asks every app to send (Settings). The album is found by its name and artist (a disc number or an edition in brackets, like *Disc 2* or *(Deluxe Edition)*, is not held against it; an album by many artists is asked for as *Various Artists*), the edition that most official releases agree on is taken (a bigger one when you have more songs than that), and your songs are matched to its tracks by title (the same words, then nearly the same, which the place on the album helps along); a track goes to one song only, so a second copy of a song follows the rest (and counts against the album when it decides whether the tracklist fits: two copies of one song are not two songs of the album); a number that a title starts with and that is the song's own track number (`01 - Intro` at track 1; `99 Problems` is left as it is) is not part of the title it is matched by. **A deluxe edition is an album of its own**: `The Wall (Deluxe Edition)` is asked about as its own album and the larger edition is taken for it, so its page lists every track of the deluxe edition and the page of `The Wall` lists those of the album. The tracklist is used only when it holds at least 80% of your songs: otherwise the album's page says that only some of your songs are on MusicBrainz's album, and nothing changes. An album's page lists the tracks in the tracklist's order, the ones you lack as rows of their own that cannot be played or selected, and the songs that are on no tracklist after them; its card says *3 of 26 songs*; **a song is listed on every album that has it as a track (from 0.38.0)**: a track that none of the album's own songs fills is filled with a song of the same artist that is filed under another album (a collection, *The Metallica Collection*, lists the songs of the albums it was made from; a deluxe edition lists the songs of the album it extends) when the title is the same (case, accents, punctuation and a bracketed version aside) and, when both lengths are known, they are within ten seconds (when one is not known the title has to be eight letters or more, so that an *Intro* is not taken from another album); one song fills one track of an album, an album whose name says that it holds other recordings of the songs (*Instrumentals*, *Remix*, *(Live)*, *Live at …*, *Acoustic*, *Unplugged*, *Demos*, *- Piano Mix*) neither lends a song nor takes one, and nothing is copied or written: the file stays under the album its tags say, and is listed on the other page in its place, with *On* and the name of the album it is filed under (a link to it) beside its title. It plays, queues and burns with the album, counts in its card (*5 of 14 songs*) and in the list of albums in part, and *Edit tags* of the page writes only to the songs that are filed under it; the page of the tool lists the albums you have in part, those that miss the most first, with a bar and how many songs each lacks; **Look up again** on an album page asks about that album alone. The same order is used wherever an album's songs are listed (the queue, Songs, Subsonic apps), and a scan puts songs that came since in their places. An album that MusicBrainz had nothing for is asked about again after a month, or when you ask about every album again. The Albums sheet of the spreadsheet says how many songs each album has on the whole and how many are missing |

### Convert songs (Library tools, Convert songs)

Makes copies of songs in another format. **Your library is never changed**: the copies go to a folder you choose, and the app refuses a folder inside
your music folders (a converted copy there would turn up in the library as a second song).

1. **What to convert.** Any mix of the whole library, favorites, playlists (manual or smart), a genre, songs rated at least N stars, or recently added
   music: the same choices as for a device. (Picking single songs or albums from the song lists is not offered yet: a playlist does that.)
2. **Format and quality.**
   - *MP3*: constant bitrate, 320, 256, 192 or 128 kbps.
   - *Ogg Vorbis*: variable bitrate, about 320, 256, 192, 160, 128 or 96 kbps.
   - *Opus*: variable bitrate, about 192, 160, 128, 96 or 64 kbps (for stereo: a mono song comes out at about half).
   - *FLAC* and *WAV*: lossless. **Bit depth**: 16 (a 24-bit song is reduced with a little dither) or *keep the original* (a song with more than 16 bits is
     written at 24; the others at 16). A 16-bit song stays bit-for-bit what it was.
   - **Sample rate**: a song keeps its own rate unless the format cannot hold it (MP3 takes 32, 44.1 and 48 kHz; Opus takes 8, 12, 16, 24 and 48 kHz, and a
     song at any other rate is written at 48 kHz) or you capped it (*at most 48 kHz* or *44.1 kHz*). Whatever has to change is resampled with a
     high-quality resampler, and the preview says so under the song. Mono and stereo are kept as they are; a song with more than two channels is listed as
     *cannot be converted*.
3. **Songs that are already in the format.** *Copy them as they are* (the default: converting a lossy song to the same lossy format again only loses
   quality), *convert them again anyway*, or *leave them out*. A song counts as already there when its format is the one asked for, it needs no change
   of sample rate (a cap you set counts, and MP3 is written at 32, 44.1 or 48 kHz only, so an MP3 at 22.05 kHz is converted, not copied), and its
   bitrate is at most about 5 % above the quality chosen (for a lossless song: its rate and bit depth are the ones asked for). A song that only Windows
   can read is never copied: it always goes through the converter.
4. **Where, and under which names.** The folder, and a layout built from the same fields as Organize files (with a live example); the new format's
   extension is filled in. Windows' rules are enforced (reserved names; a whole path of at most 254 characters, which leaves room for the temporary name each song is written under). The cover picture can be left out.
5. **Preview.** Every song is looked at (a job, with progress). The page then lists, under tabs, what will be converted, copied as it is, left out, already
   in the folder (never overwritten), given the same name as another song of this batch (only the first is converted), and what *cannot be converted*,
   each in words ("This song has 6 channels; Convert handles mono and stereo."). It shows about how much will be written and how much room there is, and
   a conversion that would not fit is not offered. The **Convert** button waits for a preview of exactly these choices, and the app refuses to start one
   that was not shown (the files may have changed since: the batch is worked out again when it starts, and the result says when it differs from the preview).
6. **Convert.** A job with progress for the whole batch (counted in minutes of music, not in songs), and a Cancel button; only one runs at a time, and not
   while Organize files is moving files. Every song is written under a temporary name (`.part`) and renamed when it is whole, so no half-written song is
   ever where a player could find it; a file that is already there is never replaced (not even one that turns up a moment before the song is put in its
   place); a file that Windows has in use for a moment (a virus scanner, the search indexer) is tried again a few times, as the ripper does; a song that fails is
   reported and the rest go on; running out of room ends the batch. If the app is closed in the middle, the next start marks the conversion *interrupted* and removes what was half written.
7. **History and undo.** The page lists every conversion under *Recent conversions*, with what happened to every song (the ones that were not made first), and
   what you chose is remembered for next time (not *what* to convert). **Undo** deletes the files the conversion made and the folders that leaves empty; a file whose size
   or time is not what the conversion left (you have edited it) is left alone, and so is everything else in the folder.

What comes along: title, artist, album artist, album, track and disc numbers and totals, year or date, genre, composer, comment, lyrics, the MusicBrainz
IDs, barcode and label, ReplayGain values, and the cover picture (embedded in the song, or `cover.jpg` and the like in its folder), read from ID3 tags,
Vorbis comments, MP4 atoms or WMA attributes and written in the new format's own kind (ID3v2.3 for MP3 and WAV, Vorbis comments for the others).

**How the sound is made.** The audio libraries that come with the app do the encoding (MP3 with LAME, Ogg Vorbis, Opus and FLAC): no program to install.
Songs are decoded to floating point, resampled only when they have to be, and written with a little dither whenever they end up at 16 bits; 16-bit and
24-bit lossless songs that keep their rate and depth are passed through bit for bit. M4A, AAC and WMA songs are decoded by Windows, as the music CD
burn does it (the Windows-only part: on another system they are listed as *cannot be converted*). The tests check the result by decoding it again:
the pitch and the length are right, a lossless copy is exact, and the lossy ones are within what the format allows.

**What it does not do.** No M4A/AAC output (the bundled encoders cannot write it); no more than two channels; no `.lrc` lyrics files or folder pictures
copied beside the songs (the lyrics and the cover are in each song's tags); no loudness change (ReplayGain values are copied, not applied); no converting
while syncing to a device (convert to a folder, then sync that folder); a lossy song does not get its quality back by being converted to FLAC or WAV.

### Devices (Devices in the sidebar)

1. **Add a device**: plug it in and pick it from the drives the app finds (a drive with a `Music` folder uses that
   folder), or choose a folder yourself.
2. **Choose what goes on it**: any mix of the whole library, favorites, playlists (manual or smart), a genre,
   songs rated at least N stars, or recently added music. Pick the folder layout, and whether playlists
   (as relative `.m3u8` files) and folder pictures come along.
3. **Preview**: what would be copied (new, changed, moved), what is already there, what is no longer chosen,
   and what is left out and why (FAT32's 4 GB limit, paths too long for the device, name clashes), against
   the free space.
4. **Copy**: only what changed. Each file is written under a temporary name and renamed when complete, so
   unplugging mid-copy never leaves half a song; stop any time and carry on later.
5. Songs no longer chosen are removed **only if you tick the box and confirm the exact number**, and only files
   this app copied. A different drive that has taken over the drive letter is never written to.

#### Phones and players without a drive letter (MTP, experimental)

Most phones and many Walkmans connect in **MTP** mode, which has no drive letter. Add a device, then use the
"Phones and players without a drive letter" part of the dialog: plug the phone in with a USB cable, unlock its
screen and choose **File transfer** in the notification on it, then press *Look again*. Pick the storage
(internal storage or SD card) and the folder the music goes in (`Music` unless you say otherwise). From there it
works exactly like a drive: the same choices, the same preview, the same exact-count confirmation before
anything is removed, progress and Cancel.

What is different on a phone:
- It cannot rename a file, so there is no temporary name: a copy that breaks off is deleted again, and a file that
  still looks too small the next time is copied again.
- Keep the phone unlocked while it copies. If it goes to sleep or the cable is pulled the sync stops and says so;
  everything copied so far is kept and the next sync carries on from there.
- Some players do not list `.m3u8` playlists in their own playlist screen, and a phone's music app may need a
  moment (or a restart) to notice new songs.
- A phone that does not say how much room it has is not stopped early; it simply refuses when it is full.
- A USB stick, an SD card or a player in mass-storage mode has a drive letter, so it is added as a drive, not
  here. Windows also lists such drives among its portable devices; the app leaves them out of this list.
- It is labelled *experimental* because it has been checked against a stand-in for a phone and against Windows'
  own interface, not yet against every real model. If a model misbehaves, Settings, Diagnostics shows whether the
  helper is installed and what Windows reports, and the logs folder has the details.

A small helper program (`mtk-mtp.exe`, installed next to the app) does the talking to Windows Portable Devices.

### Discs (Discs in the sidebar)

**Rip a CD** copies an audio disc into your library. It is labelled *experimental*: the parts that talk to the drive have been checked against a
stand-in drive and against Windows' own interface (a mounted disc image), not yet against every real drive and every real disc. Start with one
disc you know, and listen to it.

Put a disc in and the page notices (it looks at the drives every few seconds while it is open; with several drives, pick one). Then:

1. **Which album is it?** The disc itself says what it is: its table of contents (how long each song is) is turned into a disc ID and looked up on
   MusicBrainz, which lists every album that disc belongs to. You choose between *this very disc* and *similar disc* matches, or *None of these* and
   type it in. This needs the MusicBrainz contact email in Settings, Accounts and services (MusicBrainz asks every app to say who is asking);
   without one the page says so, and typing the album in by hand always works.
2. **Check it.** Album artist, album, year, genre and disc number are filled in and can be changed; so can every song's title (and, for a
   compilation, artist), and a song can be left out.
3. **How to rip it.** FLAC or MP3 (with a bit rate), *Verified* or *Fast* reading, which music folder it goes in, and the folder layout (the same
   fields as Organize files, with a live example), whether to put the cover in, and whether to eject the disc when it is done.
4. **Where the songs will go.** The page shows every song's path, how much room it needs, and what it will leave alone, and the **Rip** button waits
   for that. A name that is already taken is never overwritten: that song is left out and the preview says so.
5. **Rip.** Each song is a step with its own progress and status; **Cancel** stops after the block being read and keeps the songs that are done.
   If the drive runs out of room the rip ends there (every song after that one would fail the same way): the song it was on is not kept, the songs
   already ripped stay, and the history says *There is not enough room on the drive for the music.* of that song and of every song it did not get to.
   If the app is closed in the middle, the next start marks the rip *interrupted* and removes what was half written.

What a rip puts in your library: `Artist/Album/01 - Title.flac` (or your own layout), tagged with title, artist, album artist, album, date, track and
disc numbers and totals, genre, the MusicBrainz IDs of the recording, release, release group and artist, barcode and label; the cover picture
embedded in each song and as `cover.jpg` in the folder (unless the folder already has one). Each song is written under a temporary name and renamed
when it is complete, so no half-written song is ever where a player could find it, and it is added to the library at once. If Windows says a file
is in use for a moment (a virus scanner or a sync program can hold a file just after it was written), the app waits and tries again a few times
before it gives up on that one song and goes on with the next.

**How a song is checked (*Verified*).** A drive can hand back wrong data without saying so, and it remembers what it read last, so asking again
straight away may only repeat the mistake. The reader reads the song once, in blocks of 16 sectors, remembering a checksum of each; then it pushes
the drive's memory out by reading somewhere else on the disc, reads the song again and compares. A block whose two readings differ is read again
(each time after pushing the memory out) until some version has been seen twice. A block that never settles is kept as its likeliest version and
**marked** (the song says *Done, with trouble*, and the history says where, as minutes and seconds into the song); a block the drive cannot read at
all becomes silence and is marked; a song with too many such blocks is given up on and the next one is tried. Nothing is passed off as good. *Fast*
reads once. This catches a drive that gives different answers; it cannot catch one that gives the same wrong answer every time (that is what
AccurateRip, which this does not have, is for). A disc with trouble is left in the drive.

**History and undo.** *History* lists every rip with what happened to every song. **Take back** sends the songs of a rip, and the cover it made, to
the Recycle Bin and forgets them in the library; a song you have edited, retagged or replaced since is left alone, as is a cover picture that was in
the folder before. The rip's own record stays, marked *Taken back*.

**What is sent, what is kept.** The disc's table of contents goes to musicbrainz.org (the album lookup) and the album's cover is fetched from the
Cover Art Archive (coverartarchive.org, through the same checks as every other address the app fetches, and re-drawn before it is kept). That
happens when the Rip page shows a disc and the MusicBrainz contact is set, and when you press *Ask MusicBrainz again*; nothing else leaves the
computer. Kept: the history (disc ID, album, and for every song where it went, its size and whether it was read cleanly) in the library database.
The audio of the song being ripped is held in a temporary file under `cache/discs`, deleted when the song is finished or stopped.

**What it does not do.** No AccurateRip, no drive read-offset correction and no C2 error pointers; no hidden tracks (the pre-gap before track 1) and
no data tracks (the data session of an Enhanced CD is ignored); no CD-Text; a copy-protected disc may fail to read; discs are only noticed while the
Discs page is open. It is Windows only: the page says so on another system. Burning has its own tab, described next.

**Burn a disc** (the second tab) puts songs from your library on a disc, or into a disc image file. It is labelled *experimental*, more so than
ripping: no test of ours has a real recorder. The tests use a stand-in recorder that keeps its discs in plain folders, and Windows' own image
builders are checked on a real Windows machine as far as one without a burner allows (for a music CD without gaps, the image of the whole disc is
built and read back: every song is in it word for word, and nothing lies between the songs). **Try a CD-RW first** (it can be erased and used again).
A burn cannot be undone, and one that is stopped or fails once it has begun writing spoils a CD-R for good; the question before every burn says so.

1. **Make a list.** *Add to burn list* is in the menu of a song, on an album and on a playlist. The list is kept while the app is open, can be
   reordered and trimmed, and is burned in the order shown.
2. **Choose what to make.**
   - *Music CD*: plays in any CD player or car stereo. MP3, FLAC, WAV, Ogg, Opus, M4A, AAC and WMA songs can be burned. Windows decodes the last
     three itself (through Media Foundation, into a temporary file that is removed at once); a copy-protected song, or a Windows without the
     decoders (an "N" edition needs Microsoft's Media Feature Pack), is listed as *Cannot be burned* in the words Windows gave. A song at another
     sample rate is converted to 44.1 kHz (with a high-quality resampler), a mono song plays on both speakers, a song with more than two channels is
     refused, and a 24-bit or floating-point song is reduced to 16 bits (with dither). Any other song (Apple Lossless, APE ...) is listed as
     *Cannot be burned* rather than skipped silently. **Between songs** you choose *no gap* (the whole disc is written in one go, so each song
     begins where the one before ends: right for live albums and mixes; it is the default, switchable in Settings, and offered only where the
     recorder can do it) or *two seconds of silence* (the songs written one by one, the way Windows' track-at-once burning does). *No gap* means that
     the burn adds nothing between the songs; what a song has at its own ends stays: an AAC song comes out of Windows' decoder a little longer than
     it is (the format's lead-in and padding are kept: a tenth of a second at most in the check files), so AAC songs do not run on quite as cleanly as FLAC or WAV ones.
     At most 99 songs, and about 80 minutes on a CD-R. Only a blank CD-R or CD-RW can take a music CD. It is **not** read back afterwards: listen to it once.
   - *Data disc*: the song files as they are, for a computer, an MP3 player or a car stereo that reads files, on a CD, DVD or Blu-ray disc. The
     layout is the folders of your library, or one numbered folder (best for car stereos). File and folder names are made safe for every disc
     format (ISO 9660, Joliet, and UDF on discs bigger than a CD), and two files that would end up with the same name are told apart. The disc is
     closed afterwards. Every file is read back from the disc and compared with the original by checksum (switch it off in Settings).
   - *Disc image (ISO file)*: the same as a data disc, in one file, in the folder you choose (Downloads to begin with). It never replaces a file
     that is there. No drive is needed.
3. **Will it fit?** Before anything is written the page shows, for every song or file, what will happen to it, how much of the disc the list
   takes (a bar), and what is wrong if something is (too long, too many songs, not enough room for the temporary copy of the music, a disc that is
   not blank). The **Burn** button waits for that, and the app refuses to start a burn that was not first shown.
4. **Confirm.** The question says what is about to be written, that it cannot be undone, and what stopping does to the disc.
5. **Burn.** Everything that can go wrong without touching the disc happens first: for a music CD every song is converted into a temporary file
   (`cache/discs/burn`), the files of a data disc are checked to be as they were, and the disc is looked at again. Then it writes, with progress.
   **Cancel** is passed on to the recorder at once. The history says what became of the disc and whether it is spoiled; the temporary files are
   always removed.
6. **Erase.** A CD-RW or DVD-RW with something on it can be erased (quickly, or fully, which takes many minutes). An erase cannot be stopped once it
   has begun. The question says that everything on the disc is deleted.

**What it does not do.** No CD-Text (the titles a car stereo may show), no read-back check of a music CD, no adding to a disc that has been written (every burn closes the disc), no disc copying, no DVD-Video. Burning is Windows only,
through Windows' own disc burning service (IMAPI): no drivers and no administrator rights. A recorder that Windows cannot burn with, or a disc it
does not support, is reported in words, not guessed at.

A small helper program (`mtk-disc.exe`, installed next to the app) does the talking to the drive, with Windows' own device controls: no drivers, no
administrator rights. All the decisions (checking, retrying, converting, encoding, tagging, naming) are made in the app, where they are tested
without a drive.

### Radio and podcasts (Radio and Podcasts in the sidebar)

Both play from the internet, **through the app**. The page may only talk to its own backend (see Security model), and the equalizer and the
crossfade need the sound to come from there too, so the app fetches a station or an episode and hands it on. It only ever fetches addresses it
has kept itself (a station you added, a show you followed), never an address the page names.

- **What is sent, and when.** Nothing until you look. The station directory (radio-browser.info) is asked when you open *Browse*, Apple's podcast
  directory when you search, and a station, feed or episode host when you add, play or check it. Directories see the words you type; every host sees
  an ordinary request from your computer with the app's name as its User-Agent. Playing a station from *Browse* also tells Radio Browser that one
  more person listened (it ranks stations by that, and asks apps to say so). No account, no identifier, nothing else.
- **What is kept.** Your stations, the shows you follow and their episodes (title, date, length, where you stopped) are in the library database;
  pictures are re-drawn small and cached in `cache/radio` and `cache/podcasts`. Nothing is recorded, saved as a file or downloaded, and listening to
  radio or podcasts is never added to your music history, statistics, mixes or Year in Music.
- **Stations.** *Favorites* (the heart), *Recent*, *Browse*, and *Add by address*, which tries the address first: one that does not play is not kept,
  and what the stream says about itself fills in the name, kind of music and bit rate. A playlist file (`.pls`, `.m3u`, `.asx`) is followed to the
  stream inside it. The title a station sends is taken out of the audio and shown beside the station's name. A live stream cannot be sought or
  paused for later: *Pause* lets go of it and *Play* joins it again, live. A stream that drops is joined again up to three times, a little later each
  time, and then the player says so. HLS streams (`.m3u8`) cannot be played by a browser engine and are refused with a message, and a few stations
  only play to their own players.
- **Podcasts.** *Follow* reads the feed first, so an address that is not a podcast is not followed and the message says why. The latest three episodes of
  a show you have just followed count as new (its back catalogue does not), and so does everything that comes out afterwards, until you have heard it;
  an episode you have started stays in *New episodes* too. Feeds are asked with the ETag and Last-Modified of the last answer, so an unchanged feed costs
  almost nothing. Seeking works even with hosts that ignore range requests. An episode is *heard* when it is within 30 seconds of the end (a tenth of
  its length for a short one); *Mark as heard* and *Mark all as heard* do it by hand. The place in an episode is kept every ten seconds, when you pause
  or move on, and when you close the window. *Continue listening* offers first the episodes you started and have not finished, the one you listened to last
  first, and then the newest new episode of each show that has none started (a show you are in the middle of is not offered a second episode beside it).
  A show's page says *Resume*, and which episode, when one was started, and *Oldest first* lists the episodes from the first one, for a show that is heard from its
  beginning; the choice is kept.
- **Safety.** An address that came from a directory, a feed or a pasted link is connected to only if it leads to the public internet: addresses on this
  computer or your home network, and redirects that end up there, are refused, and each connection goes to the address that was checked (so a name
  that changes its answer cannot slip past). A station on your own network is therefore not possible. Feeds are read with a hardened XML reader (no
  entities, no external files), everything fetched has size and time limits, and at most four streams are open at once.

### Online lookups (Settings, Online lookups)

Three features talk to a service on their own account, so all three are **off until you turn them on**, and all three
also work one press at a time with them off:

- **Lyrics** for a song whose file has none: sends the artist, title, album and length of that one song to
  [lrclib.net](https://lrclib.net) (a free, community-run service). Lyrics in the file, or in a `.lrc` file beside it, always
  come first. What comes back is kept in the app's database, never written next to your music: a song LRCLIB did not
  have is asked about again after two weeks, a retagged song at once. Look up one song from its lyrics page (Now Playing).
- **New releases** (Discover, New releases): with your ListenBrainz username it asks ListenBrainz, which knows your
  listens; otherwise it asks MusicBrainz about the artists you play most, one request each, and needs a contact there
  (Settings, Accounts). Live albums, compilations, remixes and soundtracks are left out, and so is anything already in your
  library. Check by hand with the button, or let it look by itself about once a day. Nothing is downloaded: each
  release has links to MusicBrainz, Bandcamp and YouTube.
- **Better mixes by itself** (Library tools, Better mixes): asks MusicBrainz the kind of music of an artist and the year a
  song first came out, for the new artists and songs that no mix of a kind of music or of a decade can place. It sends
  the name of the artist, or the artist and the title of the song, one question a second, and needs a contact there. As it
  comes it starts **only after the first time you ask on the Better mixes page yourself**; *Always* starts it without
  that, and *Never* leaves it to the button. It waits while a scan, a tag edit or another job that writes the library
  runs and while MusicBrainz is asked for anything else, and after each time it asked: half an hour, six hours when
  MusicBrainz did not answer, a day when you stopped it.

### Spotify history and ListenBrainz

Listening history, then Import Spotify history walks through it: request the *Extended streaming history* from
Spotify (every play of the account, with how long it was played) and, if you want What to get to count what you saved,
the *Account data* too, which holds `YourLibrary.json`. Choose each ZIP, see what is in it (plays, years, most played
artists; albums saved, songs liked, artists followed), add it. The desktop app opens the ZIP where it is, with the system's own
window. A browser (an iPhone, or any computer on a server's address) **sends it to the server** first, because a phone has no
path the server could read: up to 2 GB, one file at a time, kept in the server's data folder (`tmp/uploads`, readable by the
account that runs the server and no other) until the plays have been added, and then deleted (one that was never used is taken
away when the server starts, and when a later upload comes more than six hours after it). *It is already on the server: give its
path* is still there for a file that was copied over the network. Importing twice adds nothing twice and every import of plays
can be undone; what you saved is a picture of one day, so a newer one replaces the older. Of each play the app keeps its time,
how long it lasted, the names of the song, artist and album and the song's Spotify ID; not the account name, the addresses,
the devices or the rest of the account's files. Sending the plays to
your ListenBrainz account is optional and resumable. Plays you make in the app are sent to ListenBrainz in the
background (Settings, Accounts) when you have saved a token: they are kept and retried if you are offline, and a rejected
token is reported instead of retried forever.

### What to get next (Discover, What to get)

The list answers "which albums should I add so that the songs I actually play are here?". It reads the listening history
(imported from Spotify, and what you play in the app) and compares it with the library:

- A play counts when it lasted 30 seconds or more (the length Spotify counts a stream from), or when its length is not known;
  skipped songs do not count. Songs, albums and artists are compared by name without case, accents or punctuation, and with
  *(Remastered 2009)*, *(Deluxe)* and *(feat. ...)* left off, because Spotify's names and the files' tags differ in exactly
  those ways. A song is yours if the library has a song of that name by that artist on any album.
- An album brings in all of its songs at once, so the list takes the album that would add the most plays that are not in
  the library, then the one that would add the most of what is then left, and so on. A song that is on a studio album and on
  a compilation is counted once. Each line says what the album would add as a share of everything you play, and the top of the
  tab shows how much of what you play you would have after the top 10, 25, 50, 100, 250 and 500.
- **Broad** (the default) takes an artist's second album at half its worth and the third at a quarter, so fifty albums reach
  many artists; **Most played** takes them as they are. The period can be all time, the last three years or the last year.
- A liked song counts as three more plays and a saved album as eight (choosing says more than playing). Both come from the
  account data. They are the only part of the account data that is used.
- *I have this* and *Not interested* leave an album out of the list from then on (Set aside, at the bottom, brings it back).
- **Copy the list** puts the list in the clipboard as text, and **Spreadsheet** saves it as CSV: names and counts only, with no
  account, address or time of day, so it can be pasted into a message to someone who is helping choose.

Nothing is downloaded: each album has links to MusicBrainz, Bandcamp and YouTube, to listen first and buy what you love.

### The DJ (Home, DJ)

Start it from Home, or switch **DJ** on above the queue (Now Playing, Up next) to carry on whatever is playing: when three songs are left it adds ten more, chosen from what you play. Each song says why on Now Playing and under it in the queue. Every reason is a number counted from your history, never text made up.

- **Sets.** Until 0.31.0 the DJ chose one song at a time, each the best of what was left: every song was a good choice and the queue as a whole had no shape. It now plans a programme of sets of three to five songs, each with an idea that has a name and a count:
  - *From the album “X”*: the album in its own order (the order the artist chose, which 0.30.0's tracklists give when the tags do not): from the first song while you have played fewer than a third of its songs, from the song that ranks best once you know it. Only albums of four songs or more.
  - *More of Artist*: songs of one artist from more than one album, ones you know and ones you do not. *More Rock* and *From the 1990s*: a genre or a decade, by different artists.
  - *Played together*: what you played within twenty minutes of the song that is playing. *Back to 2019*: the songs you played most in one year and have not played for 180 days or more. *Just added*: songs added in the last thirty days that you have not played.
  - A set is never of the type of the one before it, and a theme (this album, this artist, this genre, this decade) is not used again inside eight sets. A set of an artist you have not heard in the last twelve songs counts for a little more, and so does one of another genre than the set before it. What you played lately rests: a song played just now loses 2.5 points of its score, its artist 1.2, and what is lost halves with every three days since, so a day of music does not begin as the one before did.
  - The slider decides which kinds of set it leans to (an artist's run at Familiar, new additions at New to you) and, as before, how many songs are of each kind; the set that leaves the shares nearest to what the slider asks for counts for more.
  - Each song says which set it is in, which song of the set it is, what was counted for the whole set ("You have played 3 of its 12 songs") and what was counted for the song. Switch **Play in sets** off (Settings, DJ) for one song at a time.
  - A set is finished, so a top-up can bring up to four songs more than the ten asked for. Where there is nothing to make a set of (a library of a few songs), the DJ chooses one song at a time, as it did.

- **What goes with what is playing.** The last three songs of the queue steer the next ones: songs you played within twenty minutes of them in earlier sittings, songs of the same genre and the same years, and what you play a lot (the song, and its artist).
- **Familiar, Mixed, New to you.** Songs are of three kinds: *played lately*, *to rediscover* (played, but not for 180 days or more) and *never played*. The slider is the share of each: 75, 20 and 5 percent at Familiar, 50, 25 and 25 at Mixed, 15, 25 and 60 at New to you. The shares carry on from one top-up to the next, moving the slider changes what is waiting, and a kind the library has none of gives its share to the others.
- **Time of day.** A song you mostly play around this hour of the day, by the clock of the device you listen on, weighs more.
- **Skips.** A song you leave inside ten seconds is not offered for three days and weighs less for weeks after; one you leave between ten and thirty seconds counts half. Its artist weighs a little less for the next three hours. Only the song and when you left it are kept (Settings, DJ, forgets them).
- **Never** the same artist twice in a row (a set of one artist or of one album is a run of it, and the next set is of another), no more than a third of any thirty songs from one artist, and no song twice inside sixty. A library too small for that repeats sooner.

It reads the history in the app's own database, so it works the same on a server, and nothing is sent anywhere. How much each of these weighs is judgment, not measurement; the numbers are in `musictoolkit/recommend/dj.py`.

### The DJ's voice (Settings, DJ voice)

The DJ can say a few words before one song in four: *Up next: Glacier, by Aurora Vale. You played it 41 times in 2023 and not since March.* The words are a clip of their own in the queue, right before the song they are about, so the music is never cut and nothing waits for them. It is off until the server is told which program makes the sound (`[voice] speak_command` in `config.toml`), and then it is switched on, on each device, in *Settings, DJ voice*, which also has *Try it now*: it makes a clip of a made-up song, plays it, and says how long the voice (and the model, if there is one) took.

- **What it says is only what was counted.** The sentence is built from the song's title and artist, read from the library (not taken from the page), and the reason the DJ gave for choosing it. Nothing is made up.
- **A small model may put the same facts in other words**, if one is running on the server (`[voice] model_url`; llama.cpp's server, with a model of 1.5 billion parameters or less, is what a Raspberry Pi 5 with 8 GB can run). Its answer is read before anybody hears it and thrown away, and the DJ's own sentence said instead, if it has a number or a number in words that was not in the facts, a name or a place that was not in them, a character that is not a letter, a digit or ordinary punctuation, an address, or if it does not say which song. A model that is slow, not running or silly costs nothing. The checks stop invented numbers and names; they cannot stop a wrong use of right words (a model could say *this week* for *in 2023*), which is why the model is off unless you ask for it.
- **Never in the way.** A clip is asked for while the songs before it play, made by the voice program in the background at a low priority (one at a time, `nice -n 10`), and kept in `cache/voice` (the oldest are thrown away over `cache_mb`). A clip that is not ready when its turn comes is not played. A clip is said only if the song that follows it is the one it is about: if that song was taken out, or the queue was shuffled or moved, it is passed over. *Previous* does not go back to it, and the queue does not count it among the songs. It is not a listen: nothing is written in your history for it.
- **On Windows**, in the desktop app, the same settings work in its `config.toml`: a program's path is written as it is (a backslash is part of a path there, not an escape), in double quotes if it has spaces, and the program runs at below-normal priority instead of under `nice`.
- **Where it is set up** (the program, a voice, the optional model, the settings and what goes wrong) is in [`packaging/linux/README.md`](packaging/linux/README.md#the-djs-voice-0200). It has been run against a stand-in for the voice program and for the model's server, in Chromium, not with a real voice, a real model or an iPhone.

### The Jam (Home, Jam; on a server)

A Jam is for a car or a room: everyone adds songs from their own phone, and the music plays on yours. It is offered where the app runs as a server (`mtk serve`, on a Raspberry Pi) and
nowhere else, because the page that guests open has to be published by Tailscale Funnel.

- **Start it on the road, with no terminal.** *Home, Jam, Start a Jam.* The app brings the guests' page up, has Tailscale Funnel publish it, and shows a code, a picture to scan with
  a phone's camera, and a link to copy or share. *End the Jam* takes it off the internet again; so does the server stopping, and so do twelve hours.
- **One line, once, at home.** The user the server runs as has to be allowed to change Funnel (`sudo tailscale set --operator=mtk`), and Funnel has to be approved for the server
  in a browser (a link the app shows). *Settings, Jam, Try it now* does a whole round and says what is missing. Every refusal says what to do about it, with the command to copy.
- **What a guest can do:** see what is playing and what is next, look a song up (titles, artists and albums, twenty results), ask for one (three waiting at once), vote to skip, leave.
  A guest gets no audio, no covers and no files. A skip needs most of the guests who are there; you can always skip.
- **What you can do:** add their songs straight away, or say yes to each; take a guest out; end it. The guests' songs go in after the song that is playing and after their earlier
  songs, so they come in the order they were asked for; the queue says who asked (*Added by Mia*), and they wait for their turn when you play something else.
- **What is on the internet:** one small web app of its own (`musictoolkit/jam/gateway.py`), with no cookie and no way into the app or the library, answering only to the server's
  name, with limits on how often a guest may ask and on wrong codes. The code is eight letters and digits. The app itself stays inside your tailnet.

The setup, the settings (`[jam]`), what goes wrong and what each message means are in [`packaging/linux/README.md`](packaging/linux/README.md#a-jam-passengers-add-songs-from-their-own-phones-0190).
It has been run against a stand-in for the `tailscale` command and in Chromium, not on a real tailnet or an iPhone.

### Keyboard

| Key | Action | Key | Action |
|---|---|---|---|
| `Space` | Play / pause | `M` | Mute |
| `←` `→` | Seek 5 s | `S` / `R` | Shuffle / repeat |
| `Shift` + `←` `→` | Previous / next | `Q` | Queue |
| `Shift` + `↑` `↓` | Volume | `N` | Now playing |
| `/` | Search | `L` | Favorite the current song (or station) |
| `P` | Mini player (open or put away) | | |

In a table of songs, Tab reaches the table once (its column headers are the next stops, `Enter` sorts):

| Key | Action |
|---|---|
| `↑` `↓`, `Page Up` `Page Down`, `Home` `End` | Move through the songs; the one you land on is selected |
| `Shift` + those | Select a range |
| `Ctrl` + those | Move without selecting; `Ctrl` + `Space` selects or deselects the song you are on |
| `Ctrl` + `A` / `Esc` | Select all / clear the selection |
| `Enter` | Play the song |
| `Menu` or `Shift` + `F10` | The song's menu (`↑` `↓` `Home` `End` move, `Enter` chooses, `Esc` closes) |
| `0` – `5` | Rate the selected songs (`0` clears the rating) |
| `Alt` + `↑` `↓` | Move the song up or down a playlist; with a song's play button focused in the queue, up or down the queue |
| `Delete` | Remove the selected songs from a playlist |

In dialogs `Tab` stays inside the dialog and `Esc` closes it, putting the focus back where it was. Tabs (such as Lyrics, Up next, Sound)
are one stop: `←` `→` `Home` `End` move between them.

### Accessibility

What is checked, on every build, in a real browser (`tests/e2e/test_accessibility.py`):

- **axe-core** (WCAG 2.0 and 2.1 A and AA, the 2.2 AA rules and axe's best practices) finds nothing on any of about 40 screens
  and dialogs, in both themes: names and roles, headings and landmarks, colour contrast, size of what can be clicked.
- **Keyboard**: the first stop is a skip link; a dialog takes the focus, keeps it and gives it back; menus and the song table are
  driven by the arrow keys; tabs follow the usual pattern; a change of page moves the focus to the page and says its name;
  every stop on the home page shows where the focus is; nothing in the song table is reachable only by mouse (rating, menu,
  sorting, reordering).
- **System settings**: *reduce motion* (no visualizer, no smooth scrolling, no looping animations), *more contrast*, and Windows
  high-contrast themes (selection is shown by an outline, not only by a colour).

What these cannot say is what a screen reader reads aloud, or how the app feels with one. If something is awkward, that is a bug:
please report it.

## Command line

The same backend ships as `mtk` for scripting. Every command that changes files
defaults to a dry run; pass `--apply` to execute.

| Command | Purpose |
|---|---|
| `mtk dashboard [--port N]` | Start the UI (what the desktop app runs). At a terminal it prints the link that includes the per-launch token; anywhere else (a log, a service's journal) it prints no token |
| `mtk serve [--host H] [--port N]` | Run the app as a server for other devices until stopped (see Server mode). Needs `[server] allowed_hosts` to listen beyond this computer |
| `mtk token [--url https://NAME]` | Show the server's token, or the link to open once on each device |
| `mtk backup now \| list \| check FILE \| restore FILE [--yes]` | Copies of the database: make one in every folder now, list them, say whether a copy is sound and what it holds, put one back (it says what it would do unless `--yes`, and keeps what the database held) |
| `mtk library reroot --from D:\Music --to /srv/music/library [--apply] [--update-config]` | Tell the database where the library is now after it was copied (dry run unless `--apply`; a copy of the database is kept) |
| `mtk scan <path> [--force]` | Scan a folder into the library database. A folder that is not there, or is empty while the library has songs in it (a drive that is not mounted), is refused unless `--force` |
| `mtk tag <path> [--apply]` | Enrich sparse tags via MusicBrainz (the app's Fix missing tags page does this with review and undo) |
| `mtk organize <path> [--apply]` | Move/rename into the canonical folder scheme (the app's Organize files page adds preview and undo) |
| `mtk dedupe [--apply] [--content-hash]` | Detect and quarantine likely duplicates, keeping the best copy of each |
| `mtk devices` | List removable volumes |
| `mtk import-playlist <path> [--name NAME]` | Import an M3U/M3U8 playlist |
| `mtk sync <target> [--playlist X \| --tag X \| --min-rating N \| --all] [--apply] [--prune]` | Copy a selection onto a device (the app's Devices page adds a preview, progress and confirmation) |
| `mtk import-spotify <zip_or_folder> [--submit-listenbrainz]` | Import Spotify's Extended Streaming History (the app's Import Spotify history page walks through it) |
| `mtk recommend [--source listenbrainz\|lastfm\|both] [--limit N]` | Fetch new-music recommendations |
| `mtk review` | Triage pending recommendations |

## Where things live

`~/.musictoolkit/` (`%USERPROFILE%\.musictoolkit\` on Windows)

- `config.toml`: settings (edited from the app's Settings page)
- `data/library.db`: the library database (SQLite): the ratings, favorites, play history and playlists are only here
- `backups/`: copies of the database, `library-YYYYmmdd-HHMMSS.db`, one a day and the newest 7 kept (see *Copies of the database*); `library-before-restore-…db` is what the database held before a restore
- `cache/art/`, `cache/radio/`, `cache/podcasts/`: cached pictures (safe to delete)
- `cache/discs/`: the temporary copy of the song being ripped, and the converted songs of a music CD being burned (empty unless a rip or a burn is running or was cut short)
- `cache/convert/`: the temporary WAV of a song Windows decoded for a conversion, removed as soon as that song is done (empty unless a conversion is running or was cut short)
- `logs/`: `musictoolkit.log` (the app), `backend.log` (startup output) and `updater.log` (update checks)

## Copies of the database

The ratings, favorites, play history, playlists, followed podcasts and saved stations live only in `data/library.db`. The songs can be copied over again from
anywhere; these cannot. So the app copies the database by itself, and is careful about what a copy is:

- **When, where, how many.** `[database] backup_hours` (24) is how old the newest copy may get; a minute after the app starts, and then every minute it looks, it
  makes a new one if none is that new. The age is the date of the file, so restarting the app does not start the count again, and `0` turns the copies by themselves
  off (the Settings button and `mtk backup now` still make one). A copy goes into `backups/` next to `config.toml` and into every folder of `[database] backup_folders`
  (`["D:/Backups"]`, or on a server the music drive: the database is on the system disk, and a copy on the same disk does not survive the disk). Each folder keeps the
  newest `backup_keep` (7) copies and nothing else in it is touched. A folder that is not there (a drive that is not connected) is skipped and said in the log, never made;
  when the drive is back, it is given the newest copy as it is, within the hour (a minute after the app is started).
- **Whole and checked.** A copy is made with SQLite's own online backup, so it holds what the app has written and the app goes on working while it is made. It is looked over
  (`PRAGMA quick_check`) before it is given its name, written under another name and renamed (a power cut leaves no half-copy that looks whole), and a copy that goes
  to another folder is read back and compared. It is one file by itself, and it holds what you listened to, so on Linux and macOS it is readable by its owner and the
  group and not by everyone on the computer.
- **How big.** A copy is the size of the database: 96 MB for a library of 100,000 songs and 300,000 plays (the one `scripts/perf_synthetic.py` makes), which takes
  0.6 s to copy into two folders on the machine it was tried on. Seven of them in each folder are 7 times that.
- **Looking at them.** Settings, Data, lists each folder (how many copies, how big, how long ago the newest was made), says when a folder has had no new copy for three
  times `backup_hours` and what went wrong the last time. `mtk backup list` says the same in a terminal; `mtk backup check FILE` says whether a copy is sound and what it holds
  (songs, plays, playlists, favorites). A server's `/healthz` has `"backups": "ok"`, `"off"` or `"overdue"` (and is `degraded` when overdue), for a monitor.
- **Putting one back.** Stop the app. `mtk backup restore FILE` says what it would do and changes nothing; with `--yes` the copy becomes the database. A copy that is damaged,
  is not this app's database, or was made by a newer version of the app is refused. What the database held before is first kept as `library-before-restore-…db` beside
  the copies (pruning never takes it away), so a restore can be undone by restoring that. Start the app again: it keeps some of what it has read (statistics, mixes) until it is.

## Server mode (a Raspberry Pi, or any Linux computer)

`mtk serve` runs the same app without a window, so that the phone, the tablet and the PC all use one library that lives on a small computer with a
drive attached. The step-by-step guide, the systemd service and an example config are in [`packaging/linux/`](packaging/linux/README.md). In short:

- **Where it listens** is `[server] host` and `port` in `config.toml` (`127.0.0.1:4533` unless you say otherwise). It **refuses to start** on any
  other address unless `[server] allowed_hosts` lists the names the devices reach it by (`musicpi.local`, a Tailscale name, an IP address): a request
  that names anything else gets `403 forbidden host`, which is what stops a web page on another site from using the app through your browser.
- **The token** is `MTK_TOKEN` or the file `server.token` next to `config.toml` (made at the first start, readable by its owner only, never printed).
  `mtk token --url https://NAME` shows the link to open once on each device; the device then stays signed in for `[server] login_days` (90). The cookie is
  `HttpOnly` and `SameSite=Lax` (Strict leaves a cookie out of a page opened from an icon or from a link in another app, and the device would be asked for a token
  it already gave), and Secure when a proxy on the same computer says the page came over https (`X-Forwarded-Proto`); `/api` refuses a link followed from another
  site, and any request that changes something, that the browser says a page of another site (or of another name under the same domain) made, whatever cookie
  it carries. A web app on a Dock or Home Screen is a browser of its own, and WebKit's bug tracker has reports of
  such apps starting without the cookies they were closed with, so the app also keeps a key in that browser's storage (made from the token and the day it ends, good
  only at one address, where it is exchanged for the same cookie): a device whose cookie is gone signs itself in again before anyone is asked, and *Sign out of this
  device* in Settings throws the key and the cookie away. A browser that has only the address (or whose cookie ended and has no key) gets a page with a box for the
  token (`mtk token` prints it) and a fold-out, *Why does it ask for the token?*, that says what the request carried; eight wrong tokens or keys in a minute make
  the server refuse all of them for the rest of the minute. Neither the token nor the link is ever written to a log.
- **Sign in with Tailscale** (no token on any of your devices): `tailscale serve` tells the app which Tailscale account a request came from, and `[server]
  tailscale_logins = ["you@example.com"]` lists the accounts the server signs in. A phone or a Mac that opens the server's `https://NAME.ts.net` address is
  then in, with no sign-in link and no pasting; it keeps a cookie that is good only while its account is on the list and the token is the same, so taking an
  account off the list signs its devices out on their next request. It needs `host = "127.0.0.1"` (the server refuses to start otherwise: on any other address
  a program on the network could write the header and be anyone), and a page of another site cannot use the identity of the person whose browser it runs in (the
  browser says where a request came from; a browser too old to say is not believed). A request that came through Tailscale Funnel (the public internet) is
  refused outright. The sign-in page shows which account Tailscale sees and the line to add; Settings, *How this device signs in*, says how a device got in.
- **`/healthz`** answers without a token with the version, whether the library folders are there (`ok` or `degraded`) and whether the copies of the database are
  being made (`"backups": "ok"`, `"off"`, or `"overdue"`, which also makes the status `degraded`), for a monitor (`HEAD` works too, here and on every page and song).
- **Copies of the database** are made by themselves (see above); on a server, put one more place for them on the music drive with `backup_folders`, and see
  [`packaging/linux/`](packaging/linux/README.md) for the folder to make, `mtk backup`, and how to restore on the Pi.
- **A file that is only tags** (an MP3 with no audio frames, an empty file) is found by the scan, listed with a **No audio** mark and counted apart from errors,
  and is left out of queues, mixes and what is copied to a device, instead of being a traceback in the log and a "can't play" at every shuffle.
- **A drive that is not mounted** is never taken for "every song was deleted": a scan skips a library folder that is not there, or is empty while the
  library has songs in it, and playing a song whose drive is gone answers *503* and keeps the song. `[server] rescan_hours` makes the server look
  for new songs by itself.
- **Moving a library over** from a Windows PC: copy the music with `robocopy ... /COPY:DAT` (it keeps the dates), copy `library.db`, and run
  `mtk library reroot --from C:\Users\you\Music --to /srv/music/library --apply --update-config` (`--from` is the folder as the database has it; if no song
  is in it the command says where the songs are). Every song keeps its number, rating, plays and playlists, and the next scan finds the songs unchanged and
  reads no tags.
- **On a phone or a Mac** the same address is the app: open it in Safari, sign in once, and add it to the Home Screen (iPhone, iPad) or the Dock (Mac, Safari
  in macOS Sonoma or later; Chrome and Edge have *Install*). It then opens from its own icon and stays signed in. A phone needs Tailscale (see the guide),
  and `tailscale serve` for the `https` address a phone asks for. Settings, *Use it on your phone or Mac*, has the address and the steps.
- **Apps that speak Subsonic** (`/rest`): the iPhone and Mac apps made for the Subsonic / OpenSubsonic protocol (Amperfy, play:Sub, Substreamer, Narjo; Supersonic,
  Feishin) can use the server as theirs: type its address, any user name, and the token as the password (or the token as an *API key*; a device that Tailscale signs in
  needs none of it). They browse by artist, album, genre and year, search, stream the original file (with seeking), show covers and lyrics, star, rate and count
  listens (which reach the history, and ListenBrainz if it is on), keep playlists (smart ones can be listened to and not changed from an app), list the radio
  stations, and ask for a scan. A native app keeps the music going with the screen locked better than a web page can, and the ones that have CarPlay and downloads
  for offline listening bring those. What it checks itself against: every answer is held to the schemas the OpenSubsonic project publishes, and a client library of the
  protocol runs against a real server in the tests; **no app on the list has been tried yet**. See [`packaging/linux/README.md`](packaging/linux/README.md).
- **Songs at a lower bitrate**, for a phone on mobile data. A device asks for at most N kilobits a second (the web app: Settings, *Streaming quality*; a Subsonic app: its
  streaming-quality setting, which it sends as `maxBitRate`, and `format=mp3` for an app that cannot play the file's own format). A song bigger than that is converted by
  **ffmpeg** (on a Pi: `sudo apt install ffmpeg`; Settings says when it is missing) to MP3 at a constant 32, 48, 64, 96, 128, 160, 192, 256 or 320 kbps. The first bytes go out
  as they are made, so a song starts at once (several times quicker than it plays); the converted song is kept in `cache/transcode` (`[server] transcode_cache_mb`, 2048, the
  least recently played go first) so that the next time it is a plain file that can be sought in; at most `transcode_jobs` (2) songs are converted at once, at a low priority.
  A song that is within 10% of what was asked for is not converted (that would cost quality and save nothing), nothing is converted unless it is asked for, and whatever goes
  wrong (no ffmpeg, every place taken, a file ffmpeg cannot read) the song is sent as it is stored. Safari asks for the first byte or two of a song before it plays anything and
  wants its whole length in the answer, so a song that is not made yet is held a few seconds and answered when it is whole. `timeOffset` starts a converted song from a time;
  `estimateContentLength` is answered; `format=raw` and `download` are always the file. See [`packaging/linux/README.md`](packaging/linux/README.md).
- **Not yet**: roles (everyone who is signed in, with the token or as a listed Tailscale account, can do everything, including moving and deleting files), a Mac app that needs no
  browser, and, for Subsonic apps, the play queue that follows you from one device to another, bookmarks, podcasts, sharing and the jukebox. Never forward a port from the
  internet to it.

## Security model

The backend only listens on `127.0.0.1`. Because it can read your files and
write tags, every launch generates a random token: the desktop app passes it to
the backend through the environment and signs the window in with it; `/api/*`
refuses requests without it, requests whose `Host` is not a loopback name are
rejected (DNS rebinding), and a Content-Security-Policy confines the page to its
own origin. The window itself can't navigate away or open other sites; links
open in your default browser.

A server (`mtk serve`) listens where you tell it and answers only to the host names you list; its token is the same at every start (kept in a file only its
account can read, or in the environment), its cookie lasts `login_days` and is Secure over https, the service runs as an account of its own that can
write only the music and its data folder, and `/healthz` is the only thing that answers without the token. The token is never printed or logged (the access
log is off; `mtk dashboard` shows its link only to a terminal), a token that was shown anywhere should be replaced as `packaging/linux/README.md` says, and wrong
tokens are counted and, after eight in a minute, refused for the rest of it. The token (or a Tailscale account you listed, behind `tailscale serve` on a server
that listens on its own computer only) is the whole of the protection and there are no roles: keep the app on your own network or a private one, and never
enable Tailscale Funnel (the server refuses what comes through it). A Subsonic app sends its password in the address of every request (that is the protocol), so
`/rest` is for the `https` address of `tailscale serve`, or a network you trust: a wrong password is counted by the same limit as a wrong token (the access log is off, and
the only thing a failure writes to the log is the name of the call), and a page of another site cannot borrow a Tailscale sign-in for it.

## Development

```bash
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev,e2e]"
python -m playwright install chromium                    # only for the browser tests
mtk dashboard                                            # prints http://127.0.0.1:<port>/?token=...
```

The UI is plain ES modules in `src/musictoolkit/web/static/` (Preact + htm,
vendored under `vendor/`, no build step, nothing to `npm install`). The API is
in `src/musictoolkit/web/routers/`.

```bash
pytest                       # unit + API tests (~1 min); browser tests skip if Playwright is absent
pytest tests/e2e             # the UI in real Chromium: playback, queue, tools, shortcuts, radio and podcasts (against fake stations, feeds and directories on this computer), and the accessibility checks (axe-core, keyboard)
python scripts/smoke_frozen.py dist/mtk-backend.exe tests/fixtures   # the frozen backend: first run, scan, organize, duplicates, a fake station and feed
python scripts/perf_synthetic.py                                    # time every screen on 100,000 invented songs and 300,000 plays
python scripts/dj_variety.py                                       # count how varied the DJ's queue is (artists, genres, decades, sets) against a shuffle, on invented songs
cd desktop && npm test       # the desktop shell's logic: updates, tray menu, close button, window position, Open with arguments
```

The helper for phones and players without a drive letter is a small C# program
([`helpers/mtp`](helpers/mtp), .NET Framework 4.8, built with the .NET SDK; Windows only at run time).
The tests use a stand-in that keeps its "phones" in plain folders (`tests/fake_mtp_helper.py`), so they run
anywhere:

```bash
dotnet build helpers/mtp/MtkMtp.csproj -c Release -o helpers/mtp/out        # Windows: the real helper
python scripts/check_mtp_helper.py helpers/mtp/out/mtk-mtp.exe              # starts it and checks the protocol (Windows)
```

The helper for CDs and DVDs works the same way ([`helpers/disc`](helpers/disc)): the tests use a stand-in drive that keeps its discs in plain folders
(`tests/fake_disc_helper.py`, with bad sectors, a drive cache that repeats itself, a disc taken out half way and so on), and a stand-in
MusicBrainz and Cover Art Archive (`tests/fake_musicbrainz.py`).

```bash
dotnet build helpers/disc/MtkDisc.csproj -c Release -o helpers/disc/out    # Windows: the real helper
python scripts/check_disc_helper.py helpers/disc/out/mtk-disc.exe          # protocol, refusals, stopping, a mounted disc image, and the image builder (Windows)
```

Fixtures under `tests/fixtures/` are tiny synthetic MP3s with known tags (plus a
12-second tone for playback tests); no real library or network is needed.
The desktop shell and its checks are described in
[`desktop/README.md`](desktop/README.md).

## Releasing

The version lives in `src/musictoolkit/__init__.py` (`pyproject.toml` reads it)
and `desktop/package.json`; CI fails if they disagree.

```bash
python scripts/bump_version.py 0.3.1   # updates every place the version lives
git commit -am "Release 0.3.1"         # open a PR, merge to main
```

Merging to `main` runs `.github/workflows/build.yml`: unit tests (Windows),
browser tests (Linux), then it builds the frozen backend and the installer,
smoke-tests both (the installer is installed and its window driven), upgrades the
previous release in place and checks the data survived, and, if no `v0.3.1` tag
exists yet, tags the exact commit it built and publishes the installer together
with `latest.yml` and the `.blockmap` (what installed copies read to find and
download the update), with generated release notes. Pull requests run everything
but publish nothing.
