<p align="center">
  <img src="assets/icon.png" alt="Clawd In Love" width="128" height="128">
</p>

<h1 align="center">clawd-pet</h1>

<p align="center">
  Anthropic's Clawd mascot as a terminal Tamagotchi pet and cowsay collection.
</p>

`clawd-pet` uses 28 pixel animations extracted from Claude Desktop and the Claude Code VS Code extension, plus the 3-row Unicode poses from Claude Code in the terminal. It runs with Python 3.10+ and the standard library only.

## Install

```bash
git clone https://github.com/code-irisnk/clawd-pet.git
cd clawd-pet

./bin/clawd-pet
./bin/clawdsay "Hello from Clawd!"
```

To add both commands to your `PATH`:

```bash
ln -sf "$PWD/bin/clawd-pet" ~/.local/bin/clawd-pet
ln -sf "$PWD/bin/clawdsay" ~/.local/bin/clawdsay
```

You can also install the Python package in editable mode:

```bash
pip install -e .
```

`clawdsay` requires `cowsay` on your system.

## Tamagotchi

```bash
clawd-pet                # HD half-block pixel mode (default)
clawd-pet --mode compact # 3-row Claude Code terminal mode
clawd-pet --poses        # print the compact terminal poses
```

Clawd picks all 28 animations on its own from its mood, vitals, schedule, care actions, and mini-games. The player cannot manually switch animations.

State is saved to `~/.local/share/clawd-pet/state.json` with deterministic offline catch-up when you reopen the app.

### Gameplay

- Vitals track fullness, happiness, energy, hygiene, health, discipline, bond, context weight, credits, and floor messes.
- Five age stages run from Hatchling to Elder, with care-based titles and traits (Staff Engineer, Vibe Coder, Night Owl, Rubber Duck, Legacy Code).
- Bedtime and wake schedules follow local wall time. Leaving lights on past bedtime causes late-night coding, and turning lights off during the day lets a tired Clawd nap.
- Real attention calls flag unmet needs, while occasional fake calls reward discipline when scolded.
- Play opens three mini-games (Which Way?, Ship It!, Hula Hop) and Exercise to shed excess context weight.
- Work runs a 45-second desktop shift that earns credits for snacks.
- Sickness requires medicine on a 90-second cooldown. Reaching zero health opens a Critical Care rescue window; failing it logs the pet in the Hall of Fame and starts a new generation.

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

`cows/` contains 35 canonical cowfiles (7 compact terminal poses and all 28 HD animation hero frames), plus legacy aliases listed in [cows/ALIASES.md](cows/ALIASES.md).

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

To preview animations outside the Tamagotchi:

```bash
python3 -m clawd_pet.gallery --list
python3 -m clawd_pet.gallery breakdance
```

To re-extract animations from local Claude Desktop and Claude Code VS Code installs and rebuild the cowfiles:

```bash
python3 -m clawd_pet.rip_assets
python3 -m clawd_pet.cowsay_gen
```

To run the test suite:

```bash
python3 -m unittest discover -s tests -v
```

## Contributing

All contributors operate under the Unslop Guidelines in [CONTRIBUTING.md](CONTRIBUTING.md).

## Credits

- Clawd is Anthropic's mascot for Claude Code. This is an unofficial terminal project.
- Terminal 2.1.108 pose documentation comes from [sheets.works/data-viz/clawd](https://sheets.works/data-viz/clawd).
- <a target="_blank" href="https://icons8.com/icon/jnxMwo9jVDOF/clawd-in-love">Clawd In Love</a> icon by <a target="_blank" href="https://icons8.com">Icons8</a>.
