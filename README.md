# clawd-pet

The official Anthropic **Clawd** mascot — with all 28 pixel animations from Claude Desktop and the Claude Code VS Code extension plus the Claude Code terminal poses — turned into:

1. A zero-dependency, terminal-only **Tamagotchi pet** (`clawd-pet`) rendered in truecolor Unicode half-blocks (`▀`/`▄`/`█`) and compact 3-row mode.
2. A **cowsay / cowthink** collection (`clawdsay`) with all 28 HD poses and 7 compact terminal poses.

## Features

- **100% Organic Animation Engine**: All 28 official animations (`Swaying`, `Glancing`, `Looking Around`, `Walking`, `Crab Walk`, `Running`, `Jumping`, `Turning Around`, `Pointing`, `Excited`, `Happy Jump`, `Happy Dance`, `Waving`, `Thinking`, `Eureka!`, `Desktop Work`, `Laptop Coding`, `Late-Night Coding`, `Hula`, `Breakdance`, `Confetti!`, `Sparkler`, `Disappointed`, `Facepalm`, `Dizzy`, `Meditating`, `Sleeping`, `Waking Up`) are driven strictly by Clawd's vitals, mood, circadian cycle, care actions, and mini-games — never manually switched.
- **Full Tamagotchi Lifecycle & Vitals**: Fullness, Happiness, Energy, Hygiene, Health (`♥♥♥♥♥`), Discipline, Bond, Context Weight (`k ctx` with overflow risk), Credits (`¢`), Messes (`~`), and 5 age stages (`Hatchling` → `Junior` → `Teen` → `Adult` → `Elder`) with care-based titles & traits (`Staff Engineer`, `Vibe Coder`, `Night Owl`, `Rubber Duck`, `Legacy Code`).
- **Circadian Rhythm & Lights (`[L]`)**: Stage bedtimes, daytime naps when tired, autonomous late-night coding if you leave the lights on past bedtime, and morning auto-wake.
- **Attention Calls & Discipline (`[D]`)**: Real care alerts (`FUL`, `HAP`, `SIK`, `LGT`, `MSS`) plus mischievous fake calls (`CALL`) that reward Discipline when scolded.
- **3 Playable Mini-Games + Exercise (`[P]`)**:
  1. **Which Way?** — 5-round direction guessing (`←`/`→`)
  2. **Ship It!** — 20s `ASDFJKL` bug-squashing reaction game
  3. **Hula Hop** — 24-beat 100 BPM rhythm track (`Space`)
  4. **Exercise** — run & jump to trim Context Weight
- **Work Shifts (`[W]`)**: 45s desktop coding shift earning Credits (`¢`) with a 10% Eureka bonus.
- **Sickness, Medicine (`[H]`), Critical Care & Generations**: 90s dose cooldown, 30m (or 2h offline-return) Critical Care rescue, graceful deprecation to the Hall of Fame, and New Generation with bond carry-over.
- **Extras**: Sitter/Pause (`[Z]`), Info overlay (`[I]` — Stats & Traits, Journal, Hall of Fame), Help (`[?]`), HD/Compact toggle (`[M]`), anti-mash input debouncing, atomic v2 saves with offline catch-up, and thin closed/squint eyes (`─`/`><`) in Compact mode.

## Install & Run

Requires Python 3.10+ (standard library only, zero third-party dependencies). `cowsay` is optional for `clawdsay`.

```bash
git clone https://github.com/code-irisnk/clawd-pet.git
cd clawd-pet

# Run directly
./bin/clawd-pet
./bin/clawdsay "Hello from Clawd!"
```

Optional — put `clawd-pet` and `clawdsay` on your `PATH`:

```bash
ln -sf "$PWD/bin/clawd-pet" ~/.local/bin/clawd-pet
ln -sf "$PWD/bin/clawdsay" ~/.local/bin/clawdsay
```

Or install the Python package editable:

```bash
pip install -e .
```

## Usage

### Tamagotchi

```bash
clawd-pet                  # launch in HD pixel mode (default)
clawd-pet --mode compact   # launch in 3-row Claude Code terminal mode
clawd-pet --poses          # print the compact terminal poses
```

Controls:
- `[F]` Feed (Meal / Snack), `[P]` Play (3 mini-games + Exercise), `[W]` Work, `[C]` Clean, `[L]` Lights
- `[H]` Heal, `[D]` Discipline, `[B]` Pet, `[I]` Info, `[?]` Help
- `[Z]` Sitter/Pause, `[M]` Toggle HD/Compact, `[X]` Reset, `[Q]` Save & Quit

### Cowsay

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

Or use stock `cowsay` directly with `COWPATH`:

```bash
COWPATH="$PWD/cows:$COWPATH" cowsay -f clawd "Hi!"
```

### Standalone Asset Viewer

For inspecting animations outside the Tamagotchi:

```bash
python3 -m clawd_pet.gallery --list
python3 -m clawd_pet.gallery breakdance
```

### Re-extracting Local Assets

To re-extract animations from your local Claude Desktop and Claude Code VS Code installs:

```bash
python3 -m clawd_pet.rip_assets
python3 -m clawd_pet.cowsay_gen
```

## Credits & Disclaimer

Clawd is Anthropic's mascot for Claude Code. This is an unofficial fan/terminal project built for personal and educational use. Terminal 2.1.108 pose documentation referenced from [sheets.works/data-viz/clawd](https://sheets.works/data-viz/clawd).
