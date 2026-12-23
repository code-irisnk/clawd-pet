<p align="center">
  <img src="https://raw.githubusercontent.com/code-irisnk/clawd-pet/main/assets/icon.png" alt="Clawd In Love" width="128" height="128">
</p>

<h1 align="center">clawd-pet</h1>

<p align="center">
  Official Clawd mascot as a terminal Tamagotchi pet, with a cowsay collection.
</p>

`clawd-pet` has 75 pixel animations extracted from Claude Desktop, the Claude Code VS Code extension, Claude Code CLI, `claude.ai`, and `claude.dev`, plus the 3-row Unicode poses from Claude Code in the terminal. It needs Python 3.10 or newer and no other packages.

<p align="center">
  <img src="https://raw.githubusercontent.com/code-irisnk/clawd-pet/main/assets/previews/preview-tamagotchi.gif" alt="Clawd Tamagotchi care and compact mode preview" width="320">
  &nbsp;
  <img src="https://raw.githubusercontent.com/code-irisnk/clawd-pet/main/assets/previews/preview-minigame.gif" alt="Clawd Hula Hop mini-game and exercise preview" width="320">
</p>

## Install

Run the pet without installing anything:

```bash
uvx clawd-pet
```

Or install it with pip:

```bash
pip install clawd-pet
clawd-pet
```

On Arch Linux, install the [`clawd-pet`](https://aur.archlinux.org/packages/clawd-pet) AUR package by [code-irisnk](https://github.com/code-irisnk):

```bash
paru -S clawd-pet
```

On Windows, install from the personal [`code-irisnk/scoop-bucket`](https://github.com/code-irisnk/scoop-bucket) Scoop bucket:

```powershell
scoop bucket add irisnk https://github.com/code-irisnk/scoop-bucket
scoop install irisnk/clawd-pet
```

The `clawdsay` command and the cowfiles are not in the PyPI package. To use them, clone the repo:

```bash
git clone https://github.com/code-irisnk/clawd-pet.git
cd clawd-pet
./bin/clawd-pet
./bin/clawdsay "Hello from Clawd!"
```

To put both commands on your `PATH`:

```bash
ln -sf "$PWD/bin/clawd-pet" ~/.local/bin/clawd-pet
ln -sf "$PWD/bin/clawdsay" ~/.local/bin/clawdsay
```

`clawdsay` needs `cowsay` installed on your system.

## Tamagotchi

```bash
clawd-pet                  # HD half-block pixel mode (default)
clawd-pet --mode compact   # 3-row Claude Code terminal mode
clawd-pet --season christmas # preview the Christmas event (auto-active Dec 15 - Jan 5)
clawd-pet --poses          # print the compact terminal poses
```

Clawd chooses each of the 75 animations itself, based on its mood, vitals, schedule, care actions, mini-games, and seasonal events (such as the Christmas event from December 15 to January 5, which adds Snowman, Ice Skating, Snowboarding, Gift, Santa Bell, Hot Cocoa, Frozen, Santa Hat, Shivering, and Sleigh Ride animations, falling snow, and winter thoughts). You cannot switch animations by hand.

State is saved to `~/.local/share/clawd-pet/state.json`. When you reopen the app, it replays the time you were away.

### Gameplay

- Vitals track fullness, happiness, energy, hygiene, health, discipline, bond, context weight, credits, and floor messes.
- Five age stages run from Hatchling to Elder, with care-based titles and traits (Staff Engineer, Vibe Coder, Night Owl, Rubber Duck, Legacy Code).
- Bedtime and wake schedules follow local wall time. Leaving lights on past bedtime causes late-night coding, and turning lights off during the day lets a tired Clawd nap.
- Real attention calls mean a need is unmet. Fake calls happen now and then, and scolding one raises discipline.
- Play opens three mini-games (Which Way?, Ship It!, Hula Hop) and Exercise to shed excess context weight.
- Work runs a 45-second desktop shift that earns credits for snacks.
- Sickness needs medicine, with a 90-second cooldown between doses. At zero health, a Critical Care window opens. If you fail it, the pet goes into the Hall of Fame and a new generation starts.

### Controls

| Key | Action |
| --- | --- |
| `F` | Feed (meal or snack) |
| `P` | Play (mini-games and exercise) |
| `W` | Start a work shift |
| `C` | Clean messes |
| `L` | Toggle lights |
| `H` | Give medicine |
| `D` | Discipline during fake calls |
| `B` | Pet Clawd |
| `I` | Open stats, journal, and Hall of Fame |
| `?` | Open help |
| `Z` | Pause in Sitter mode |
| `M` | Toggle HD and compact display |
| `X` | Reset save |
| `Q` | Save and quit |

## Cowsay

`cows/` contains 84 canonical cowfiles (9 compact terminal poses and all 75 HD animation hero frames), plus legacy aliases listed in [cows/ALIASES.md](cows/ALIASES.md).

<p align="center">
  <img src="https://raw.githubusercontent.com/code-irisnk/clawd-pet/main/assets/previews/preview-cowsay.png" alt="clawdsay preview with compact, sleepy, and eureka cowfiles" width="360">
</p>

```bash
clawdsay --list
clawdsay "Hello from Clawd!"
clawdsay -f clawd-sleepy --think "zZz..."
clawdsay -f clawd-squint "Happy terracotta noises!"
clawdsay -f clawd-eureka "Found the bug!"
clawdsay -f clawd-breakdance "Tests pass!"
clawdsay -f clawd-late-night-coding "Just one more fix..."
clawdsay -t "Need coffee"
```

You can also use stock `cowsay` directly with `COWPATH`:

```bash
COWPATH="$PWD/cows:$COWPATH" cowsay -f clawd "Hi!"
```

## Development

Preview animations outside the game:

```bash
python3 -m clawd_pet.gallery --list
python3 -m clawd_pet.gallery breakdance
```

Re-extract the animations from local Claude Desktop and Claude Code VS Code installs, then rebuild the cowfiles:

```bash
python3 -m clawd_pet.rip_assets
python3 -m clawd_pet.cowsay_gen
```

Run the tests:

```bash
python3 -m unittest discover -s tests -v
```

## Contributing

All contributors operate under the Unslop Guidelines in [CONTRIBUTING.md](CONTRIBUTING.md).

## Credits

- Clawd is Anthropic's mascot for Claude Code. This is an unofficial terminal project.
- Terminal 2.1.108 pose documentation comes from [sheets.works/data-viz/clawd](https://sheets.works/data-viz/clawd).
- <a target="_blank" href="https://icons8.com/icon/jnxMwo9jVDOF/clawd-in-love">Clawd In Love</a> icon by <a target="_blank" href="https://icons8.com">Icons8</a>.
