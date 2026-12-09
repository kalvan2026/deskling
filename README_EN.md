<p align="center">
  <img src="docs/assets/demo.gif" alt="Deskling demo: the duck walks in from the screen edge and says hello, gets petted, is picked up and dropped, dances on request from the right-click menu, chats, falls asleep, and is petted awake" width="760">
</p>

<h1 align="center">Deskling</h1>

<p align="center">A desktop pet that lives at the edge of your screen — a little soul that chats with you and slowly grows up.<br>You get on with your day; it keeps you company.</p>

<p align="center"><a href="README.md">简体中文</a> · <a href=".github/CONTRIBUTING.md">Contributing</a></p>

> The interface and the lines the pets say are available in both Chinese and English (switch on the
> first page of the settings window). The docs are in Chinese for now, and translations of them are welcome.

## What it gives you

- **Company, on demand.** For the boring, the tiring, and the stuck moments — it is there. Pet it and it is happy; ignore it and it naps.
- **Keeps growing.** New tricks, new lines, and new faces every so often. The story moves forward with each [release](https://github.com/kalvan2026/deskling/releases).
- **A light presence.** It stays quiet while you work, stays silent late at night, and hides from the tray whenever you say so.
- **Open and extensible.** MIT-licensed and free. A new pet or a new story takes no code; its personality and its fate are yours to shape, too.

## What it is

A small creature that walks in from the right edge of your screen when you start it. It strolls around
your desktop, daydreams, and takes naps. Pet it and hearts pop up along with a line of dialogue. Pick it up
and it protests. Leave for a while and it falls asleep waiting for you.

**It never nags you.** There is no hunger, no sickness, nothing dies. Come back after a week away and it
holds nothing against you. It is just glad to see you.

The clip above is unedited: every frame is rendered by the program itself, and the petting, lifting,
and menu clicks go through the same handlers as the real thing. The backdrop is a stand-in, and the one
chat reply is scripted for the demo. Real replies come from the model you configure.

What it can do today:

- **A cat, a duck, a penguin, and a fox**, each in two variants. The first three are drawn in code and
  the fox "Rongrong" is built from a resource pack template; there are no image assets. The cat and duck
  calls are real recordings; anything else (the penguin, the fox, the purr, pets built from a template)
  is synthesized in code.
- **Its own daily rhythm.** It walks, pauses, and naps on its own. While it daydreams it may stretch or
  chase a butterfly, and its eyes flick toward your mouse. Leave the mouse resting on it for a moment
  and it twitches an ear; click and it squashes a little and springs back. Stop touching the keyboard
  and mouse for five minutes and it falls asleep waiting for you. Late at night it slows down and stops
  starting conversations, nudges you toward bed at most once every half hour, and goes to sleep itself
  after 2 a.m.
- **It gets to know you.** While you are at the computer it quietly builds companionship, through six
  stages from a first meeting to family, and changes how it addresses you along the way. The first line
  of the right-click menu shows the current stage, and the companion card counts the days you have been
  together. Ignoring it never costs you any of this. In a new week it may quietly mention how many
  days you spent together in the last one.
- **It has moods.** Being petted makes it happy and your return excites it; a long fall leaves it sulking
  for a moment, and one pat clears it up.
- **A temperament grows on it.** Depending on how the two of you get along it drifts a little: lots of
  chat makes it clingy, lots of play makes it lively. Days you were away do not count, and with no
  drift it behaves exactly as before.
- **It brings you things, and eats what you offer.** While daydreaming it now and then fetches a little
  trinket, kept in its collection. Right-click to feed it: it has favorites and dislikes, and the
  in-between ones follow its temperament. Neither has
  a hunger bar; nothing happens if you never do it.
- **The first launch is a small adoption.** It walks in from the edge of the screen, and a little window
  opens beside it, "Bring it home": pick one, give it a name, tap a starting temperament. A minute at
  most, and "Skip for now" on every page skips nothing you need. Once it has a name, that is what it
  calls itself; right-click → "Rename it…" any time.
- **You can dress it up.** Right-click and open its wardrobe: click to put something on, click again to
  take it off. There are twelve pieces. The Santa hat and the scarf are always there; the other ten come
  with time — a first chat, a first New Year together, and so on. Nothing to buy, no countdown, no
  nagging, and it is just as fine wearing nothing.
- **Pet, hold, talk to it.** Click to pet, press and hold and it purrs, drag to pick it up (it falls when
  you let go), right-click for the menu.
- **When you come back.** Depending on how long you were away, it nods, mentions what it got up to while
  you were gone, runs over to your mouse to send you a heart, or gives you a hug.
- **It can talk.** Enter an API key for any OpenAI-compatible chat model in the settings and you can chat
  with it. Ask a question and it answers; tell it to dance, sleep, or come to your cursor and it obeys.
  Tell it your name, what you like, or what is coming up tomorrow and it remembers, keeps that on your
  machine, and gently brings it up a couple of days later.
- **It tells stories.** Little scenes with supporting characters who come knocking, choices for you to
  pick, and small keepsakes it gives you. When they play depends only on how close the two of you have
  grown; the moment you step in, it gets out of your way. If you skipped one, the next begins with a
  one-line recap.
- **It keeps track of dates.** On the winter solstice, Christmas, New Year, and Chinese New Year it
  changes its greeting. A few days before Little New Year, right through to Lantern Festival, it wears a
  red scarf and gets ready for the holiday with you: stocking up, the New Year's Eve dinner, red envelopes,
  paying visits. On Lantern Festival it poses riddles and eats tangyuan; on Valentine's Day it writes you a
  little note; on April Fools' Day it plays two harmless pranks.
- **It has a little home.** A small mat in a corner of the screen, with a food bowl and a toy; when it
  is sleepy it walks back there to sleep. Off by default; turn it on from "Little home" in the right-click menu.
- **It works alongside you.** After you have been working steadily for a while it goes quiet by itself and
  settles in a corner of the screen with a book. Start a Pomodoro timer and it keeps you company, then
  reminds you to get up and drink some water when time is up.
- **It dreams.** Once it knows you well, a little dream bubble now and then floats above its head while
  it sleeps, showing something the two of you did that day.
- **New lines every day** (needs the AI key too). It writes its own dialogue based on the date and time of day.
- **A settings window and a tray icon.** Start at login, daily rhythm, sounds, and AI all live in the
  settings, and the interface comes in three text sizes. Hide it from the tray when you don't want it
  on screen.
- **Settings you can find and take with you.** A search box at the top of the settings sidebar finds
  a setting in Chinese or English across every page. Export your settings to a file and import them
  on another computer. The Windows portable build keeps its settings and save data right next to the
  program, so the whole folder travels on a USB stick. See the configuration guide
  (`docs/CONFIGURATION.md`, in Chinese).
- **A place reserved for "integrations".** Later it will be able to connect to things you already use:
  what is playing, the weather, the meetings on your calendar. None are on by default and this release
  ships none yet; each one's switch, and what it may touch, will live on the "Integrations" page of
  the settings.
- **You can see what it knows about you.** The privacy center lists everything about you it keeps on
  this machine, category by category, and lets you delete any of it.
- **Your own words, sounds, and pets.** Edit a text file to change what it says. Drop in a wav to change
  its voice. Put a pack in the home directory to add color variants, or describe a brand-new pet in one
  JSON file.

Where its temperament comes from, and what kind of ideas are welcome here, is in the
[design principles](docs/design/PRINCIPLES.md) (in Chinese). It learns something new every so often;
the [releases page](https://github.com/kalvan2026/deskling/releases) has the changelog.

## Why not a pet that needs looking after

Because what you get from one of those is guilt, not comfort. Coming home late to a creature that is
down to its last bar of hunger helps nobody.

So it grows in only two ways: **the time it spends with you**, and small, optional interactions you do
when you feel like it. If you ignore it, the best and the worst outcome are the same: it is asleep.

## Install

Download from [Releases](https://github.com/kalvan2026/deskling/releases/latest):

| System | File | How |
|---|---|---|
| macOS 13+ (Apple Silicon) | `Deskling-<version>-macos-arm64.dmg` | Open it and drag the app to Applications |
| Windows 10 / 11 | `Deskling-<version>-win-x64-setup.exe` | Installer: installs into your own user folder, no administrator password needed. It shows up in the Start menu and uninstalls like any other program |
| Windows 10 / 11 | `Deskling-<version>-win-x64.zip` | Unzip and run `Deskling.exe` |
| Windows 10 / 11 | `Deskling-<version>-win-x64-portable.zip` | Portable, single file: unzip to get `Deskling.exe`, `licenses/`, and `PORTABLE.txt`, and it runs from anywhere. Settings and save data live in a `data/` folder right there, so the whole folder travels on a USB stick. The first start takes a few seconds. See the build guide (`docs/BUILD.md`, in Chinese) |

**macOS says it "can't be opened".** The app is not notarized by Apple. Go to
System Settings → Privacy & Security and click "Open Anyway". **Windows SmartScreen**: click
"More info → Run anyway".

**The Windows build has only been exercised in CI and has not had much real-world testing yet.**
If something goes wrong, please [file an issue](.github/ISSUE_TEMPLATE/bug_report.yml) and attach the
`check-report.txt` produced by the "diagnostics" button in the settings window.

### Run from source

Needs Python 3.9 or newer.

```sh
git clone https://github.com/kalvan2026/deskling.git && cd deskling
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
./run.sh
```

On Windows, create the venv with `.venv\Scripts\` paths and run `python -m deskling`.
There is a Linux backend, but no packages yet and it has not been verified on a real desktop.

## Day to day

| What you do | What it does |
|---|---|
| Click | Hearts, a line, and a call. Clicking wakes it if it is asleep |
| Press and hold | It closes its eyes and purrs, louder the longer you hold; hearts keep coming |
| Drag it | It kicks in protest, falls to the bottom of the screen when you let go, and squawks |
| Right-click | Stage, switch pet, switch variant, rename it, dress it up, feed it, AI chat, sound, commands, companion card, replay stories, little home, settings, quit |
| Feed it | It bends down for a bite and chews. A favorite delights it; something it dislikes gets a head shake; an in-between one follows its temperament. Six bites a day at most |
| Come back after a while | Depending on how long you were away: a nod, a word about what it did without you, a heart, or a hug |
| Leave the computer for five minutes | It falls asleep and waits. When you come back it wakes and says hello |
| Work steadily for a while | It goes quiet by itself and reads in a corner of the screen: no talking, no calls, no naps. You can switch this on and off by hand too |
| Start a Pomodoro timer | It keeps you company and says "nice work, get up and drink some water" when time is up. Stopping early costs you nothing |
| Lock the screen or turn the display off | It rests too, and carries on where it left off when you return |
| Ignore it | It strolls, and now and then stops to daydream, stretch, or doze |
| Tray icon | Hide for a while, bring it back, sound, settings, Pomodoro timer. The icon closes its eyes when the pet is asleep |

AI chat needs a key for an OpenAI-compatible endpoint. Right-click → Settings → AI, enter the key,
click "test connection", then save. The provider list presets Zhipu, DeepSeek, Moonshot, Qwen, and
OpenAI, and any compatible provider works. A local Ollama or LM Studio server works too, with no key
needed; in that case nothing leaves your machine. Everything else works without a key.
To pause AI for a while, turn off "Enable AI chat" at the top of the same page; you don't have to
remove the key.

**Global hotkeys** are experimental: on the "Shortcuts" page of the settings, assign a key combination each
for "Call it over", "Pat it", and "Chat with it". Off by default. Only tried on macOS; not
available on Linux.

**Start at login** is a checkbox on the first page of the settings. On macOS the system mentions a new
login item the first time; allow it under System Settings → General → Login Items. On Windows it can be
turned off again at any time in Task Manager → Startup apps.

Every setting can be changed in the settings window, and the search box at the top of the sidebar
finds the page for you. The "Advanced" page exports your settings to a file and imports them on
another computer. You can also edit the config file by hand. Every setting is described in the
configuration guide (`docs/CONFIGURATION.md`, in Chinese).

## What it knows about you

A program that lives on your desktop owes you a straight answer here. All it can tell is how long ago
you last touched the keyboard or mouse, whether the screen is locked, what time it is, where the mouse is
at this moment (used and then discarded), how you interact with it, the name you gave it, and what you
yourself tell it. Global
hotkeys (off by default) recognize only the few combinations you wrote down in the settings. It
does not log keystrokes, read the screen, or look at window titles. All data stays in the home directory.
Nothing is sent anywhere unless you configure an AI provider. "Check for updates automatically" is an
option that is off by default; switched on, it goes online at most once a day. Full details in the
privacy note (`docs/PRIVACY.md`, in Chinese).

## Make it yours

The three easiest things, none of which need code:

- **Change what it says.** Create `lines/cat.txt` in the app's home directory, one line per sentence. Live within 20 seconds.
- **Change its voice.** Put a `cat.wav` in the home directory's `sounds/` folder.
- **Change its rhythm.** A few numbers in the settings: how long a nap lasts, how long before it sleeps
  when you are away, how often it calls out.

For a few ready-made lines: there are two official line packs, one for exam season and one for
parents. Download them into the home directory's `packs/` folder; see the
pack index (`docs/PACKS.md`, in Chinese).

Going further takes no code either. Packs are pure data: one JSON file plus a few wavs, dropped into
the home directory.

- **Shape a new pet.** Follow "Make a new pet" (`docs/MAKE_CHARACTER.md`, in Chinese), one picture per
  step; you end up with the sample pack's "Pebble". The fox that ships with the app was made the
  same way.
- **Write a story.** Follow "Write a story" (`docs/MAKE_STORY.md`, in Chinese).
- **Change what it says.** Write a line pack following the
  [line pack notes](examples/packs/README.md) (in Chinese).

Going further with code: animations, synthesized sounds, and subscribing to its events are covered in
the extension guide (`docs/EXTENSION.md`, in Chinese), and [`examples/characters/mochi.py`](examples/characters/mochi.py)
is a complete pet written in Python. Stories and festivals are just JSON files too. Made something
you want to share? Submission and licensing are in `docs/COMMUNITY.md` (in Chinese).

<p align="center">
  <img src="docs/assets/hero.png" alt="A cream-colored cat says 'the keyboard is warm' and a duck says 'let's do our best today'" width="640">
</p>

## FAQ

**What is Deskling?**

An open-source desktop pet that lives at the edge of your screen: it strolls, daydreams, and naps on your desktop, and you can pet it, pick it up, and chat with it. Free on macOS and Windows, released under the MIT License.

**How is it different from Shimeji or Bongo Cat?**

Those are delightful desktop toys; Deskling is built around companionship. Ignoring it carries no penalty — growth comes from time spent together, not from chores, and with a language model configured it can actually talk with you. Its temperament is documented in the [design principles](docs/design/PRINCIPLES.md) (in Chinese).

**Does it need the internet?**

Not at all, unless you configure an AI provider — and even then you can point it at a local Ollama server
so nothing ever leaves your machine. "Check for updates automatically" is off by default; switched on, it
asks at most once a day and sends only the app's name and version number.

**Does it watch my screen?**

No. All it sees is how long since you last touched the keyboard or mouse, whether the screen is locked,
what time it is, where the mouse is right now, how you interact with it, the name you gave it, and what
you have told it yourself.
No keystroke logging, no screen reading, no window titles. Details in the [privacy note](docs/PRIVACY.md).

## Contributing

The three easiest ways to help: add a few lines of dialogue and open a PR; file an issue when something
breaks; or just say what it did today that made you smile, or made you roll your eyes. The last one is
often the most useful.

Read [CONTRIBUTING.md](.github/CONTRIBUTING.md) before opening a PR. Writing code with AI is welcome here,
but you are responsible for every line you submit.

Help especially wanted now:

- Real-world testing on Windows.
- Running it on a real Linux desktop (there is a backend, but nobody has verified it yet).
- More stories and festivals: a little scene or a single line is pure data, no code needed.
- Make a new pet or a line pack and submit it; see `docs/COMMUNITY.md` (in Chinese).

## License and credits

The code is released under the [MIT License](LICENSE). The pets and their animations are original and
drawn entirely in code; the cat and duck calls are real recordings. It depends on Qt for Python
(PySide6, LGPL v3); third-party license texts ship with each package. Desktop pets that came before and
inspired this one: Shimeji, Desktop Goose, Bongo Cat, VPet. See `CREDITS.md`.

<p align="center"><sub>Deskling · desktop pet · desktop companion · virtual pet · desktop buddy · emotional support · tamagotchi-like · desktop widget · open source · PySide6</sub></p>
