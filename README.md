---
title: Auto Rename Bot
emoji: 🏷
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# Auto Rename Bot

A personal Telegram auto-rename bot for you and your channel admins. Python, **TDLib** (Telegram's own client library, used through
`pytdbot`), ffmpeg for metadata and track clean-up. Built to run in a free Hugging Face Docker Space.

Send a file → it is downloaded, renamed, optionally tagged / trimmed, and sent back (or to your channel).
**The file extension is always preserved.**

## Features

| Area | What you get |
|---|---|
| Renaming | Template naming `{title} {season} {episode} {1episode} {2episode} {3episode} {quality} {year} {codec} {filename} {ext}` (the numbered episodes add zeros in front, see *Naming templates*), a filename parser (anime / movie / series styles), words to strip, illegal characters cleaned |
| Saved formats | **12 auto formats and 12 manual formats** (`/format`). Each has its own template, **caption**, thumbnail, Title / Author / Artist / Audio / Subtitle / Video titles and Keep Audio / Keep Subtitle lists. The **auto format** in use (chosen in the `/start` menu) renames the files you send together (a forwarded batch); a file you send **alone** gets a menu where you tap a manual format or **Autorename**, or `/rename` → pick one → send one file (see *A file or a picture sent alone*). A format can be **copied** to the other kind and **shared** with another user of the bot (see below) |
| One file |  A file you send **alone** gets a menu: your manual formats, **Autorename**, and **Tracks / Check / MediaInfo / DC / Ethumb**, with no `/rename` and no reply. Files that come together are renamed with the auto format as always (see *A file or a picture sent alone*) |
| Rename mode | **Filename** or **Caption**: read the details from the file name or from the message caption (`/mode`) |
| File type | **Same as original / Document / Video / Audio** (`/filetype`). The extension stays the same, except that an **`.mp4` goes out as an `.mkv`** (a real one, see *MP4 files become MKV*) |
| Caption & thumbnail | Caption template: **format it in Telegram like any message** (bold, italic, links, …) and that formatting is kept; the default is the new name in **bold**. Custom thumbnail, automatic video-frame thumbnail otherwise. Every format has its own, and they are edited only on the format's screen in `/format` (the `/start` menu has no Template, Caption or Thumbnail buttons, and a photo you send is never made a thumbnail by itself: its menu has **Set thumbnail**, where you pick the format) |
| Metadata and tracks | **Default metadata** (`/metadata` panel): titles to write into the files, and **Keep Audio / Keep Subtitle**, which keeps only the listed tracks, in your order (stream copy, nothing is re-encoded). A format copies it with one tap: **Apply default metadata** |
| Database Channel | Set `DB_CHANNEL` and `COMMUNICATION_CHAT` and every episode you rename with `/rename` can go on to your **Database Channel** (Yes / No): copied inside Telegram, nothing is downloaded or uploaded again. A manual format's **Channel** option then makes the **channel post bot** publish it there (see *Uploading to the Database Channel*). It first checks whether the episode is **posted already** and offers to replace it (see *Is it posted already?*); with `USERBOT_SESSION` a same-named file in the Database Channel (`.mkv` or `.mp4`) is found by the userbot and swapped in place, whatever the post check says (see *The userbot*). An episode that sits in a post of a **range of episodes** (*Episodes 361 to 380*) never has its link replaced: its file is swapped in place and gets the **English-dub note** (see *Posts of a range of episodes*). After either kind of replacement it asks whether to **notify the channel's subscribers** (see *Telling the subscribers*) |
| Track report | After a **manual** rename the bot reports whether the episode has **English audio**, **Japanese audio** and **English subtitles** (Yes / No each; English subtitles are checked by language, not just "any subtitles", and a *Signs & Songs* track does not count); a file with **English audio** goes to the Database Channel with its file name in bold as the caption, see *Track report* |
| Episode order | `/sequence` → send files in any order → `/sort`: they come back in episode order (season, then episode, then quality), with the **missing** and **repeated** episodes listed. After a batch of renames the bot also offers to do this by itself (**Yes / No / Send more**), and puts the text messages you sent among the files back in their places if you want |
| Inspect | `/check` (what the bot reads from a name and caption), `/tracks`, `/mediainfo` (everything MediaInfo can read, on a **Telegraph page**), `/dc` (the data center a file is stored on) |
| Pictures | `/ethumb` (the thumbnail of a file or video), `/size` (the dimensions of a picture) and `/resize 720 1080` (the picture at exactly that size): reply to the picture. Or just **send the picture**: its menu has **Set thumbnail** (for an auto or a manual format), **Size** and **Resize** (see *A file or a picture sent alone*) |
| Speed test | `/speed`: an Ookla Speedtest from the machine the bot runs on |
| Start banner | Owner command `/smedia`: pick an image or a GIF for `/start` right in the chat. No environment variable |
| Queue | Files are processed **in the order you sent them** (even a forwarded batch), `/queue`, `/cancel`, live progress with speed / ETA and a Cancel button. Made for **big batches** (100+ files): the bot paces itself to stay under Telegram's flood limits, checks every file after sending it, and sends a **report** when the batch is done (see *Big batches*) |
| Access | Owner, admins and guest admins (`/addadmin`, `/deladmin`, `/addgadmin`, `/delgadmin`); everyone else is ignored (and reported to the log channel) |
| Extras | Send results to a channel (`/setchannel`), error log chat (`LOG_CHANNEL`: every error with its full traceback), `/status`, `/stats`, health endpoint for cron pings |
| Speed | **TDLib** (a native library: it splits a file into parts and moves several at once, there is nothing to set) and `uvloop` for the bot's own code. `/status` shows what is active and how many downloads and uploads went through (see *Is it really fast?* below). **Experimental, off by default:** `STREAM_RENAME=1` uploads a big file while it is still downloading (see *Streaming renames*) |

## Deploy on Hugging Face (free CPU Docker Space)

1. Create a Space: **SDK = Docker (Blank)**, hardware **CPU basic**.
2. Upload every file of this project (keep `README.md`, `Dockerfile`, `requirements.txt`, the `bot/` folder).
3. **Settings → Variables and secrets → New secret**, add at least:

   | Secret | Value |
   |---|---|
   | `API_ID`, `API_HASH` | from https://my.telegram.org |
   | `BOT_TOKEN` | from @BotFather |
   | `OWNER_ID` | your numeric Telegram id |
   | `DATABASE_URL` | free Postgres URL (Neon / Supabase). **Strongly recommended**: the Space disk is wiped on every restart, and the settings, formats, thumbnails, `/start` media and Telegraph login live in this database |

4. Wait for the build, then open **Logs**. You should see `@yourbot is online (TDLib 1.8.65 · pytdbot 0.10.1)`, with `, DC n` added once the bot knows its data center. The first start logs in with the bot token and saves TDLib's state in the database, so later starts need no new login.
5. Keep it awake with your cron pinger: `GET https://<user>-<space>.hf.space/health` every few minutes
   (a private Space needs the header `Authorization: Bearer <your HF token>`).
6. Open the bot and send `/start`. As the owner, send `/smedia` to put an image or a GIF on it.

All settings (see `.env.example`): `ADMIN_IDS`, `LOG_CHANNEL`, `MAX_CONCURRENT_JOBS` (1), `MAX_UPLOADS` (1), `MAX_DOWNLOADS` (2), `MAX_FILE_MB` (2000),
`PROGRESS_INTERVAL` (4), `BOT_DC` (the bot's data center, if you know it), `TDLIB_DIR` (where TDLib keeps its files, `/tmp/tdlib`), `TDLIB_LOG_LEVEL` (1),
`SINGLE_FILE_WAIT` (3), `STREAM_RENAME` (0, experimental) and, for the Database Channel, `DB_CHANNEL`, `COMMUNICATION_CHAT` and `CHANNEL_POST_BOT_ID` (8950016484), `CHECK_UPLOADED` (on), `USERBOT_SESSION` (empty = no userbot) and `TRACK_REPORT` (on).
The old `START_IMAGE` setting is gone: use `/smedia`. `SESSION_STRING`, `TRANSFER_CONNECTIONS` and `FAST_TRANSFER` belonged to the Telethon
version and do nothing now (the log says so when one of them is still set).

**Which DC?** Telegram decides a bot's data center when it is created. For a Space in Virginia (US East), a bot on **DC1 (Miami)** is the closest. The bot learns its own DC from the first file it sends (or from `BOT_DC`, if you set it), and `/status` shows it. A file is stored on one DC, and a download connects to that one: the progress message of a rename job shows it beside the stage (`⬇️ Downloading · DC 4`; a streaming rename shows where it goes too, `⬇️⬆️ Streaming · DC 4 → DC 1`, the DC the file comes from and the bot's own), and `/dc` tells it for any file you reply to. A bot's uploads go to its own DC, and TDLib opens twice as many upload connections to DC1, DC3 and DC5 as to DC2 and DC4, so DC1 is also the best DC for upload speed. A bot on the same DC as a file does **not** download it faster: every download goes to the DC where the file is stored, whichever DC the bot is on.

**Is it really fast?** The network and TDLib set the transfer speed; the bot reports what it can see:

