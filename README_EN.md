<p align="center">
  <img src="docs/assets/demo.gif" alt="Deskling demo: the duck walks in from the screen edge and says hello, gets petted, is picked up and dropped, dances on request from the right-click menu, chats, falls asleep, and is petted awake" width="760">
</p>

<h1 align="center">Deskling</h1>

<p align="center">A desktop pet that lives at the edge of your screen — a little soul that chats with you and slowly grows up.<br>You get on with your day; it keeps you company.</p>

<p align="center"><a href="README.md">简体中文</a> · <a href=".github/CONTRIBUTING.md">Contributing</a></p>

> The docs, the interface, and the lines the pets say are in Chinese for now.
> An English interface is planned, and translations of these docs are welcome.

## What it gives you

- **Company, on demand.** For the boring, the tiring, and the stuck moments — it is there. Pet it and it is happy; ignore it and it naps.
- **Keeps growing.** New tricks, new lines, and new faces every so often. The story moves forward with each [release](https://github.com/kalvan2026/deskling/releases).
- **A light presence.** It stays quiet while you work, stays silent late at night, and hides from the tray whenever you say so.
- **Open and extensible.** MIT-licensed and free. A new pet is a single file; its personality and its fate are yours to shape, too.

## What it is

A small creature that walks in from the right edge of your screen when you start it. It strolls around
your desktop, daydreams, and takes naps. Pet it and hearts pop up along with a line of dialogue. Pick it up
and it protests. Leave for a while and it falls asleep waiting for you.

**It never nags you.** There is no hunger, no sickness, nothing dies. Come back after a week away and it
holds nothing against you. It is just glad to see you.

The clip above is the real program running; the interactions and their timing are real. The backdrop is
a stand-in, and the one chat reply is scripted for the demo. Real replies come from the model you configure.

What it can do today:

- **A cat and a duck**, each in two variants. Every sprite is drawn in code and every sound is synthesized
  in code. There are no image or audio assets.
- **Its own daily rhythm.** It walks, pauses, and naps on its own. If you stop touching the keyboard and
  mouse for five minutes it falls asleep, and it wakes up to greet you the moment you come back.
- **Pet, lift, talk to it.** Click to pet, drag to pick it up (it falls when you let go), right-click for the menu.
- **It can talk.** Enter an API key for any OpenAI-compatible chat model in the settings and you can chat
  with it. Ask a question and it answers; tell it to dance, sleep, or come to your cursor and it obeys.
- **New lines every day** (needs the AI key too). It writes its own dialogue based on the date and time of day.
- **A settings window and a tray icon.** Start at login, daily rhythm, sounds, and AI all live in the
  settings. Hide it from the tray when you don't want it on screen.
- **Your own words and sounds.** Edit a text file to change what it says. Drop in a wav to change its voice.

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
| Windows 10 / 11 | `Deskling-<version>-win-x64.zip` | Unzip and run `Deskling.exe` |
| Windows 10 / 11 | `Deskling-<version>-win-x64-portable.zip` | Single file: unzip to get `Deskling.exe`. The first start takes a few seconds |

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

## Living with it

AI chat needs a key for an OpenAI-compatible endpoint. Right-click → Settings → AI, enter the key,
click "test connection", then save. The default is Zhipu's platform; any compatible provider works,
including a local Ollama server (in which case nothing leaves your machine).
Everything else works without a key.

**Start at login** is a checkbox on the first page of the settings. On macOS the system mentions a new
login item the first time; allow it under System Settings → General → Login Items. On Windows it can be
turned off again at any time in Task Manager → Startup apps.

You can also edit the config file by hand. Every setting is described in the configuration guide
(`docs/CONFIGURATION.md`, in Chinese).

## What it knows about you

A program that lives on your desktop owes you a straight answer here. It can tell how long ago you last
touched the keyboard or mouse, what time it is, and how you interact with it. It does not log keystrokes,
read the screen, or look at window titles. All data stays in the home directory. Nothing is sent anywhere
unless you configure an AI provider. Full details in the privacy note (`docs/PRIVACY.md`).

## Make it yours

The three easiest things, none of which need code:

- **Change what it says.** Create `lines/cat.txt` in the app's home directory, one line per sentence. Live within 20 seconds.
- **Change its voice.** Put a `cat.wav` in the home directory's `sounds/` folder.
- **Change its rhythm.** A few numbers in the settings: how long a nap lasts, how long before it sleeps
  when you are away, how often it calls out.

Going further: a new pet is a single file. See [`examples/characters/mochi.py`](examples/characters/mochi.py)
for a complete one. Animations, synthesized sounds, and subscribing to its events are covered in the
extension guide (`docs/EXTENSION.md`).

<p align="center">
  <img src="docs/assets/hero.png" alt="A cream-colored cat says 'the keyboard is warm' and a duck says 'let's do our best today'" width="640">
</p>

## FAQ

**What is Deskling?**

An open-source desktop pet that lives at the edge of your screen: it strolls, daydreams, and naps on your desktop, and you can pet it, pick it up, and chat with it. Free on macOS and Windows, released under the MIT License.

**How is it different from Shimeji or Bongo Cat?**

Those are delightful desktop toys; Deskling is built around companionship. Ignoring it carries no penalty — growth comes from time spent together, not from chores, and with a language model configured it can actually talk with you. Its temperament is documented in the [design principles](docs/design/PRINCIPLES.md) (in Chinese).

**Does it need the internet?**

Not at all, unless you configure an AI provider — and even then you can point it at a local Ollama server so nothing ever leaves your machine.

**Does it watch my screen?**

No. It sees exactly three things: how long since you last touched the keyboard or mouse, what time it is, and how you interact with it. No keystroke logging, no screen reading, no window titles. Details in the [privacy note](docs/PRIVACY.md).

## Contributing

The three easiest ways to help: add a few lines of dialogue and open a PR; file an issue when something
breaks; or just say what it did today that made you smile, or made you roll your eyes. The last one is
often the most useful.

Read [CONTRIBUTING.md](.github/CONTRIBUTING.md) before opening a PR. Writing code with AI is welcome here,
but you are responsible for every line you submit.

Help especially wanted now:

- Real-world testing on Windows.
- Translating the interface and the dialogue into English.

## License and credits

The code is released under the [MIT License](LICENSE). The pets, their animations, and their sounds are
original and generated entirely in code. It depends on Qt for Python (PySide6, LGPL v3); third-party
license texts ship with each package. Desktop pets that came before and inspired this one: Shimeji,
Desktop Goose, Bongo Cat, VPet. See `CREDITS.md`.

<p align="center"><sub>Deskling · desktop pet · desktop companion · virtual pet · desktop buddy · emotional support · tamagotchi-like · desktop widget · open source · PySide6</sub></p>