* The start-up notice in the log chat (and the Space log) ends with a line like `⚡ TDLib ✅ · uvloop ✅ · no streaming ✅`. A `⚠️` marks the one that is off: `no uvloop` (the bot's own code then runs on the slower standard event loop; TDLib itself is not affected). `streaming ✅` and `no streaming ✅` only say how `STREAM_RENAME` is set, neither is a problem.
* `/status` has a **Speed** section with the same checks plus, since the bot started, how many downloads and uploads there were (and how many renames were streamed).
* When a file is done, the message shows how fast each way went (`⬇ 41.20 MB/s · ⬆ 35.00 MB/s`; transfers under a second show nothing).
* TDLib decides how a file is moved, and there is no setting for it. For a bot (an account without Premium) it uses **2 download connections** per DC with at most 2 MB in flight, and **8 upload connections** with at most 4 MB in flight (4 connections when the bot's own DC is DC2 or DC4). So a download is slower the farther the file's DC is from the Space (the speed is about 2 MB divided by the round-trip time to that DC), and an upload is faster than a download. Only the server can raise these numbers (they are higher for Premium accounts), so the speed you see in the Done message is what this setup gets.

**Streaming renames (experimental, off by default).** Normally a file is downloaded to the disk, then uploaded, so the two times add up. With `STREAM_RENAME=1`, a **big file (over 10 MB) that only needs a new name and caption** is instead uploaded while it is still being downloaded: TDLib is told to upload a file that the bot *generates*, and the bot hands it the start of the original as it arrives. The upload follows the download, so the two take about as long as the slower one. The progress message says `Streaming` and the Done message shows one speed: `⬇⬆ 38.20 MB/s streamed`. `/status` counts them (`Streamed renames`).

It is switched off because this way of uploading has only been tried against a simulated TDLib, never against Telegram itself: turn it on, rename a few big files and watch the log chat before you rely on it. It also keeps **two copies** of the file on the disk while it runs (TDLib's download and the file being uploaded from), so it is tried only when there is room for them (about 2.2 times the file size, plus 64 MB, free in `TDLIB_DIR`).

What streaming does **not** do, because it never has the file to look at (these go the usual way, with no error and no warning):

* a rename with **metadata or Keep Audio / Keep Subtitle** (ffmpeg has to change the file), and an **`.mp4`** (it is made an `.mkv`, see *MP4 files become MKV*),
* **small files** (10 MB or less: nothing to gain), and a file that comes while **the disk is too full** for the two copies,
* a file whose **video / audio details Telegram does not have** (for example an `.mkv` that was sent as a file while the file type is set to video) and a caption that uses `{duration}` when Telegram does not know the duration,
* a video with **no thumbnail to reuse**: streaming sends your own thumbnail (or the format's), else the preview Telegram already has for the original file. The usual way cuts a frame out of the file instead, so a video that has neither is not streamed.

If a stream fails (a connection drops for good, Telegram refuses the parts), the log chat gets the error with its traceback, the Done message says `Streaming didn't work for this file`, and the file is saved and uploaded the usual way, so nothing is lost. `/status` counts those too.

## Commands

| Command | Description |
|---|---|
| `/start` `/help` | Main menu / how to use |
| `/format` `/formats` | Choose **Auto rename** or **Manual rename**, then create, view, edit, copy, share and delete the formats of that kind (12 of each) |
| `/rename` | Pick a **manual** format, then send **one** file to rename with it. Send `/rename` again for the next file. (The auto format is chosen in the `/start` menu.) A file that comes alone gets a menu with your manual formats, so you can skip `/rename` (see *A file or a picture sent alone*) |
| `/sequence` `/sort` | Collect files, then get them back in episode order (see below) |
| `/mode [filename\|caption]` | Where the details are read from |
| `/removewords a, b` | Words/tags to strip from names (`off` clears) |
| `/filetype [same\|document\|video\|audio]` | How files are sent back |
| `/metadata [on\|off]` | Default metadata panel |
| `/settitle` `/setauthor` `/setartist` `/setaudio` `/setsubtitle` `/setvideo` | Default metadata fields (`off` clears). `{lang}` in audio/subtitle titles becomes each track's language |
| `/keepaudio …` `/keepsubtitle …` | Keep (and order) tracks, see below |
| `/tracks` | Reply to a file to list its audio / subtitle track numbers |
| `/check` | Reply to a file to see what the bot reads from its name and caption, and the new name that gives |
| `/mediainfo` | Reply to a file (or send a file with `/mediainfo` as its caption): all its details on a Telegraph page |
| `/dc` | Reply to a file or picture: the data center (DC) it is stored on, and the one the bot is connected to |
| `/ethumb` | Send a file or video (or reply to one with the command): get its thumbnail |
| `/size` | Reply to a picture: how many pixels wide and high it is |
| `/resize <width> <height>` | Reply to a picture, like `/resize 720 1080`: it comes back at exactly that size |
| `/setchannel -100…` | Send renamed files to a channel (add the bot as admin first). `off` returns to the chat |
| `/queue` `/cancel [id\|all]` | Manage jobs. `/cancel` also stops a waiting `/rename`, `/sequence` and the like |
| `/speed` | Ookla Speedtest of the bot's own connection |
| `/status` | Basic bot uptime, ping and version information |
| `/stats` | Users, files renamed, queue, CPU, RAM, disk and network usage |
| `/addadmin id` `/deladmin id` `/addgadmin id` `/delgadmin id` `/admins` `/smedia` | Owner only. A **guest admin** (`/addgadmin`) uses the bot like an admin, but has no **Channel** option in `/formats` and is never asked about the Database Channel after a manual rename. `/addadmin` makes a guest admin a full admin; to turn an admin into a guest admin, `/deladmin` first |

Every menu setting can also be changed with the buttons: tap a field, then send the value. *Back / Home / Close* edit the same message.
The template, caption and thumbnail have no commands and no buttons in the `/start` menu: they are edited on the screen of each format in
`/format` (**Formats** in the `/start` menu). The **Rename** screen only shows the template of your auto format.

### Captions keep the formatting you give them

Write a caption the way you write any Telegram message: select some words and make them **bold**, *italic*, underlined, struck through,
monospace, a quote or a **link**, then send it (the **Caption** button on a format's screen). The bot keeps
exactly that formatting on those words, no HTML needed. For example, with *Watch* in bold, *episode {episode}* in italic and *our channel*
linked to your channel:

> **Watch** {title} *episode {episode}* on [our channel](https://t.me/yourchannel)

Every file then gets that caption with the variables filled in, and the formatting stays on the same words.

* A `{variable}` is always formatted as a whole. Double-tapping `filename` inside `{filename}` selects the word without the braces; the
  formatting still covers the whole variable.
* Besides the template variables, a caption can use `{original} {size} {duration}` (`{1episode}` … `{3episode}` work like in templates).
* A format's screen shows the caption with its formatting, so you can see what was kept.
* HTML typed by hand still works when you don't use Telegram's formatting (`<b>{filename}</b> {size}`). If you do format words, the
  whole message is taken as you see it, so tags typed in the same message are just text.
* Spoilers and custom emoji are not kept: those words come through as plain text. Links, @mentions and #hashtags typed as text
  are found by Telegram itself when the caption is sent.
* The 800-character limit counts what the formatting adds (a link's address counts too).

### Auto formats, manual formats and `/rename`

`/format` (also `/formats`, or **Formats** in the `/start` menu) offers two choices:

* **🤖 Auto rename**: your 12 auto formats. The one in use renames **the files you send me together**, and a single file when you tap **Autorename** on its menu (the single files that come while it is still queued or being renamed join it at once).
* **✋ Manual rename**: your 12 manual formats. You pick one with `/rename` and it renames **one file**.

Tap a choice to see, create, edit, copy, share and delete the formats of that kind. They are two separate lists: each has its own limit
of 12, and a name only has to be free within its own kind.

A format holds a **template**, a **caption**, a **thumbnail**, the **Title / Author / Artist / Audio / Subtitle / Video** metadata titles
and the **Keep Audio / Keep Subtitle** lists. Everything else (rename mode, file type, remove words, target channel) still comes from your
normal settings.

**Choosing the auto format.** In the `/start` menu tap **Auto Format**, then the format to use from now on (the one in use is ticked;
**Edit the one in use** opens it). The first auto format you create is used straight away. If you delete the one in use, the oldest left
takes over; with none, the built-in template `[S{season}E{episode}] {title} [{quality}]` and the bold file name as caption are used.
`/rename` cannot choose an auto format.

**`/rename`** lists your manual formats. Pick one and send a file: it is renamed with that format. **One file per `/rename`**: send
`/rename` again and pick a format for the next one. Files you send together, without `/rename`, go through your auto format; a file that comes **alone** gets a menu first (see *A file or a picture sent alone*).

**Template, caption and thumbnail are edited here and nowhere else:** open the format and tap **Template**, **Caption** or **Thumbnail**
(for the thumbnail, then send the photo). The `/start` menu only chooses which auto format is in use, and its **Rename** screen shows that
format's template. A photo you send gets its own menu (see *A file or a picture sent alone*); it never becomes a thumbnail by itself. With no auto format yet, create one (**Auto rename → ➕ New format**).

**Copy between kinds.** On a format's screen tap **📋 Copy to manual formats** (or **Copy to auto formats**): you get an independent copy,
thumbnail included, in the other list. A name that is taken there gets `(2)` after it, and that list's limit of 12 applies.

A format's **caption** is its own: tap **Caption** and send a template (the same variables and formatting as the caption of your auto format, up to 800 characters).
A format that has no caption of its own sends the **new file name in bold** (`<b>{filename}</b>`), so one format can say
`<b>{filename}</b> · {size}` while another stays plain. **↩ Reset Caption** (or sending `reset`) goes back to the bold file name.

#### Uploading to the Database Channel

Off until **both** `DB_CHANNEL` and `COMMUNICATION_CHAT` are set (the numeric ids, like `-1001234567890`; the names may be written in any
capitals, so `DB_Channel` and `Communication_chat` work too). Then, after `/rename` has sent you the renamed episode, the bot asks:

> 📤 **Upload this episode to the Database Channel?** (episode number and channel shown) **[✅ Yes] [❌ No]**

* **Yes** → the message becomes **Processing…** and the episode is **copied into the Database Channel on Telegram's side** (forwarded
  without the "Forwarded from" line, so nothing is downloaded and nothing is uploaded again). If Telegram refuses that, the same file is
  sent again by its id, which is just as quick. If the upload fails, the message says why and has **🔁 Try again**.
* Then the bot writes this in the **communication chat**, and the **channel post bot** (which is in that chat too) answers it there:

  ```
  File uploaded to the Database Channel
  Episode: 05
  Channel: -1001234567890
  File: [S01E05] Tokyo Revengers [1080p].mkv
  Post: 4821
  Ref: a1b2c3
  ```

  `Episode` is the episode number of the **renamed** file, `Channel` is the **Channel option of the format** that renamed it, `Post` is the
  message of the copy in the Database Channel and `Ref` lets the answers find their way back.
* The channel post bot replies *message received*, waits for the **🔁 Share URL** button to appear on the post in the Database Channel
  (at least 10 seconds), publishes the post in the channel from the notice and replies *post published successfully*, or *publication
  failed* with the reason. This bot reads those replies and **edits the Processing message** with the result: the channel and the link of the
  new post, or the reason it failed.
* If the channel post bot does not answer at all (it is down, or bot-to-bot messages are not enabled), the Processing message says
  **the channel post bot is down or not responding** after 60 seconds. If it answered *received* but never said how it went (15 minutes),
  the message says so too. In both cases the episode is already in the Database Channel.

**No → only the Share URL.** Answering **No** to the upload question does not end it: the bot asks *Upload it to the Database Channel and get the
Share URL?* (**Yes** / **No**). **Yes** copies the episode into the Database Channel, waits for the file store's **🔁 Share URL** button on the
copy (about 15 seconds) and shows the file link in monospace, so you can tap it to copy. If this bot cannot see the button (another bot's
keyboards are not always shown to a bot), it asks the **channel post bot** in the communication chat (`Get the share URL`, with the post id): its
userbot reads the button and replies with the link. **Nothing is published** - the Channel of the format is not used, and the channel post bot makes
no post. If no link can be found the message says why and has **🔁 Look for the URL again** (it does not upload again).

**🗑 Delete post.** The finished *Post published successfully* message has a **🗑 Delete post** button. It first asks, in a message of its own,
*Are you sure you want to delete this post?* (**Yes** / **No**; No just closes the question). On **Yes** the bot writes this in the communication chat:

```
Delete the published post
Channel: -1001234567890
Message: 57
Ref: d4e5f6
```

The channel post bot deletes the post in its channel and from **My posts**, and answers *post deleted successfully* or *deletion failed* with the
reason. **Only after that answer** does this bot delete the episode's copy in the Database Channel (it needs the right to delete messages there),
and the button is removed from the published message (its text stays). If anything fails - the channel post bot does not answer, refuses, or the
copy cannot be deleted - the question message says why and offers **🔁 Try again**; the copy in the Database Channel is never deleted before
the post is gone, and asking again is harmless (a post that is already gone counts as deleted). The buttons carry everything needed, so a
Delete post button keeps working after a restart. The channel post bot only deletes posts it published by itself.

**The Channel option.** A **manual** format has an optional **Channel**: open it in `/format`, tap **Channel** and send the channel id
(`-1001234567890`; a bare `1234567890` or a `t.me/c/…` link works too), **🗑 Clear Channel** or `off` removes it. It is shown only while
uploading is set up, a format that is copied to another user (or to the auto formats) does not carry it, and a format with no Channel
is **only uploaded**: no notice is written, nothing is published. Auto renames are never offered for upload.

**Set-up.**

1. Add this bot to the Database Channel as an **admin who can post**, and to the communication chat (a group, not a channel).
2. In @BotFather → each of the two bots → **Bot Settings → Bot-to-Bot Communication Mode → Turn on**. Without it Telegram does not
   reliably deliver one bot's messages to the other, and the Processing message may end with *the channel post bot is down*.
3. `CHANNEL_POST_BOT_ID` is the channel post bot's id (the default is `8950016484`); only its answers in the communication chat are read.
4. Set the same `DB_CHANNEL` and `COMMUNICATION_CHAT` in the channel post bot (see its README).

Notes: the owner and the admins all get the offer; guest admins (`/addgadmin`) never do, and have no Channel option. A restart while a Processing message is waiting leaves it as it was (the post, if the
channel post bot publishes it, still appears). Two episodes can be in flight at once: every notice has its own `Ref`.

#### Is it posted already? (the check)

For a manual format **with a Channel**, the upload question is preceded by a check. The bot cannot read a channel's posts, so the **channel post bot**
does it; meanwhile the message says *🔍 Checking whether this episode is already uploaded…*. The bot writes this in the communication chat:

```
Check if the episode is already uploaded
Channel: -1001234567890
Title: Black Clover
Season: 2
Episode: 22
File: [S02E22] Black Clover [1080p].mkv
Ref: a1b2c3
```

`Title`, `Season` and `Episode` are read from the **renamed** file name (no season in the name means season 1). The channel post bot answers *message
received*, reads the channel and answers **Episode check finished** with `Found: yes` (and the post: `Message`, `Post` link, `Banner`, `Button`) or
`Found: no`; a post that holds a **range of episodes** also has a `Range: 361 to 380` line (see *Posts of a range of episodes*). It gets the season **only from the banner posts** (`🎬Title : Black Clover Season 2`): the episode posts under a banner belong to that
season, titles are matched loosely, and season 2 episode 22 never matches season 3 episode 22.

* **Not posted** - or the check could not be made, or nobody answered (20 seconds for *received*, 150 for the result): the usual *Upload this
  episode…* question, with a line that says why when there is a reason - unless the userbot finds the same file in the Database Channel, then
  it is the question of the swap (see *The userbot*).
* **Posted**: *♻️ This episode is already uploaded in the channel* (the post, its button and the banner it stands under) with
  **[✅ Yes, replace it] [❌ No]**. **No** works exactly like **No** on the upload question (it asks about the Share URL only).
  **Yes** uploads the episode to the Database Channel with the **default caption** (the file name in bold, not the format's caption) and writes
  this in the communication chat; the channel post bot puts the link of the new copy on that post's button and changes nothing else in the post:

  ```
  Replace the link of the published post
  Channel: -1001234567890
  Message: 57
  Episode: 22
  File: [S02E22] Black Clover [1080p].mkv
  Post: 4821
  Ref: d4e5f6
  ```

  It answers *Post updated successfully* or *Replacement failed*, and the message shows which. **🔁 Try again** repeats it.

Guest admins are never asked. `CHECK_UPLOADED=off` switches the checks off, the userbot's too (the upload question then comes at once, as it did before); it is on by default.
The channel post bot has to be a version that knows the check (its README, *Check if the episode is already uploaded*); an older one never answers and the
upload question comes after the wait above.

#### The userbot: a second check and a second way to replace

Set `USERBOT_SESSION` (a Telethon string session of a normal Telegram account) and every episode you rename gets a **second check**, made **whatever the
first one said** (also when no post has the episode, when the first check could not be made, and for a format without a Channel): the userbot searches the
Database Channel for a file with **the same file name** as the episode you just renamed (a bot is not allowed to search a channel). The name is compared by
its **letters and digits**: capitals, spaces and punctuation do not count, because the apps of Telegram do not show every character of a file name (the app of a
phone shows *Dragon Ball Super: Beerus - E02.mkv* as *Dragon Ball Super Beerus - E02.mkv*, so the name you read is not always the name the file has). It does
so **with `.mkv` and with `.mp4`**, and one hit with either extension is enough: the renamed *One Piece - 0002.mkv* is looked for as *One Piece - 0002.mkv* and
as *One Piece - 0002.mp4*, and an old *….mp4* of the same name is the file that is replaced. The search is Telegram's own (`messages.Search`, like the search
box of the app): nothing is indexed and no history is read through, so a channel with 7 000 messages and one with 70 000 are searched the same way, and a file
of **any age** is found (one uploaded long before this bot was added is found as well as one of yesterday). Every search is written to the log (*userbot: …*:
the file that matched and where, or the queries that were made, how many hits each had and the names of the first hits), so a file that was not recognised
can be told from one that was not found.

**More than one file of that name.** When the Database Channel has the file more than once (uploaded twice, or once as *.mkv* and once as *.mp4*), the userbot
finds **all of them** and the question says so (*The same file is in the Database Channel 3 times: message 40, message 25 and message 9*, and *Do you want to
replace all 3 of them…*). **Yes replaces every one of them**, newest first, with the same file and the default caption. They are looked for **again when Yes is
pressed**, so a file that was uploaded after the question is replaced too. A file that cannot be replaced does not stop the others: the message lists what was
replaced and what was not, with the reason, and **🔁 Try again** goes through all of them once more (a file that is done stays as it is).

| Posted in the channel? (first check) | Same file name in the Database Channel? (second check) | **Yes** does |
|---|---|---|
| yes | yes | **The swap.** The renamed episode is sent to the userbot account's chat with this bot (Telegram points to the file it has: nothing is uploaded again), the userbot replaces the file of that Database Channel message (of **each** of them when the file is there more than once) **in place** with it and sets the **default caption**. The message keeps its id, so the link on the post stays valid; the post is not touched, and the channel post bot hears of it only if you then choose to notify the subscribers (see *Telling the subscribers*) |
| yes | no (no such file, no userbot, or the userbot could not look: the message says why) | **Replace the link**, as above: upload as a new post, the channel post bot swaps the link of the button |
| no (or not asked: no Channel, no episode number; or the first check could not be made) | yes | **The swap**, the same one. The question reads *♻️ This file is already in the Database Channel* (no post is spoken of: none is known), and the channel post bot is told nothing; **No** works as above |
| no (as above) | no (no such file, no userbot, or the userbot could not look: the message says why) | the usual *Upload this episode…* question |
| yes, in a post of a **range of episodes** | yes | **The swap**, and the file also gets the **English-dub note** (see *Posts of a range of episodes*). The link of a range is never replaced |
| yes, in a post of a range of episodes | no (as above) | the usual *Upload this episode…* question, with a line that says the link of a range is never replaced |

The message of the swap says which file is replaced (with a link to it; with several: how many, and which), shows the steps (*sending the file to the userbot's chat*,
*the userbot is replacing the file*, or *the files (2 of 3)*) and ends with *Replaced in the Database Channel*; if it fails it says why and offers **🔁 Try again**
and **📎 Replace the link instead** (when some of several files were replaced it says *Not all the files were replaced* and names each one that was not).

**Set-up of the userbot**

1. Make a session string with the **channel post bot's session generator** (it prints `USERBOT_SESSION=…`). Use **a separate string for this bot**:
   Telegram revokes a session that two programs use at the same time (the log and the message then say `AUTH_KEY_DUPLICATED` / *revoked*). Running the
   generator again with the same account makes another string.
2. Put it in the environment as `USERBOT_SESSION`. Nothing here makes a session; Telethon is in `requirements.txt` and is only imported when this is set.
3. The account has to be an **admin of the Database Channel with the "Edit messages of others" right** (the creator has it) and has to have **started
   this bot once** (`/start`): the bot cannot write to an account that never did, and the swap goes through that chat.

Notes: the second check relies on Telegram's search by file name in the channel: it searches for the name with each extension (`.mkv`, `.mp4`; then
the bare name) and collects **every** file with that exact name (or its `.mkv` / `.mp4` twin) that these searches find, newest first. A user account cannot set
inline buttons, so after a swap Telegram may take the file store's **🔁 Share URL** button off that message; the link still works and the result message says so
when it happens. Without `USERBOT_SESSION` nothing changes: a posted episode always gets the replace-the-link way and nothing is searched in the Database Channel.

#### Posts of a range of episodes (the English-dub note)

Some channels do not post an episode at a time: a post holds a **range** (*Episodes 361 to 380*, one button *Download Episodes 361 to 380*), and only the
first episodes may be dubbed in English; the rest are Japanese with English subtitles. For an episode that is only in such a post the channel post bot
answers the check with one more line, `Range: 361 to 380` (a post of one episode never has it). The post is found the way every post is (by the banner, the
season and the episode); then:

* The link of a ranged post is the link of the **whole range**, so it is **never replaced**. The question is the same one (*♻️ This episode is in a post of a
  range of episodes*, with the range and the file or files of the Database Channel), **Yes** swaps the file of the Database Channel **in place** (the same
  swap as above, every file of that name) and there is no *Replace the link instead* button. The post is not touched.
* The swapped file gets a caption of its own: its **name in bold**, a blank line, and the **English-dub note, in bold**:

  > **[S01E1155] One Piece [1080p]**
  >
  > **Only 1155 episodes are available in English dub as of now. When new English-dubbed episodes come out, they will be uploaded.**
  >
  > **The below 👇 episodes are Japanese with English sub**

  The number is the episode of the file ("08" is 8). The words are `DUB_NOTE` in `bot/dubnote.py`.
* The note is on **one episode only, per channel**: the newest one that was replaced. Replace another ranged episode of that channel and the file that had the
  note gets its **default caption** back (its name in bold; the userbot changes the caption only, the file stays) while the file just replaced gets the note:
  replace 1155 and then 1156 (or 1160), and 1155 is its name again while 1156 (or 1160) has the note. An **older** episode (1155 after 1160) gets the default
  caption and the note **stays** where it is, because the note says how many episodes are dubbed and that belongs to the newest one. Seasons count first
  (season 2 is newer than season 1, whatever the numbers of the episodes). The same episode replaced again keeps the note.
* Where the note is, is remembered **for each channel of the channel post bot** in the table of settings of the database (the key `dubnote:<channel>`), so
  a restart does not lose it. A file that the note could not be taken off (Telegram refused, a timeout) is said in the result and tried again with the next
  replacement; a message that is gone is forgotten. Two replacements at once go one after the other (*Another episode is being replaced first…*).
* The result says what happened to the note (*📝 The English-dub note moved here from episode 1155 (message 300)*, *… stays on episode 1160 (message 330): this
  episode is older, so its file has the default caption*). The usual question about notifying the subscribers follows it, and the channel post bot replies to
  the post of the range.
* **No file of that name in the Database Channel** (or no userbot, or the userbot could not look): there is nothing to swap and the link is not replaced, so
  the usual *Upload this episode…* question comes with a line that says so (*This episode is in a post of a range of episodes (361 to 380), whose link is
  never replaced. …*).

The channel post bot has to be a version that sends the `Range:` line (its README, *Posts of a range of episodes*); an answer without it is a post of one
episode, and everything works as before, with no note.

#### Telling the subscribers after a replacement

When an episode was **replaced** - its link on the post (*Link replaced*) or, with a post that has the episode, its file in the Database Channel
(*Replaced in the Database Channel*) - the bot asks in a message of its own, under the result:

> 🔔 **Notify the channel's subscribers?** (the file, *Season 2, episode 22 was replaced*) **[✅ Yes, notify them] [❌ No]**

* **Yes** → the message shows *Processing…*; the bot reads the file name of the file in the Database Channel and writes this in the communication chat.
  It does not have to know the post: the **channel post bot finds it** in the channel by these details, the way it does for the check:

  ```
  Announce the replaced episode
  Channel: -1001234567890
  Title: Black Clover
  Season: 2
  Episode: 22
  Notify: yes
  File: [S02E22] Black Clover [1080p].mkv
  Ref: 9a8b7c
  ```

  `Channel` is the Channel of the format; `Title`, `Season` and `Episode` are read from the **renamed** file name (no season in the name means season 1).
  The channel post bot answers *message received*, then **Notice sent successfully** (with the post it replied to and the notice) or **Notice failed**
  with the reason (for instance: no post has that episode). The message shows which, and **🔁 Try again** repeats it.
* The notice is a **reply to the post** of the episode in the channel, so the subscribers get a notification; its words are the channel post bot's
  (`REPLACED_NOTICE` there). A channel has **one notice at a time**: it is deleted when something new is posted in that channel, or when another episode
  of it is replaced. The channel post bot does that itself for a post it publishes and for a link it replaces; a file swapped here never reaches it, so:
* **No** after a replaced link: nobody is notified and nothing is written. **No** after a swap writes the same message with `Notify: no`: nothing is
  posted, and the channel post bot only deletes the channel's earlier notice (it answers *Notice cleared*, or *Notice failed* when the old one cannot be
  deleted; **🔁 Try again** repeats it).
* The question is **not asked** when no post is known to have the episode (a swap of a file that no post has), when the file name has no title or no
  episode number, or when the replacement failed (with several files: when any of them was not replaced); guest admins never get it. The channel post bot has to be a version that knows
  `Announce the replaced episode` (its README); an older one never answers and the message says it is down or not responding after 60 seconds.

#### Track report

After you rename an episode **manually**, the bot sends a small report of the renamed file, right after the file and **before** the check / upload question:

> 🎧 **Track report** (the file name)
> English Audio: ✅Yes
> Japanese Audio: ❌No
> English Subtitles: ✅Yes

A track is in a language by its **language tag** (or, when it has none, by the language named in its title, like `English [Dub]`). **English Subtitles is Yes only for
a subtitle track that is English** - a file with Spanish or French subtitles, or subtitles that name no language, answers **No**, not Yes. A
**Signs & Songs** track (also written *Signs and Songs*, *Signs/Songs*, *Songs & Signs*, *S&S* ...) does not count as English subtitles either, because it
only translates the on-screen text and the songs: a file whose only English subtitles are that track answers **No**, and one that has a full English track
as well answers **Yes**. The tracks are
read from the file the bot has just renamed (it has the whole file anyway), so **nothing is downloaded again** and the report comes right after the episode.
Only a rename that streams the file (`STREAM_RENAME=1`, which never saves it) has no file to read: its tracks are read from the file as Telegram holds it,
the first 12 MB, or the whole file (up to 700 MB) when the track list is at the end, as in some mp4 files (the message then says *this one needs the
whole file*). A file that cannot be read gets *I couldn't read the tracks of this file* instead of a wrong **No**.
Only videos get the report, guest admins never do, and an auto rename does not either. `TRACK_REPORT=off` switches it off (on by default).

**English audio decides the caption of the copy in the Database Channel.** When the report finds **English audio** (an English dub, or a file with both
audios), the copy that the bot makes there - **Yes** on the upload question, and the upload that only gets the *Share URL* - has the **default caption**
(the file name in bold), not the caption of the manual format you applied. A file without English audio, a file whose tracks could not be read, and a rename
with the report off keep the caption of their format. (Replacing a link or swapping a file uses the default caption in every case, as before.) The buttons of
the question remember it, so a late tap or a restart changes nothing.

#### Default metadata

What you set in `/metadata` (the six titles, **Keep Audio / Keep Subtitle** and the On/Off switch) is your **default metadata**. Its
commands (`/metadata`, `/settitle` …, `/keepaudio`, `/keepsubtitle`) work as before, and:

* **🏷 Apply default metadata** is on the screen of every format, auto or manual, new or old. One tap copies all of your default metadata
  into it, replacing what the format had. It is a copy: changing the default metadata later does not change the format. If your default
  metadata is empty the bot says so and changes nothing.
* An **auto format with no metadata of its own** uses your default metadata while its switch is **On**, as the metadata of auto renames
  always did. Once the format has any metadata of its own, that is what gets written.
* A **manual format** writes only its own metadata (a format with none leaves the file alone). It never uses the default metadata unless you apply it.

#### Sharing a format

Open a format and tap **📤 Share format**: Telegram lets you pick a chat, and the bot puts a card for the format there (a message
"via @yourbot" with a **👁 View format** button). Whoever taps it opens the bot and sees what the format holds (template, caption, thumbnail,
titles, Keep lists) with a **➕ Add to my formats** button: that puts their own copy, thumbnail included, in their own formats of the **same kind**
(an auto format is added as an auto format, a manual one as a manual format). A name they already use gets `(2)` after it, and the
limit of 12 of that kind still applies.

* **Turn on inline mode once:** @BotFather → `/mybots` → your bot → **Bot Settings → Inline Mode → Turn on**. Until then the Share button
  says so instead of opening the chat picker (the bot notices on its own within a minute, or when you tap the button again).
* The page only opens for people the bot serves (the owner and the allowed users). Anyone else is ignored like always, and you get the usual
  "Ignored a message from …" notice with the `/addadmin` hint in the log channel. Add a friend with `/addadmin` first.
* The link shows the format **as it is when opened**, so later edits are included. Deleting the format makes its link stop working;
  copies people already added stay theirs.

### A file or a picture sent alone

You do not have to type `/rename` for one file, nor reply to it to look into it. A forwarded batch comes with only a moment between the files (or as an
album), so the bot can tell it from **one file** on its own: when a file comes and no other follows within `SINGLE_FILE_WAIT` seconds (3 by default), the
bot asks what to do with it, as a reply to the file:

* **✋ Manual rename** (shown when you have manual formats): opens the list of your manual formats, one button each. Tap one and the file is renamed with
  that format; **◀ Back** returns to the menu;
* **🤖 Autorename**: the file is renamed with your auto format (the message names the one in use);
* **🎧 Tracks · 🔎 Check · ℹ️ MediaInfo · 📡 DC · 🖼 Ethumb**: the same as replying to the file with `/tracks`, `/check`, `/mediainfo`, `/dc` or `/ethumb`.
  The answer comes as a reply to the file and the menu stays, so you can go on with another tool or with the rename.

Files that come together are renamed with the auto format at once, as always: the second file of a batch settles it, and the batch goes on as long as its
files come less than `SINGLE_FILE_WAIT` seconds apart. So the **first file of a batch is queued only when the next one arrives** (or after the wait, when it
turns out to be alone). `SINGLE_FILE_WAIT=0` (or `off`) switches the menu off: every file is renamed at once with the auto format, as before.

**After you tap Autorename on a single file, the single files you send while it is still queued or being renamed get no menu: they are queued with the
auto format at once** (no wait, and they join the same sort question). That goes on as long as one of those files is queued or being renamed; when they are all
done, the next single file has its menu again. A manual rename does not start it (the next file may want another format or a tool), neither does a batch you
forwarded together, and a picture sent as a file keeps its own menu.

The menu keeps nothing on the bot's side (the file's own message is in every button), so it still works after a restart. Two quick taps on the same
button do it once, a rename button takes the menu away, and files that you pick from their menus are still queued in the order you sent them.
`/rename`, `/sequence`, `/ethumb` and `/smedia` work as they did: a file that one of them asked for is never held. A picture sent as a file (png, jpg …)
that comes alone gets the picture menu below; a batch of them is renamed like any files.

**A photo** gets its menu at once (the bot never renames a photo):

* **🖼 Set thumbnail** asks **Autorename** or **Manual rename**, then shows your formats of that kind (the auto format in use is ticked). Tap one and the
  picture becomes that format's thumbnail.
* **📐 Size** does what `/size` does: `Dimension Of This Image Is` and the width and height.
* **↔️ Resize** asks for the new width and height (`720 1080`, `720x1080` also works; 1 to 4096 each) and sends the picture back at exactly that size, as a
  reply to the picture. **Back** returns to the menu.

What was done is shown in the message and only what is left stays on the buttons: after **Size** you can still **Set thumbnail** or **Resize**, and after
**Set thumbnail** you can still do **Size** or **Resize**. The picture that **Resize** sends back has one button, **🖼 Set thumbnail**, which works the same
way for the resized picture. A photo with a command as its caption (like `/size`) goes to that command, and a photo that a format is waiting for as its
thumbnail, or that `/smedia` asked for, is taken as before.

### `/sequence` and `/sort`

```
/sequence          start collecting; send the files in any order (up to 1500)
/sort              they come back in ascending episode order
/cancel            throw the collected files away
```

After the last file the bot lists the **missing episodes** (per season, the gaps between the lowest and highest episode found,
e.g. `E04, E07–E09`) and the **episode numbers that appear more than once in the same quality**. Files with no readable episode number are sent at the
end, in the order you sent them, and listed too. The episode comes from the file name, or from the caption when your `/mode` is Caption.
`/cancel` while it is sending stops the sort.

**The order.** Files are sorted by **season** first, then **episode**, then **quality**: `S01E03` and `S01E04` come before `S02E03`, even though
the episode number repeats. The same episode in several qualities goes out smallest picture first: **480p, 720p, 1080p, 2K, 4K**
(576p and the other heights fit in between; 2K is 1440p, 4K and UHD are 2160p). A file that does not say its quality goes after the
others of its episode. Files that tie on all three keep the order you sent them in. Another quality of an episode is a version of it,
so it is not listed under *Repeated episodes*; two files of the same episode **and** quality are.

#### Sort after renaming

You do not have to start `/sequence` for files you are renaming anyway. Once the bot has renamed your files with the auto rename
settings and **your queue is empty**, it asks:

> 🔢 **Do you want me to sort these 100 files now?**  `✅ Yes`  `❌ No`  `➕ Send more`

* **Yes**: the files are sent again in the order above, followed by the missing / repeated report (the same as `/sort`).
* **No**: that batch is dropped. Files you send afterwards are a new batch, and the next question is only about them.
* **Send more**: the bot keeps the batch and waits. When the queue is empty again it asks once more, about **all** of the files.
* **No button pressed** and you send more files: that counts as *Send more*. The old question is removed and one question about the
  whole lot comes after the last file is renamed.

Files you send while earlier ones are still being renamed simply join the batch (100 + 100 files → one question about 200), and the question
only comes after the queue is empty. It waits about 4 seconds after the last file so that it does not interrupt a long upload, and it is
only asked for two or more files. Files that failed or were cancelled are not counted, and neither are `/rename` files. If you
renamed into a channel (`/setchannel`), the files are in the channel, so the sorted copies go there; the question says so and the report comes to
you in the bot chat. Every user has their own queue and their own batches. The batches are kept in memory: a restart forgets them (use `/sequence` for files that are already in a chat).

The first 200 files go out with only a short pause between them; after that the bot sends roughly one a second, which is about what
Telegram allows in a single chat without making the bot wait. A full batch of 1500 therefore takes in the order of 20 to 30 minutes (it also depends on how fast Telegram answers each send). The bot
looks the files up 100 at a time while it sends, so the first one arrives straight away.

#### Text messages among the files

If you forward text messages together with the files (a heading such as *Goat Island Arc · 🔊 Audio - Dual Audio* that sits between episode 0135
and 0136, say), the bot notes them while it renames. **Only when there are such texts**, and you answer **Yes** to the question above, it asks
one more thing before it starts:

> 📝 **Do you want to include the non-media messages in the sort as well?**  `✅ Yes`  `❌ No`

* **Yes**: each text is sent again **in the same place**, right after the file that came before it in your chat, so the heading is between 0135 and
  0136 of the sorted files too (with its formatting). The report says how many texts were put in.
* **No**: only the files are sorted, and those texts are forgotten.

Without a text message there is no second question. Which texts count: the ones sent **between** the first and the last file of the batch, and a
text sent together with the files before the first one or after the last one (within about 5 seconds of them, the same forwarded burst; it goes
first or last). A text from long before or long after is left out. Commands and messages that carry a file are never texts in this sense, and the
bot keeps at most the last 300 texts per user, for 12 hours, in memory.

### Big batches

A hundred files at once is where a Telegram bot gets throttled. Telegram's limits belong to **the address the bot runs from**, not to a user:
a second person's files count against the same limit as yours. Bots that serve many people usually cope in the same few ways: they move one or two files at
a time whatever the number of users, they edit their progress messages rarely, they wait when Telegram says so, and many run from an address of their
own. This bot does the first three by itself:

* **Few transfers at once.** However many files are being worked on (`MAX_CONCURRENT_JOBS`), at most `MAX_UPLOADS` (1) are uploaded and
  `MAX_DOWNLOADS` (2) downloaded at the same moment; the others wait for their turn (their message says *Waiting for a turn*). Reading the tracks,
  ffmpeg and the thumbnail go on meanwhile, so a second or third job still helps a little. A streaming rename (`STREAM_RENAME=1`) takes an upload place
  and a download place together.
* **Fewer edits.** Progress messages are edited at most once per `PROGRESS_INTERVAL` seconds, a chat's edits are at least 1.1 s apart, and when
  several files show progress in the same chat each message is edited less often (three running: about every 7.5 s).
* **Waiting when Telegram asks.** When Telegram says "too many requests", nothing new starts until that is over, and the files that were moving wait it
  out and go on. A flood that a transfer met also lowers the transfers at once (down to one) for a while; they come back one step after each quiet minute.
  `/status` shows the limits, how many places are taken, and whether the bot is holding back (🌊 *Telegram's limits*). A limit that a flood has
  lowered says what it normally is (`1/1 downloads (normally 2)`), and the count of flood waits names what met them most often (a progress edit,
  a file that could not be sent, a download that stopped short). That count is every "too many requests" the bot was answered, retries included, not
  the number of separate floods.
* **Patient downloads.** A download that stops short (TDLib has one answer for that: `File download has failed or was canceled`) is started again
  after 5, 15, 30 and then 60 seconds, from what had arrived. It is given up only after 8 stops in a row without a single new byte.
* **Tried again when Telegram was busy.** A file that failed only because Telegram was busy goes back in the queue and is tried again after 1 minute,
  then after 3 minutes (its message says *Telegram was busy* and when the next try is); it fails if the third try fails too.

**Checked after sending.** Once a file is in your chat the bot compares what Telegram says it received with what it sent: the **size**, the **file name**, the
**tracks** (after ffmpeg changed them) and the **thumbnail**. The Done message says what was checked (`🔍 Checked: size · name · tracks (1 video, 2 audio) · thumbnail`),
and whatever does not match is a ⚠️ line instead. Before that, ffmpeg's own file is checked too: if it is empty, a track you asked for did not come through, or it is
shorter than the original, it is not used: the original goes out as it was, with a ⚠️. The bot does not play the video: it checks the container, the tracks
and the thumbnail, not the picture itself.

* A file that came out **without its thumbnail** (it happens when the thumbnail upload fails while Telegram is busy, and nothing says so) is sent again once; the
  first copy is deleted after the second is there. If three files in a row still have no thumbnail when sent again, the bot stops sending again for 10 minutes
  (such files are still reported, with a ⚠️).
* A streaming rename cannot be sent again (the file is never kept), so it only warns.

**The report.** When your queue has been empty for a few seconds after a batch of **two or more** files, you get one message, just before the question about sorting:

> 📋 **Batch finished:** 97 of 100 files renamed
>
> ✅ 94 checked after sending: size · name · thumbnail
> ⚠️ 3 renamed, with a warning:
> • `One Piece - 0056.mkv` Telegram sent the file without its thumbnail.
> 🖼 2 lost their thumbnail on the way and were sent again
> 🔁 5 had to be tried again because Telegram was busy
> ❌ 3 failed:
> • `One Piece - 0046.mkv` RPCError: File download has failed or was canceled (stopped short 8 times) (400)
> Send the failed ones again to retry them.

The ✅ line names only what was checked on **every** file it counts; ❔ counts files Telegram gave no details of, so they could not be checked. The lists name
the first 8 files of each kind and count the rest. A file that went out with a warning is renamed, so it is counted in *renamed*. One file alone gets no report:
its own message says it all. The notes a report is made of are kept in memory: a restart forgets them.

### `/check`

Reply to a file with `/check`. The bot shows, for the file name and for the caption, the Title, Season, Episode and Quality it
found (`None` when nothing was found; Year and Codec only when there is one), the current rename mode, and the new name your
template would give.

### `/mediainfo`

Reply to a video, audio file or any document with `/mediainfo` (or send the file with `/mediainfo` as its caption). The bot
reads it with **MediaInfo** (General, Video, Audio, Text, Menu/chapters …, falling back to ffprobe if MediaInfo is not
available), adds what Telegram itself knows (name, size, MIME type, how it was sent, date, data center, caption), puts it all on a
**Telegraph** page and sends you the link with an *Open* button.

* Only the first 12 MB are downloaded. If a video keeps its index at the end of the file (many mp4s) and nothing can be read from the
  start, the bot tells you it needs the whole file and downloads it (up to 700 MB). The file size shown is always the real one; a bit
  rate that cannot be worked out from a partial read is left out instead of guessed.
* A very long report is shortened step by step to fit Telegraph's size limit.
* If Telegraph cannot be reached, the same report is sent as a `.txt` file instead.
* Telegraph pages are **public to anyone who has the link**. The page shows the file name, so share the link with care.
* The bot keeps one Telegraph account for its pages (stored in the database); the pages show the bot as their author.

### `/dc`

Reply to a file, video or picture with `/dc` and the bot tells which Telegram **data center** it is stored on, with where that is, and
below it the DC the bot itself is connected to:

```
📡 Data center
◈ File ▸ DC 4 · Amsterdam
◈ Bot ▸ DC 1 · Miami
```

The places are the usual ones (DC1 and DC3 Miami, DC2 and DC4 Amsterdam, DC5 Singapore). A download connects to the DC the file is stored
on; an upload goes to the bot's own DC. A reply with no file in it (a text, a poll, a location) gets a short hint or `There's no file in that.`
The same DC is shown beside `Downloading` in the progress message of a rename job.

### `/ethumb`, `/size` and `/resize`

`/ethumb` gives you the thumbnail of a file or video: the preview Telegram stores with it, or else a frame grabbed from the video
(from the first 12 MB, or from the whole file when needed). Send `/ethumb` and then the file, or reply to a file with `/ethumb`.
It handles one file per command.

`/size` and `/resize` work on a picture you **reply to** (or send the picture and use its **Size** and **Resize** buttons, see *A file or a picture sent alone*):

* **`/size`** answers `Dimension Of This Image Is` and the width and height in pixels, like `1920 x 1080`. A photo, and a picture sent as
  a file, are measured as they are. A video, GIF, sticker or other file with no picture of its own is measured by the largest preview
  Telegram keeps with it (that one is small).
* **`/resize 720 1080`** sends the picture back at **exactly** 720 pixels wide and 1080 high, whatever shape it had: it is stretched, not
  cropped or padded. It comes back as a PNG, as a reply to your command, and the *Processing…* message disappears. Give two whole
  numbers with a space between them (1 to 4096 each; `720x1080` is not accepted). Without them the bot says
  `Give Some Size To Resize, Like /resize 720 1080` and removes that message by itself after 5 seconds.
* The result is sent as a photo. When Telegram would shrink or refuse a photo (the longer side over 1280 px, one side more than 20 times
  the other, or over 10 MB) it is sent as a file instead, so you always get the size you asked for.
* Pictures up to 20 MB (and up to 80 million pixels for `/resize`). Nothing waits for a picture: reply to one every time.

### `/speed`

Runs an Ookla Speedtest from the machine the bot runs on and shows download, upload, ping, jitter, ISP and server. The official
Ookla CLI is installed by the Dockerfile; if it is missing the `speedtest-cli` package (also Ookla) is used. Only one test runs at a time.
The result page of the test (speedtest.net) is shown as a link preview under the figures. Telegram previews the *first* link of a message and
also turns words like an ISP called `Amazon.com` into links, so the message starts with an invisible link to the result page to make sure
that one is previewed. If a test returns no result page, or fails, there is no preview.
On Hugging Face the test needs outbound access to Ookla's servers (ports 8080 / 5060); if the Space blocks them the command says so.

### `/smedia` (owner only)

Sends the menu with a picture or an animation above it on every `/start`. Send `/smedia`, choose **Image** or **GIF**, then send
it. The bot saves a copy in the database (up to 10 MB), shows you `/start` with it straight away, and uses Telegram's own file when it
can. If Telegram stops accepting the saved file, the copy is uploaded again by itself, so `/start` never loses its picture. Choose
**Remove** to go back to the plain menu.

### MP4 files become MKV

Whatever you send as an **`.mp4`** comes back as an **`.mkv`**, with the auto rename and with a manual format alike: the new name ends in `.mkv` (`{ext}` is
`mkv` as well) and the file really is a Matroska file, not an MP4 with another name. The bot downloads the file, **remuxes** it with ffmpeg (every video, audio
and subtitle track is copied as it is, **nothing is re-encoded**, chapters and titles stay) and uploads that. It is quick, but the file is saved to the disk
first, so a big `.mp4` is never *streamed* and needs about 2.2 times its size free while it is made. `/check` shows the new name with `.mkv`.

* An MP4 keeps its subtitles: the text subtitles an MP4 holds (`mov_text`) are written as SRT, which is what Matroska uses; closed captions, timecode tracks and a
  cover picture have no place in an MKV and are left out. Metadata and Keep Audio / Keep Subtitle apply in the same pass, so there is no second copy.
* A Matroska file that was only **called** `.mp4` is not remuxed: it just gets the `.mkv` name.
* A file that cannot be made an MKV (it is damaged, or ffmpeg fails, or a track would be lost) **fails** with the reason, like any other failed file; it is never
  sent as an MP4 under an `.mkv` name. The other video types (`.m4v`, `.mov`, `.avi`, `.webm` ...) keep their extension. Which extension becomes which is the
  table `OUTPUT_EXTS` in `bot/parser.py`.

### Keeping and re-ordering tracks

```
/keepaudio English Japanese     keep English then Japanese, in that order, drop the rest
/keepaudio 2 1                  keep audio track 2 then track 1, drop the rest
/keepsubtitle English           keep only the English subtitles
/keepaudio off                  keep every audio track again
```

* Language names, codes (`eng`, `jpn`, `hin`…) and 1-based numbers all work; reply to a file with `/tracks` to see the numbers.
* The first kept track of each kind becomes the default one.
* If **none** of the listed audio tracks exist in a file, its audio is left untouched (a warning is shown). A subtitle list that matches nothing removes the subtitles.
* Setting a keep list switches Metadata **On** automatically. Chapters and attached fonts are preserved.
* Works for `mkv, mka, mp4, m4v, mov, webm`. For `mp3, m4a, flac, ogg, opus` only Title and Artist/Author are written.

### Naming templates

`{title} {season} {episode} {1episode} {2episode} {3episode} {quality} {year} {codec} {filename} {ext}`. A `[bracket]` or `(paren)` group disappears when a variable inside it is empty:

| Original | Template `[S{season}E{episode}] {title} [{quality}]` |
|---|---|
| `[SubsPlease] Tokyo Revengers - 05 (1080p) [ABCD1234].mkv` | `[S01E05] Tokyo Revengers [1080p].mkv` |
| `Naruto Shippuden S02E14 720p HEVC.mp4` | `[S02E14] Naruto Shippuden [720p].mkv` (an `.mp4` goes out as an `.mkv`) |
| `Oppenheimer.2023.1080p.BluRay.x265.mkv` | `Oppenheimer [1080p].mkv` |
| `1147 - One Piece [Dual] 720p @Anime_X_Universe.mkv` | `[S01E1147] One Piece [720p].mkv` |
| `[S1-08] Dragon Ball Super Beerus [1080p].mkv` | `[S01E08] Dragon Ball Super Beerus [1080p].mkv` |

If only an episode number is found the season defaults to `01`.

**Episode numbers with zeros in front.** `{episode}` is always at least two digits (`5` → `05`). The numbered ones add zeros in front:

* `{1episode}` makes the episode **2 digits** (`4` → `04`),
* `{2episode}` makes it **3 digits** (`4` → `004`),
* `{3episode}` makes it **4 digits** (`4` → `0004`).

A number that already has that many digits (or more) is left exactly as it is, so nothing is ever cut:

| Episode found | `{episode}` | `{1episode}` | `{2episode}` | `{3episode}` |
|---|---|---|---|---|
| `4`, `04` or `004` | `04` | `04` | `004` | `0004` |
| `12` | `12` | `12` | `012` | `0012` |
| `321` | `321` | `321` | `321` | `0321` |
| `1147` | `1147` | `1147` | `1147` | `1147` |
| `1321` | `1321` | `1321` | `1321` | `1321` |

The result does not depend on how the file wrote the number (`E4`, `E04` and `E004` are the same episode). They work in templates and in
captions. With no episode found they are empty, so a `[bracket]` group holding one disappears, like `{episode}`.

**Episode layouts that are recognised:** `S01E05`, `S-02 E-08`, `S1-08` (also `[S1-8]`), `1x05`, `E05`, `Ep 05`, `Episode 05`, ` - 05`, an episode written first
(`1147 - Title`, `5 - Title`), a bracketed one (`Title [1147]`) and a bare 3-4 digit number (`Title 1147 720p`).
Years (`2023`), resolutions (`1080`) and numbers that belong to a title (`3-gatsu`, `86-Eighty Six`, `Blade Runner 2049`) are left alone, and so are
a range of seasons (`S1-3`) and the numbers after a season that are not an episode (`S1-1080p`, `S01-5.1`): `S1-08` needs two digits, unless it is in brackets.
A bare 1-2 digit number (`Title 05 720p`) is not treated as an episode, because it is too often part of the title.

If your template uses `{episode}` (or `{1episode}` … `{3episode}`), `{season}`, `{quality}`, `{year}` or `{codec}` and the bot cannot find it, the **Queued** and **Done**
messages show a ⚠️ line saying so (the value is left empty), so a missing number never goes unnoticed.

## Notes and limits

* Telegram's limit for bot uploads is 2000 MB (`MAX_FILE_MB`). Free Spaces have 50 GB of temporary disk; a file needs up to ~2.2× its size while metadata is being applied, or while an `.mp4` is being made an `.mkv`.
* The bot only reacts in private chats (the one exception: with the Database Channel set up, it reads the channel post bot's answers in the communication chat). Unknown users are ignored; the owner sees them in the log channel with a ready `/addadmin <id>` hint.
* **Log channel (`LOG_CHANNEL`)**: the bot posts *Bot started* when it comes online, the unknown-user notices and **every error**, one message
  each: what it was doing (the message or button press, or the file being renamed), then the full traceback in a Python code block with a copy
  button. A long traceback keeps the bot's own lines and the error and folds the library frames into one line (`[… 25 library frames …]`).
  The same error is sent once per two minutes (the next report says how many times it came back), at most 10 reports go out per
  minute, and the bot token, API hash and database password are masked first. Finished jobs are not posted there.
* The bot only uses its own tables in the database: `users`, `admins`, `kv`, `rename_formats`, `rename_format_shares` and `rename_guest_admins`. It can share a Postgres with other bots;
  tables of other apps are never read or changed.
* One-file commands (`/rename`, `/ethumb`, `/smedia`) wait 10 minutes for the file. Files that arrive together right after one are skipped with a hint instead of being auto-renamed.
* **TDLib's state lives in the database too.** TDLib keeps its login and what it has learnt about the chats the bot is in in a small folder (`TDLIB_DIR/database`, a few tens of KB). The bot saves it to the `kv` table every 10 minutes when it changed and once more when it stops, and puts it back before TDLib starts, so a restart needs no new login. Without `DATABASE_URL` it is lost with the disk and the bot logs in again with its token; Telegram limits how often a bot may do that, so do not restart it in a loop. Half-downloaded files that a crash leaves in `TDLIB_DIR` are removed at start-up.
* **A chat has to be "seen".** TDLib lets a bot use a channel or a group only after it has received something from it: the bot being added as an admin, or a message posted there. If the log says `cannot access LOG_CHANNEL …` (or `DB_CHANNEL`, `COMMUNICATION_CHAT`), or `/setchannel` says it cannot reach a channel, add the bot as an admin and post any message in that chat; no restart is needed. The saved state above keeps what the bot has seen, so this is normally needed once per chat.
* The old "reply to a file with `/rename New Name`" is replaced by saved formats. Use `/format` for the names and templates you reuse.
* **Upgrading from an earlier version** changes nothing you have to redo, once, at start-up: your template, caption and thumbnail become an auto
  format called **Default**, which is the one in use (nothing is made if you never changed them); your saved formats become manual formats, and
  one that had no thumbnail of its own keeps using your old one. Your metadata stays as your default metadata, and the Default auto format
  has none of its own, so it keeps using it while it is On: files are tagged exactly as before, and changes you make in `/metadata` still count.
  The move is one way: the previous version does not know auto formats, so keep a database backup if you may want to go back.
* **Moving from the Telethon version.** The database tables, formats, commands and settings are the same, so the same `DATABASE_URL` works and nothing has to be converted. Do not run the two versions with the same bot token at the same time: both stay logged in, and the same message can be answered twice. The first start of this version logs in with the bot token; `SESSION_STRING`, `TRANSFER_CONNECTIONS` and `FAST_TRANSFER` are not used any more (remove them), and streaming renames are now off by default (`STREAM_RENAME=1`).

## Troubleshooting

| Symptom | Check |
|---|---|
| Bot never answers | **Logs** tab: is it `online`? `OWNER_ID` must be *your* numeric id. Strangers are ignored silently |
| The log says `Telegram did not accept the login` or `the bot was not logged in within 90 seconds` | `BOT_TOKEN` (from @BotFather), `API_ID` and `API_HASH` (from my.telegram.org) must be exactly right, without spaces or quotes. If they are, the Space cannot reach Telegram: restart / rebuild it (it may land on another host). The bot stops after this message |
| Logs repeat connection errors | The Space cannot reach Telegram. Restart / rebuild the Space (it may land on another host). `TDLIB_LOG_LEVEL=2` shows more of what TDLib is doing |
| Settings, formats or admins vanish after a restart | Set `DATABASE_URL` (Postgres). Without it SQLite lives on the temporary disk, and TDLib's saved login (and the chats it has seen) goes with it |
| Slow transfers | `/status` → **Speed**: the lines should have ✅ (a `no uvloop` ⚠️ only slows the bot's own code). The Done message shows ⬇ / ⬆ MB/s for each file, and `/dc` tells where a file is stored: one on a DC far from the Space is slower, because TDLib keeps only 2 MB in flight per DC for a bot (see *Is it really fast?*). There is nothing to tune in TDLib itself. For a batch, `MAX_CONCURRENT_JOBS=2` overlaps one file's upload with the next one's download, but then files can come back out of order (a small one can overtake a big one), so keep it at 1 when the order matters |
| An upload or download sits still for a while, then goes on | TDLib reconnects and retries by itself, and Telegram can also ask a bot to wait (a *flood wait*): the bot waits it out and starts nothing new meanwhile. `/status` shows 🌊 *Telegram's limits* (places in use, *holding back for …s*, flood waits since the start); after a flood the bot moves fewer files at once for a while (see *Big batches*). If it keeps happening, send the log, with `TDLIB_LOG_LEVEL=2` set |
| `FloodWaitError` in a failed job | Telegram asked the bot to slow down. A flood wait of up to a minute while a file goes out is waited out and the file is sent again from where it stopped, as often as it takes (10 minutes of waiting in all, `FLOOD_PATIENCE` in `bot/tg/client.py`), so a job fails only when one wait was longer than a minute or the waits kept coming back for more than ten minutes. Uploads at the same moment are what gets a bot throttled: the bot already does one at a time (`MAX_UPLOADS=1`) and moves fewer after a flood. If floods still come often, lower `MAX_DOWNLOADS` and `MAX_CONCURRENT_JOBS`, and send the failed file again (the batch report lists it) |
| `File download has failed or was canceled` in a failed job | TDLib's one answer when a download ends before the whole file is there (Telegram asking it to wait for too long, a lost connection ...). The bot starts the download again after 5, 15, 30 and then 60 seconds, and TDLib goes on from what had arrived; the job fails only after 8 stops in a row without a single new byte (the error says `stopped short N times`), or when the file cannot be downloaded at all. While Telegram is asking the bot to slow down, nothing new starts. A file that failed is listed in the batch report: send it again. With `TDLIB_LOG_LEVEL=2` the Space log has TDLib's own line `Failed to download file …` with the reason |
| Some files came back without a thumbnail | The thumbnail is uploaded separately, and when that fails while Telegram is busy the file goes out without it, silently. The bot checks every file after sending: it sends such a file again once and deletes the first copy (the Done message and the batch report say so). A ⚠️ *Telegram sent the file without its thumbnail* means it could not be fixed: a streaming rename cannot be sent again (`STREAM_RENAME=0` avoids that), and after three files in a row that still had none the bot stops sending again for 10 minutes |
| How do I know nothing is wrong with the tracks or the metadata of 100 files? | Read the batch report: ✅ is what was checked on every file, ⚠️ names the files that did not pass. Each file's Done message has its own `🔍 Checked:` line. The bot compares the file Telegram stored with the one it made (size, name, tracks, thumbnail) and checks ffmpeg's output before sending it; a file ffmpeg did not get right goes out as the original, with a ⚠️. It does not play the video, so damage inside the picture itself is not detected |
| Nothing arrives in the log chat | `LOG_CHANNEL` must be the numeric id (like `-1001234567890`) and the bot must be an admin there. The Space log says `could not send an error report` if Telegram refuses |
| The log says `cannot access LOG_CHANNEL …`, `cannot access DB_CHANNEL …` or `cannot access COMMUNICATION_CHAT …` | TDLib lets a bot use a chat only after it has seen something from it. Add the bot to that chat as an admin and post any message there (see *A chat has to be "seen"* above). The same goes for a format's **Channel** and `/setchannel` |
| Share format says "Sharing needs inline mode" | @BotFather → `/mybots` → your bot → Bot Settings → Inline Mode → Turn on, then tap the button again |
| Captions are not bold | Only captions that were still the old plain default were changed. For the others set the caption `<b>{filename}</b>` (`/format` → the format → **Caption**) |
| A manual format sends a different caption than my auto format | By design: every format has its own caption (the new file name in bold until you set one). Open the format → **Caption** |
| Where did my old template, caption and thumbnail go? | Into the auto format called **Default**: `/start` → **Auto Format** → **Edit the one in use**. That screen is the only place to change them |
| I sent a photo and nothing happened | By design: a photo is a thumbnail only when you asked for one. Open the format in `/format`, tap **Thumbnail**, then send the photo |
| `/resize` shows `Give Some Size To Resize…` | Reply to the picture and give two whole numbers with a space between them, like `/resize 720 1080` (not `720x1080`) |
| `/rename` does not list my auto formats | By design: `/rename` is for manual formats. Choose the auto format in the `/start` menu, or copy an auto format to the manual ones |
| Caption rejected | The caption was too long once the variables were filled in, or Telegram refused its formatting; the file is sent without caption and a warning is shown |
| `/rename` never offers the upload | Both `DB_CHANNEL` and `COMMUNICATION_CHAT` must be set (the log says `uploading to the Database Channel is off` and which one is missing). Only files renamed with a **manual** format are offered |
| The format has no **Channel** button | The option is for manual formats and appears only when both `DB_CHANNEL` and `COMMUNICATION_CHAT` are set |
| *Checking whether this episode is already uploaded…* never turns into a question, or says *the channel post bot did not answer* | The channel post bot has to be the version with the check, running and in the communication chat; `CHECK_UPLOADED=off` skips the check. After the wait (20 s, 150 s) the usual upload question comes by itself |
| The check says *not uploaded* but the episode is in the channel | The channel post bot decides it from the banner posts (`🎬Title : … Season N`) and the episode number in the post's text or button. Check that the title in the renamed file matches the banner's title and that the season is the one in the banner; see the channel post bot's README |
| *The userbot could not look for this file…*, *The file was not replaced* or *Not all the files were replaced* | The message names the reason (for several files, next to the messages it is the reason of). Usual ones: `USERBOT_SESSION` is not a complete session string (make a new one); the account is not in the Database Channel or lacks **Edit messages of others**; the account never started this bot (`/start`); the same session is used by another program (`AUTH_KEY_DUPLICATED`: make a separate string for this bot) |
| A file failed with *can't make an MKV of it* | An `.mp4` has to be remuxed to an `.mkv` and that did not work: the reason is in the brackets (the file could not be read, ffmpeg failed, or a track would have been lost). The file is damaged or has a track Matroska cannot hold; send it again, or convert it yourself first. It is never sent as an MP4 under an `.mkv` name |
| The track report says *English Subtitles: No* for a file that has English subtitles | A track named *Signs & Songs* (only the on-screen text and the songs) does not count; the file needs a full English track. A track counts as English by its language tag, or by the word *English* in its title when it has no tag |
| A single file is not renamed at once | A file that comes alone gets a menu first: tap **Autorename**, or **Manual rename** and then one of your formats. The bot waits `SINGLE_FILE_WAIT` seconds (3) to see whether more files follow; the first file of a forwarded batch is queued when the second one arrives. `SINGLE_FILE_WAIT=0` renames every file at once, as before. While a single file you chose **Autorename** for is still queued or being renamed, the single files you send get no menu: they are queued at once |
| No track report after a manual rename | Only videos get it, guest admins never, and `TRACK_REPORT=off` switches it off. It comes right after the episode, made from the file the bot just renamed; only a streamed rename (`STREAM_RENAME=1`) has to read the file from its chat first, which can take a moment on a big mp4 |
| *The upload to the Database Channel failed* | The bot must be an admin of the Database Channel and allowed to post there; the message shows Telegram's reason. **Try again** repeats it |
| *The subscribers were not notified* | The message names the reason. *I could not find episode…* means the channel post bot found no post for the title, season and episode of the renamed file (see *Is it posted already?*). *Down or not responding*: it has to be the version that knows `Announce the replaced episode`. **🔁 Try again** asks again; the episode itself is replaced already |
| *The channel post bot is down or not responding* | Is it running and in the communication chat? In @BotFather turn on **Bot-to-Bot Communication Mode** for both bots, and check `CHANNEL_POST_BOT_ID`. The episode is already in the Database Channel |
| `/mediainfo` sends a `.txt` file | Telegraph could not be reached or refused the page; the message says why. The file has the same report |
| The Space build fails at `pip install` | TDLib comes as the `tdjson` wheel (a prebuilt library) that `Pytdbot` uses; both are pinned in `requirements.txt`. The image (Python 3.12) has no compiler, so every dependency needs a `cp312` `manylinux` wheel: if pip says there is no matching distribution, or starts building something, check on PyPI that the pin you changed lists one. The Dockerfile installs with `--prefer-binary`, so a release that ships only source never wins over an older one with wheels |
| The bot stops at start-up with an error about `libtdjson` or `libstdc++` | TDLib needs the system library `libstdc++6`; the Dockerfile installs it. If you run another image, install it there |
| `/speed` fails | The message names the reason. The Space may block Ookla's ports; the log shows which client was tried |
| `/start` has no picture | `/smedia` shows what is set. Set it again if it says "nothing"; the log shows why a saved file could not be sent |

## Run locally / tests

```bash
pip install -r requirements.txt
export API_ID=… API_HASH=… BOT_TOKEN=… OWNER_ID=…     # needs ffmpeg + ffprobe on PATH
python -m bot

pip install -r requirements-dev.txt && pytest          # 2700+ tests, no network needed
```

`pymediainfo` brings its own MediaInfo library. For `/speed` locally, install Ookla's CLI as `ookla-speedtest` (or set
`SPEEDTEST_BIN`); without it the `speedtest-cli` package is used.
