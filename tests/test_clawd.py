"""Comprehensive tests for Clawd Pet overhaul: catalog, sprites, pet v2, behavior, minigames, TUI, cowsay."""

from __future__ import annotations

import json
import math
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from clawd_pet.animations import ANIM_CATALOG, ANIM_LIST, active_seasonal_event
from clawd_pet.behavior import BehaviorEngine, ClipSpec
from clawd_pet.cowsay_gen import LEGACY_ALIASES, generate_all
from clawd_pet.minigames import HulaHopGame, ShipItGame, WhichWayGame
from clawd_pet.pet import PetState, load_state, save_state
from clawd_pet.pixel_renderer import get_pixel_animation, load_ripped_animations
from clawd_pet.sprites import ANIMATIONS, Pose, render_pose
from clawd_pet.transitions import STEP_S, InBetween, draw, neutral_left, shift_columns
from clawd_pet.tui import BOX_WIDTH, ENCLOSURE_INNER, HD_STAGE_ROWS, TamagotchiApp, _parse_windows_key

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def strip_ansi(s: str) -> str:
    return ANSI_RE.sub("", s)


class TestAnimationCatalog(unittest.TestCase):
    def test_all_75_ripped_animations_are_mapped_one_to_one(self) -> None:
        raw = load_ripped_animations()
        self.assertEqual(len(raw), 75)
        self.assertEqual(len(ANIM_LIST), 75)
        catalog_sources = {a.source for a in ANIM_LIST}
        self.assertEqual(catalog_sources, set(raw.keys()))

        for meta in ANIM_LIST:
            px = get_pixel_animation(meta.id)
            self.assertIsNotNone(px, f"Missing pixel animation for {meta.id}")
            assert px is not None
            self.assertLessEqual(px.w, ENCLOSURE_INNER, f"{meta.id} width cropped")
            self.assertLessEqual((px.h + 1) // 2, HD_STAGE_ROWS, f"{meta.id} height cropped")
            self.assertIn(meta.compact, ANIMATIONS, f"{meta.id} compact fallback {meta.compact!r} missing")
            # Verify normal and flipped rendering fit exact enclosure dimensions
            for flip in (False, True):
                rows = px.render_frame(meta.hero_frame, target_w=ENCLOSURE_INNER, target_h_rows=HD_STAGE_ROWS, flip=flip)
                self.assertEqual(len(rows), HD_STAGE_ROWS)
                for row in rows:
                    self.assertEqual(len(strip_ansi(row)), ENCLOSURE_INNER)

    def test_body_anchor_aligns_asymmetric_animations_to_default(self) -> None:
        sway = get_pixel_animation("sway")
        assert sway is not None and sway.anchor_x is not None
        target_cx = (ENCLOSURE_INNER - 1) / 2.0
        for cid in ("coffee", "cocoa", "arcade", "laptop", "late_night_coding", "rose", "gift"):
            px = get_pixel_animation(cid)
            assert px is not None and px.anchor_x is not None
            for flip in (False, True):
                eff_cx = (px.w - 1 - px.anchor_x) if flip else px.anchor_x
                max_left = ENCLOSURE_INNER - px.w
                left_pad = max(0, min(max_left, int(round(target_cx - eff_cx))))
                self.assertLessEqual(abs((left_pad + eff_cx) - target_cx), 1.0, f"{cid} (flip={flip}) drifted")


class TestClawdLooksConsistent(unittest.TestCase):
    def test_body_and_shade_colors_match_in_every_animation(self) -> None:
        body, shade = "#d97757", "#bf694d"
        for name, px in load_ripped_animations().items():
            self.assertIn(body, px.palette_hex, name)
            for hx in px.palette_hex:
                rgb = tuple(int(hx[i : i + 2], 16) for i in (1, 3, 5))
                for ref in (body, shade):
                    ref_rgb = tuple(int(ref[i : i + 2], 16) for i in (1, 3, 5))
                    if hx not in (body, shade):
                        self.assertGreater(math.dist(rgb, ref_rgb), 20, f"{name} has off-color {hx}")

    def test_frozen_starts_and_ends_on_the_undistorted_neutral_pose(self) -> None:
        def stage(anim_id: str, frame: int) -> list:
            px = get_pixel_animation(anim_id)
            assert px is not None
            grid = px.compose_frame(frame, target_w=ENCLOSURE_INNER, target_h_rows=HD_STAGE_ROWS)
            return [[rgb and sum(rgb) > 100 for rgb in row] for row in grid]

        neutral = stage("look_around", 0)
        self.assertEqual(stage("frozen", 0), neutral)
        self.assertEqual(stage("frozen", -1), neutral)


class TestClipTransitions(unittest.TestCase):
    def _engine(self, anim_id: str, loops: int = 1) -> BehaviorEngine:
        eng = BehaviorEngine(event_override="none")
        eng.current = ClipSpec(anim_id, loops=loops)
        eng.started_at = 100.0
        return eng

    def _stage(self, eng: BehaviorEngine, now: float) -> list:
        grid, _ = eng.compose_stage(now, ENCLOSURE_INNER, HD_STAGE_ROWS)
        assert grid is not None
        return grid

    def test_drawn_neutral_pose_matches_the_official_one(self) -> None:
        px = get_pixel_animation("look_around")
        assert px is not None
        official = px.compose_frame(0, target_w=ENCLOSURE_INNER, target_h_rows=HD_STAGE_ROWS)
        self.assertEqual(draw(InBetween("neutral", 10), ENCLOSURE_INNER, HD_STAGE_ROWS), official)

    def test_every_clip_joins_neutral_or_is_marked(self) -> None:
        neutral = draw(InBetween("neutral", 10), ENCLOSURE_INNER, HD_STAGE_ROWS)
        for meta in ANIM_LIST:
            if meta.enter:
                continue
            px = get_pixel_animation(meta.id)
            assert px is not None
            grid = px.compose_frame(0, target_w=ENCLOSURE_INNER, target_h_rows=HD_STAGE_ROWS)
            dx = 10 - neutral_left(px, False, 0)
            # Sources use pure or near-black eyes, so compare all dark pixels as equal
            off = sum(
                a != b and not (a and b and max(sum(a), sum(b)) < 70)
                for ra, rb in zip(shift_columns(grid, dx), neutral)
                for a, b in zip(ra, rb)
            )
            # Racing Car was scaled down to fit, so its neutral pose is one pixel short
            allowed = 100 if meta.id == "racing_car" else 0
            self.assertLessEqual(off, allowed, f"{meta.id} is distorted or needs an enter/leave mark")

    def test_joined_clips_start_at_once_and_interruptions_duck_first(self) -> None:
        eng = self._engine("look_around")
        eng.emit("pet_happy", now=100.0)
        self.assertEqual(eng.in_betweens, [])
        self.assertEqual(eng.started_at, 100.0)

        eng = self._engine("jump")
        eng.emit("pet_happy", now=101.0)
        self.assertEqual([f.pose for f in eng.in_betweens], ["duck", "crouch"])
        self.assertAlmostEqual(eng.started_at, 101.0 + 2 * STEP_S)
        self.assertGreater(eng.busy_until, eng.started_at)
        for now in (101.0, eng.started_at - 1e-9, eng.started_at):
            self._stage(eng, now)  # float slivers at either end must not run past the frames

    def test_hat_drops_on_and_lifts_off(self) -> None:
        def hat_top(grid: list) -> int:
            return min(y for y, row in enumerate(grid) if any(rgb == (213, 84, 80) for rgb in row))

        eng = self._engine("sway", loops=0)
        eng._play(ClipSpec("santa"), 100.0, finished=True)
        tops = [hat_top(self._stage(eng, 100.0 + (i + 0.5) * STEP_S)) for i in range(4)]
        self.assertEqual(tops, sorted(tops))
        self.assertLess(tops[0], tops[-1])
        eng._play(ClipSpec("sway", loops=0), 110.0, finished=True)
        self.assertEqual(len(eng.in_betweens), 3)

    def test_finished_clip_holds_its_last_frame_until_the_next_update(self) -> None:
        for anim_id, loops in (("wave", 1), ("run", 2)):
            eng = self._engine(anim_id, loops)
            end = 100.0 + eng._clip_duration(eng.current)
            self.assertEqual(self._stage(eng, end + 0.01), self._stage(eng, end - 0.01), anim_id)

    def test_clawd_walks_to_fit_a_wide_clip_and_stays_there(self) -> None:
        def standing_left(grid: list) -> int:
            return next(x for x in range(ENCLOSURE_INNER) if any(row[x] for row in grid))

        eng = self._engine("sway", loops=0)
        eng.x_offset = 6
        eng._play(ClipSpec("blooming"), 100.0, finished=True)
        self.assertEqual({f.pose for f in eng.in_betweens}, {"walk"})
        lefts = [f.left for f in eng.in_betweens]
        self.assertEqual(lefts, sorted(lefts, reverse=True))
        spot = standing_left(self._stage(eng, eng.started_at))
        self.assertEqual(lefts[-1], spot)
        eng._play(ClipSpec("sway", loops=0), 200.0, finished=True)
        self.assertEqual(eng.in_betweens, [])
        self.assertEqual(standing_left(self._stage(eng, 200.0)), spot)

    def test_walking_covers_no_ground_while_standing_still(self) -> None:
        eng = self._engine("look_around")
        neutral = draw(InBetween("neutral", 10), ENCLOSURE_INNER, HD_STAGE_ROWS)
        out, _, back = eng._offstage_scene(next(a for a in ANIM_LIST if a.id == "pool"), False, 1.0)
        for clip, frames in ((out, range(0, 4)), (back, range(25, 28))):
            eng._play(clip, 100.0, finished=True)
            for f in frames:
                self.assertEqual(self._stage(eng, 100.0 + (f + 0.5) / (12.0 * 1.6)), neutral)

    def test_offstage_scenes_never_share_a_cut_with_standing_clawd(self) -> None:
        scenes = [a for a in ANIM_LIST if a.enter == "offstage"]
        self.assertEqual({a.id for a in scenes}, {"cooking", "arcade", "pool", "snowboarding", "lurking"})
        for meta in scenes:
            for flip in (False, True) if meta.flippable else (False,):
                eng = self._engine("look_around")
                chain = eng._offstage_scene(meta, flip, 1.0)
                self.assertEqual([c.anim_id for c in chain], ["walk", meta.id, "walk"])
                neutral = draw(InBetween("neutral", 10), ENCLOSURE_INNER, HD_STAGE_ROWS)
                now = 100.0
                for i, clip in enumerate(chain):
                    eng._play(clip, now, finished=True)
                    self.assertEqual(eng.in_betweens, [])
                    first = self._stage(eng, now)
                    now += eng._clip_duration(clip)
                    last = self._stage(eng, now - 1e-3)
                    empty = [[None] * ENCLOSURE_INNER for _ in range(HD_STAGE_ROWS * 2)]
                    self.assertEqual(first, neutral if i == 0 else empty, f"{meta.id} clip {i} start")
                    self.assertEqual(last, neutral if i == 2 else empty, f"{meta.id} clip {i} end")

    def test_ambient_switch_waits_for_the_sway_loop_to_finish(self) -> None:
        eng = BehaviorEngine(event_override="none")
        state = PetState()
        state.schedule_window = lambda now=None: (False, False)  # type: ignore[method-assign]
        sway = get_pixel_animation("sway")
        assert sway is not None
        loop_s = len(sway.frames) / ANIM_CATALOG["sway"].fps

        eng.current = ClipSpec("sway", loops=0)
        clip = eng.current
        eng.started_at = 100.0
        eng.next_ambient_switch = 100.0 + loop_s * 1.4
        eng.update(state, now=100.0 + loop_s * 1.9)
        self.assertIs(eng.current, clip)
        eng.update(state, now=100.0 + loop_s * 2.0 + 0.01)
        self.assertIsNot(eng.current, clip)


class TestCompactSprites(unittest.TestCase):
    def test_compact_closed_and_squint_eyes_and_geometry(self) -> None:
        for aname, poses in ANIMATIONS.items():
            self.assertGreater(len(poses), 0)
            for idx, pose in enumerate(poses):
                rows = render_pose(pose, color=True)
                self.assertEqual(len(rows), 4)
                vis_rows = [strip_ansi(r) for r in rows]
                for r in vis_rows:
                    self.assertEqual(len(r), 9)
                head_r, body_r, feet_r = (vis_rows[0], vis_rows[1], vis_rows[2]) if pose.jump else (vis_rows[1], vis_rows[2], vis_rows[3])
                self.assertNotIn("█████", head_r, f"{aname}[{idx}] faceless")
                self.assertNotIn("▖", body_r, f"{aname}[{idx}] detached left arm")
                self.assertNotIn("▗", body_r, f"{aname}[{idx}] detached right arm")
                self.assertEqual(feet_r[1], " ")
                self.assertEqual(feet_r[7], " ")

        # Verify thin closed eyes (━ or _) instead of giant half-cell black blocks
        closed_head = strip_ansi(render_pose(Pose(eyes="closed"), color=False)[1])
        self.assertTrue("━███━" in closed_head or "_███_" in closed_head, f"Unexpected closed eyes: {closed_head!r}")

        # Verify >< squint and heavy ✖✖ dead eyes at outer slots and bold ANSI on sleep/squint/dead
        squint_head = strip_ansi(render_pose(Pose(eyes="squint"), color=False)[1])
        self.assertIn(">███<", squint_head)
        dead_head = strip_ansi(render_pose(Pose(eyes="dead"), color=False)[1])
        self.assertIn("✖███✖", dead_head)
        for eye_name in ("closed", "squint", "dead"):
            self.assertIn("\x1b[1m", render_pose(Pose(eyes=eye_name), color=True)[1])

        # Verify horizontal vs top-diagonal look eye cutouts
        self.assertIn("▜███▜", strip_ansi(render_pose(Pose(eyes="left"), color=False)[1]))
        self.assertIn("▛███▛", strip_ansi(render_pose(Pose(eyes="right"), color=False)[1]))
        self.assertIn("▟███▟", strip_ansi(render_pose(Pose(eyes="top_left"), color=False)[1]))
        self.assertIn("▙███▙", strip_ansi(render_pose(Pose(eyes="top_right"), color=False)[1]))


class TestPetV2AndMigration(unittest.TestCase):
    def test_v1_migration_creates_backup_and_preserves_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            now = time.time()
            v1 = {
                "name": "OldClawd",
                "hunger": 72.0,
                "happiness": 64.0,
                "energy": 55.0,
                "hygiene": 80.0,
                "messes": 1,
                "sleeping": False,
                "sick": False,
                "xp": 45,
                "born_at": now - 4 * 86400,
                "last_tick": now - 30,
                "thought": "from v1",
            }
            p.write_text(json.dumps(v1), encoding="utf-8")
            loaded = load_state(p, now=now)
            self.assertTrue((Path(td) / "state.v1.bak").exists())
            self.assertEqual(loaded.name, "OldClawd")
            self.assertEqual(loaded.stage, "teen")
            self.assertEqual(loaded.title, "Intern")
            self.assertEqual(loaded.xp, 45)
            self.assertAlmostEqual(loaded.hunger, 72.0, delta=1.0)

    def test_offline_catchup_is_fair_and_never_kills_offline(self) -> None:
        now = time.time()
        pet = PetState(born_at=now - 5 * 86400, last_tick=now - 48 * 3600, sick=True, health=20.0)
        summary = pet.simulate_offline(now=now)
        self.assertIsNotNone(summary)
        assert summary is not None
        self.assertFalse(pet.deprecated)
        self.assertGreaterEqual(pet.health, 1.0)
        self.assertTrue(pet.is_critical)
        self.assertEqual(pet.critical_window_s, 7200.0)  # 2h rescue window

    def test_care_actions_refusal_discipline_work_and_new_gen(self) -> None:
        pet = PetState(hunger=98.0, credits=20, discipline=30.0)
        # 3 full refusals escalate to ignored -> facepalm
        ev1, _ = pet.feed_meal()
        self.assertEqual(ev1, "meal_refused")
        pet.cooldowns.clear()
        ev2, _ = pet.feed_meal()
        self.assertEqual(ev2, "meal_refused")
        pet.cooldowns.clear()
        ev3, msg3 = pet.feed_meal()
        self.assertEqual(ev3, "ignored")
        self.assertIn("ignoring", msg3)

        # Fake call disciplined properly boosts discipline
        pet.pending_call = {"kind": "fake", "fake": True, "since": time.time(), "mistake_counted": False}
        ev_d, _ = pet.discipline_scold()
        self.assertEqual(ev_d, "scold_right")
        self.assertEqual(pet.discipline, 42.0)

        # Work shift starts and finishes with credits
        ev_w, _ = pet.start_work()
        self.assertEqual(ev_w, "work_start")
        self.assertTrue(pet.is_working)
        pet._finish_work_shift(time.time(), random.Random(1))
        self.assertGreater(pet.credits, 20)

        # Deprecation -> New Generation
        pet._deprecate(time.time())
        self.assertTrue(pet.deprecated)
        self.assertEqual(len(pet.hall_of_fame), 1)
        pet.start_new_generation()
        self.assertEqual(pet.generation, 2)
        self.assertFalse(pet.deprecated)
        self.assertFalse(pet.hatched)

    def test_sitter_offline_does_not_double_count_paused_age(self) -> None:
        now = time.time()
        pet = PetState(born_at=now - 7200, last_tick=now - 3600)
        pet.sitter_active = True
        pet.sitter_since = now - 3600

        # Simulate reopening after 1h away in sitter mode
        pet.simulate_offline(now=now)
        self.assertAlmostEqual(pet.age_paused_s, 0.0, delta=1.0)
        self.assertAlmostEqual(pet.age_seconds, 3600.0, delta=2.0)

        # Resuming sitter mode records the pause once
        pet.toggle_sitter()
        self.assertFalse(pet.sitter_active)
        self.assertAlmostEqual(pet.age_paused_s, 3600.0, delta=2.0)
        self.assertAlmostEqual(pet.age_seconds, 3600.0, delta=2.0)

    def test_critical_care_recovers_immediately_when_fed_after_three_doses(self) -> None:
        now = time.time()
        pet = PetState(hunger=10.0, health=0.0, sick=True, critical_since=now - 60, doses_given=2)
        ev_med, _ = pet.give_medicine()
        self.assertEqual(ev_med, "heal")
        self.assertTrue(pet.is_critical)
        self.assertEqual(pet.doses_given, 3)

        ev_feed, _ = pet.feed_meal()
        self.assertEqual(ev_feed, "wake")
        self.assertFalse(pet.is_critical)
        self.assertFalse(pet.sick)
        self.assertEqual(pet.health, 35.0)
        self.assertEqual(pet.doses_given, 0)


class TestTUIAndMiniGames(unittest.TestCase):
    def test_no_manual_animation_switching_and_anti_mash(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = TamagotchiApp(state_path=Path(td) / "state.json", mode="hd")
            app.behavior.busy_until = 0.0
            before = app.behavior.current.anim_id

            # None of the old manual animation selector keys may change the animation
            for forbidden in ("a", ",", ".", "left", "right", " "):
                app.handle_keys([forbidden])
                self.assertEqual(app.behavior.current.anim_id, before, f"Key {forbidden!r} must not switch animation")

            # Button mashing burst collapses to 1 action per frame + triggers action lock
            bond_before = app.state.bond
            app.handle_keys(["b", "b", "b", "b", "b"])
            self.assertEqual(app.state.bond, bond_before + 4.0)
            self.assertTrue(app.behavior.is_busy())
            # Another mash while busy is ignored
            app.handle_keys(["b"])
            self.assertEqual(app.state.bond, bond_before + 4.0)

    def test_all_tui_scenes_align_to_exact_box_width(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for mode in ("hd", "compact"):
                for name in (None, "VeryLongClawdName"):
                    app = TamagotchiApp(state_path=Path(td) / f"{mode}-{name or 'default'}.json", name=name, mode=mode)
                    for scene in ("main", "feed_menu", "play_menu", "shop_menu", "info", "help", "reset_confirm", "deprecated"):
                        app.scene = scene
                        if scene == "info":
                            for pg in (0, 1, 2):
                                app.info_page = pg
                                for idx, line in enumerate(app.render_lines()):
                                    self.assertEqual(len(strip_ansi(line)), BOX_WIDTH, f"{mode}/info/{pg} L{idx}")
                        else:
                            for idx, line in enumerate(app.render_lines()):
                                self.assertEqual(len(strip_ansi(line)), BOX_WIDTH, f"{mode}/{scene} L{idx}: {strip_ansi(line)!r}")

            small = app._render_too_small(30, 10, 33)
            self.assertLessEqual(len(small), 10)
            for line in small:
                self.assertLessEqual(len(line), 30)

            # Large credits + old age + active work badge must never overflow BOX_WIDTH
            app.scene = "main"
            app.state.born_at = time.time() - (14 * 86400 + 23 * 3600)
            app.state.generation = 12
            app.state.credits = 999999
            app.state.work_until = time.time() + 45
            for idx, line in enumerate(app.render_lines()):
                self.assertEqual(len(strip_ansi(line)), BOX_WIDTH, f"big-credits L{idx}: {strip_ansi(line)!r}")

    def test_sleep_intro_plays_only_once(self) -> None:
        beh = BehaviorEngine()
        pet = PetState(asleep=True)
        beh.update(pet, now=0.0)
        px, _, clip = beh.current_hd_frame(now=0.0)
        self.assertEqual(clip.anim_id, "sleeping")
        assert px is not None
        fps = ANIM_CATALOG["sleeping"].fps
        expected = list(range(len(px.frames))) + list(range(10, len(px.frames))) * 2
        for tick, frame in enumerate(expected):
            now = (tick + 0.5) / fps
            beh.update(pet, now=now)
            self.assertEqual(beh.current_hd_frame(now=now)[1], frame, tick)

    def test_three_minigames_complete_cleanly(self) -> None:
        pet = PetState()
        beh = BehaviorEngine(rng=random.Random(42))

        # 1. Which Way? perfect run
        g1 = WhichWayGame(pet, beh, rng=random.Random(7))
        t = time.monotonic()
        while not g1.done:
            if g1.phase == "cue":
                g1.handle_key(g1.target_dir, t)
            t += 0.6
            g1.update(t)
        self.assertIsNotNone(g1.result)
        assert g1.result is not None
        self.assertEqual(g1.result.end_event, "game_perfect")

        # 2. Ship It! flawless run
        g2 = ShipItGame(pet, beh, rng=random.Random(7))
        t = time.monotonic()
        g2.handle_key(g2.target_key, t)
        g2.update(g2.end_at + 0.1)
        self.assertTrue(g2.done)
        assert g2.result is not None
        self.assertEqual(g2.result.end_event, "game_spark")

        # 3. Hula Hop full combo
        g3 = HulaHopGame(pet, beh, rng=random.Random(7))
        for bt in g3.beats:
            g3.handle_key(" ", bt)
            g3.update(bt + 0.01)
        g3.update(g3.beats[-1] + 0.2)
        self.assertTrue(g3.done)
        assert g3.result is not None
        self.assertEqual(g3.result.end_event, "game_breakdance")


class TestCowsay(unittest.TestCase):
    def test_all_canonical_cowfiles_and_aliases_run_with_cowsay(self) -> None:
        cows_dir = PROJECT_ROOT / "cows"
        with tempfile.TemporaryDirectory() as td:
            gen_dir = Path(td)
            written = generate_all(gen_dir)
            # 9 compact + 75 HD canonical cowfiles
            self.assertEqual(len(written), 84)
            self.assertTrue((gen_dir / "ALIASES.md").exists())
            # Verify checked-in cows/ matches generated output without mutating the repo
            for filename, gen_path in written.items():
                repo_path = cows_dir / filename
                self.assertTrue(repo_path.exists(), f"Missing checked-in cowfile: {filename}")
                self.assertEqual(
                    repo_path.read_text(encoding="utf-8"),
                    gen_path.read_text(encoding="utf-8"),
                    f"Checked-in cowfile out of sync: {filename}",
                )
            self.assertEqual(
                (cows_dir / "ALIASES.md").read_text(encoding="utf-8"),
                (gen_dir / "ALIASES.md").read_text(encoding="utf-8"),
            )

        if sys.platform == "win32" or shutil.which("cowsay") is None:
            self.skipTest("bin/clawdsay requires a POSIX shell and cowsay")

        clawdsay = PROJECT_ROOT / "bin" / "clawdsay"
        # Test all compact cows + representative HD cows + all legacy aliases
        sample = [
            "clawd", "clawd-plain", "clawd-arms-up", "clawd-look-left", "clawd-look-right",
            "clawd-look-top-left", "clawd-look-top-right",
            "clawd-sleepy", "clawd-squint",
            "clawd-sway", "clawd-eureka", "clawd-late-night-coding", "clawd-sleeping",
            "clawd-waking-up", "clawd-confetti", "clawd-breakdance",
            "clawd-lurking", "clawd-racing-car", "clawd-reading", "clawd-soccer",
            "clawd-coffee", "clawd-cooking", "clawd-snowman", "clawd-ice-skating", "clawd-gift",
            *[a[:-4] for a in LEGACY_ALIASES],
        ]
        for stem in sample:
            proc = subprocess.run(
                [str(clawdsay), "-f", stem, "Hello Clawd!"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Hello Clawd!", proc.stdout)

        proc_list = subprocess.run(
            [str(clawdsay), "--list"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertNotIn("ALIASES.md", proc_list.stdout)
        self.assertIn("clawd-eureka", proc_list.stdout)

        proc_tired = subprocess.run(
            [str(clawdsay), "-t", "--think", "Need nap"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("Need nap", proc_tired.stdout)
        self.assertIn("━", proc_tired.stdout)


class TestWindowsCompat(unittest.TestCase):
    def test_parse_windows_key_mappings(self) -> None:
        self.assertEqual(_parse_windows_key("\xe0", "H"), "up")
        self.assertEqual(_parse_windows_key("\xe0", "P"), "down")
        self.assertEqual(_parse_windows_key("\xe0", "K"), "left")
        self.assertEqual(_parse_windows_key("\x00", "M"), "right")
        self.assertIsNone(_parse_windows_key("\x00", "Z"))
        self.assertEqual(_parse_windows_key("\x1b"), "escape")
        self.assertEqual(_parse_windows_key("\x03"), "ctrl_c")
        self.assertEqual(_parse_windows_key("\r"), "enter")
        self.assertEqual(_parse_windows_key("\n"), "enter")
        self.assertEqual(_parse_windows_key("\x08"), "backspace")
        self.assertEqual(_parse_windows_key("\x7f"), "backspace")
        self.assertEqual(_parse_windows_key("q"), "q")
        self.assertEqual(_parse_windows_key(" "), " ")
        self.assertIsNone(_parse_windows_key("\x01"))

    def test_tui_imports_and_drains_on_simulated_win32(self) -> None:
        script = """
import ctypes, datetime, os, re, shutil, signal, sys, time, types
from pathlib import Path

sys.platform = "win32"
for mod in ("termios", "tty", "select"):
    sys.modules[mod] = None

queue = ["\\xe0", "K", "q", "\\r"]
msvcrt = types.ModuleType("msvcrt")
msvcrt.kbhit = lambda: bool(queue)
msvcrt.getwch = lambda: queue.pop(0)
sys.modules["msvcrt"] = msvcrt

from clawd_pet.tui import IS_WINDOWS, _drain_windows_input
assert IS_WINDOWS is True
assert _drain_windows_input() == ["left", "q", "enter"]
assert _drain_windows_input() == []
"""
        proc = subprocess.run(
            ["python3", "-c", script],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")


class TestSickBehaviorStability(unittest.TestCase):
    def test_sick_does_not_flicker_or_jump_during_bedtime_or_calls(self) -> None:
        from clawd_pet.behavior import BehaviorEngine

        state = PetState(name="SickClawd")
        state.sick = True
        state.energy = 80.0
        state.lights_off = False
        state.pending_call = {"kind": "sick", "raised_at": 0.0, "label": "Needs medicine"}
        # Force bedtime window (in_bed=True, drowsy=False)
        state.schedule_window = lambda now=None: (True, False)  # type: ignore[method-assign]

        eng = BehaviorEngine()
        eng.next_ambient_switch = 0.0

        t0 = time.monotonic() + 20.0
        eng.update(state, now=t0)
        self.assertEqual(eng.active_clip().anim_id, "dizzy")
        self.assertEqual(eng.active_clip().loops, 0)

        seen_indices = []
        for step in range(1, 30):
            t = t0 + step * (1.0 / 15.0)
            eng.update(state, now=t)
            clip = eng.active_clip()
            self.assertEqual(clip.anim_id, "dizzy")
            self.assertEqual(clip.loops, 0)
            self.assertEqual(eng.x_offset, 0)
            _, idx, _ = eng.current_hd_frame(now=t)
            seen_indices.append(idx)

        # Verify frames actually advance instead of resetting to 0
        self.assertGreater(len(set(seen_indices)), 5)

    def test_sick_tired_block_transitions_cleanly_without_sway_flash(self) -> None:
        from clawd_pet.behavior import BehaviorEngine

        state = PetState(name="SickClawd")
        state.sick = True
        state.schedule_window = lambda now=None: (False, True)  # type: ignore[method-assign]

        eng = BehaviorEngine()
        t0 = 200.0
        eng.emit("tired_block", now=t0)
        self.assertEqual(eng.active_clip().anim_id, "dizzy")
        self.assertEqual(eng.active_clip().loops, 1)

        # Jump past the 1-loop duration
        t_after = t0 + 10.0
        eng.update(state, now=t_after)
        self.assertEqual(eng.active_clip().anim_id, "dizzy")
        self.assertEqual(eng.active_clip().loops, 0)


class TestPlatformResilience(unittest.TestCase):
    def test_state_lock_blocks_second_instance_until_released(self) -> None:
        from clawd_pet.pet import StateLock, StateLockedError

        with tempfile.TemporaryDirectory() as td:
            state_path = Path(td) / "state.json"
            with StateLock(state_path):
                with self.assertRaises(StateLockedError):
                    with StateLock(state_path, timeout=0.0):
                        pass
            # After release, locking succeeds again
            with StateLock(state_path):
                pass

    def test_get_state_path_respects_xdg_and_env_override(self) -> None:
        import os
        from unittest import mock
        from clawd_pet import pet as pet_mod

        with tempfile.TemporaryDirectory() as td:
            fake_default = Path(td) / "nonexistent" / "state.json"
            with mock.patch.object(pet_mod, "DEFAULT_STATE_PATH", fake_default):
                with mock.patch.dict(os.environ, {"XDG_DATA_HOME": td}, clear=False):
                    os.environ.pop("CLAWD_PET_STATE", None)
                    p = pet_mod.get_state_path()
                    if sys.platform != "win32":
                        self.assertEqual(p, Path(td) / "clawd-pet" / "state.json")

                custom = str(Path(td) / "custom.json")
                with mock.patch.dict(os.environ, {"CLAWD_PET_STATE": custom}, clear=False):
                    self.assertEqual(pet_mod.get_state_path(), Path(custom))

    def test_color_mode_detection_and_256_quantization(self) -> None:
        import os
        from unittest import mock
        from clawd_pet.sprites import CLAWD_BODY_RGB, bg, detect_color_mode, fg, rgb_to_256

        idx = rgb_to_256(CLAWD_BODY_RGB)
        self.assertTrue(16 <= idx <= 255)
        self.assertEqual(fg(CLAWD_BODY_RGB, color_mode="none"), "")
        self.assertEqual(bg(CLAWD_BODY_RGB, color_mode="none"), "")
        self.assertEqual(fg(CLAWD_BODY_RGB, color_mode="256"), f"\x1b[38;5;{idx}m")
        self.assertEqual(fg(CLAWD_BODY_RGB, color_mode="truecolor"), "\x1b[38;2;217;119;87m")

        with mock.patch.dict(os.environ, {"NO_COLOR": "1"}, clear=True):
            self.assertEqual(detect_color_mode(), "none")
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True):
            self.assertEqual(detect_color_mode(), "256")
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color", "COLORTERM": "truecolor"}, clear=True):
            self.assertEqual(detect_color_mode(), "truecolor")

    def test_bell_toggle_and_attention_call_trigger(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = TamagotchiApp(state_path=Path(td) / "state.json", mode="compact")
            self.assertFalse(app.state.settings.get("bell", False))
            app.handle_keys(["!"])
            self.assertTrue(app.state.settings["bell"])

            app.state.pending_call = {"kind": "hunger", "fake": False, "since": time.time(), "mistake_counted": False}
            app.step_frame(time.monotonic())
            self.assertTrue(app._pending_bell)


class TestCLIStatus(unittest.TestCase):
    def test_status_and_json_flags_are_readonly(self) -> None:
        import io
        from contextlib import redirect_stdout
        from clawd_pet.cli import main as cli_main

        with tempfile.TemporaryDirectory() as td:
            state_path = Path(td) / "state.json"
            pet = PetState(name="StatusClawd", hunger=15.0, credits=42)
            pet.pending_call = {"kind": "hunger", "fake": False, "since": time.time(), "mistake_counted": False}
            save_state(pet, state_path)
            before_bytes = state_path.read_bytes()

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["--state", str(state_path), "--status", "--no-color"])
            self.assertEqual(rc, 0)
            out = buf.getvalue().strip()
            self.assertIn("StatusClawd", out)
            self.assertIn("FUL:15", out)
            self.assertIn("!FUL", out)
            self.assertNotIn("\x1b[", out)

            buf_json = io.StringIO()
            with redirect_stdout(buf_json):
                rc = cli_main(["--state", str(state_path), "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf_json.getvalue())
            self.assertEqual(data["name"], "StatusClawd")
            self.assertEqual(data["credits"], 42)
            self.assertEqual(data["pending_call"], "hunger")
            self.assertEqual(data["stats"]["hunger"], 15)

            # Confirm state.json was never modified by --status / --json
            self.assertEqual(state_path.read_bytes(), before_bytes)


class TestCLIHookEvents(unittest.TestCase):
    def test_event_cli_applies_reward_and_rate_limits(self) -> None:
        import io
        from contextlib import redirect_stdout
        from clawd_pet.cli import main as cli_main
        from clawd_pet.pet import StateLock

        with tempfile.TemporaryDirectory() as td:
            state_path = Path(td) / "state.json"
            pet = PetState(name="HookClawd", credits=10, xp=0)
            save_state(pet, state_path)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["--state", str(state_path), "--event", "commit"])
            self.assertEqual(rc, 0)
            self.assertIn("+¢5", buf.getvalue())

            reloaded = load_state(state_path, readonly=True)
            self.assertEqual(reloaded.credits, 15)
            self.assertEqual(reloaded.xp, 4)
            self.assertEqual(reloaded.pending_reaction, "work_done")

            # Second immediate call of the same event is rate-limited
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli_main(["--state", str(state_path), "--event", "commit"])
            self.assertEqual(rc2, 0)
            self.assertIn("rate-limited", buf2.getvalue())
            self.assertEqual(load_state(state_path, readonly=True).credits, 15)

            # Different event succeeds immediately
            buf3 = io.StringIO()
            with redirect_stdout(buf3):
                rc3 = cli_main(["--state", str(state_path), "--event", "tests-pass"])
            self.assertEqual(rc3, 0)
            self.assertEqual(load_state(state_path, readonly=True).credits, 21)

            # While locked by another instance, --event exits cleanly with code 1
            with StateLock(state_path):
                rc_locked = cli_main(["--state", str(state_path), "--event", "session-done"])
            self.assertEqual(rc_locked, 1)


class TestShopXPAndTraits(unittest.TestCase):
    def test_shop_purchases_xp_levels_and_trait_summary(self) -> None:
        pet = PetState(credits=50, energy=50.0, happiness=50.0, discipline=20.0, weight_tokens=6_000, xp=0)
        self.assertEqual(pet.xp_level, 1)
        self.assertIn("Adult", pet.trait_summary())

        ev1, _ = pet.buy_item("coffee")
        self.assertEqual(ev1, "shop_coffee")
        self.assertEqual(pet.credits, 40)
        self.assertEqual(pet.energy, 75.0)
        pet.cooldowns.clear()

        ev2, _ = pet.buy_item("soccer")
        self.assertEqual(ev2, "shop_soccer")
        self.assertEqual(pet.credits, 25)
        self.assertEqual(pet.weight_tokens, 5_000)
        pet.cooldowns.clear()

        ev3, _ = pet.buy_item("book")
        self.assertEqual(ev3, "shop_book")
        self.assertEqual(pet.credits, 5)
        self.assertEqual(pet.discipline, 30.0)
        pet.cooldowns.clear()

        # Insufficient credits rejected cleanly
        ev4, msg4 = pet.buy_item("book")
        self.assertEqual(ev4, "meal_refused")
        self.assertIn("¢20", msg4)

        # XP levels scale work pay and traits expose readable descriptions
        pet.xp = 150
        self.assertEqual(pet.xp_level, 4)
        pet.traits = ["staff_engineer"]
        self.assertIn("1.5x work pay", pet.trait_summary())


class TestChristmasEvent(unittest.TestCase):
    def test_christmas_date_window_and_overrides(self) -> None:
        import datetime

        self.assertEqual(active_seasonal_event(today=datetime.date(2026, 12, 15), override="auto"), "christmas")
        self.assertEqual(active_seasonal_event(today=datetime.date(2026, 12, 25), override="auto"), "christmas")
        self.assertEqual(active_seasonal_event(today=datetime.date(2027, 1, 5), override="auto"), "christmas")
        self.assertIsNone(active_seasonal_event(today=datetime.date(2026, 12, 14), override="auto"))
        self.assertIsNone(active_seasonal_event(today=datetime.date(2027, 1, 6), override="auto"))
        self.assertIsNone(active_seasonal_event(today=datetime.date(2026, 7, 1), override="auto"))

        # Explicit overrides win over date
        self.assertEqual(active_seasonal_event(today=datetime.date(2026, 7, 1), override="christmas"), "christmas")
        self.assertIsNone(active_seasonal_event(today=datetime.date(2026, 12, 25), override="none"))

    def test_christmas_ambient_gating_and_tui_alignment(self) -> None:
        pet = PetState(happiness=75.0, energy=80.0, hunger=80.0, hygiene=90.0)
        # With event disabled, seasonal animations never appear in ambient picks
        eng_off = BehaviorEngine(rng=random.Random(1), event_override="none")
        seen_off = {c.anim_id for _ in range(300) for c in eng_off._pick_ambient(pet, now=10.0)}
        for seasonal in ("snowman", "ice_skating", "snowboarding", "gift", "bell", "cocoa", "frozen", "santa", "shivering", "sleigh"):
            self.assertNotIn(seasonal, seen_off)

        # With christmas enabled, seasonal animations appear in ambient picks
        eng_on = BehaviorEngine(rng=random.Random(1), event_override="christmas")
        seen_on = {c.anim_id for _ in range(400) for c in eng_on._pick_ambient(pet, now=10.0)}
        for seasonal in ("snowman", "ice_skating", "snowboarding", "gift", "bell", "cocoa", "santa", "sleigh"):
            self.assertIn(seasonal, seen_on)

        # TUI renders cleanly with exact BOX_WIDTH when snowfall and XMAS badge are active
        with tempfile.TemporaryDirectory() as td:
            app = TamagotchiApp(state_path=Path(td) / "xmas.json", mode="hd", event="christmas")
            lines = app.render_lines()
            self.assertIn("XMAS", strip_ansi(lines[2]))
            for idx, line in enumerate(lines):
                self.assertEqual(len(strip_ansi(line)), BOX_WIDTH, f"xmas L{idx}: {strip_ansi(line)!r}")


class TestPixelEditor(unittest.TestCase):
    def test_encode_decode_roundtrip_and_http_api(self) -> None:
        import threading
        import urllib.request
        from clawd_pet.editor import decode_entry, encode_animation, make_server
        from clawd_pet.pixel_renderer import RIPPED_JSON

        raw = json.loads(RIPPED_JSON.read_text(encoding="utf-8"))
        for key in ("Swaying", "RacingCar"):
            entry = raw[key]
            frames = decode_entry(entry)
            reencoded = encode_animation(
                w=entry["w"],
                h=entry["h"],
                fps=entry["fps"],
                palette=entry["palette"],
                frames=frames,
                source=entry["source"],
                category=entry["category"],
            )
            self.assertEqual(decode_entry(reencoded), frames)

        with self.assertRaises(ValueError):
            encode_animation(2, 2, 12.0, ["not-hex"], [[0, 0, 0, 0]])
        with self.assertRaises(ValueError):
            encode_animation(2, 2, 12.0, ["#000000"], [[0, 0]])

        with tempfile.TemporaryDirectory() as td:
            tmp_json = Path(td) / "ripped_animations.json"
            shutil.copy2(RIPPED_JSON, tmp_json)
            server = make_server(json_path=tmp_json, port=0)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                with urllib.request.urlopen(f"{base}/") as r:
                    self.assertEqual(r.status, 200)
                    self.assertIn("Clawd Pixel Editor", r.read().decode("utf-8"))

                with urllib.request.urlopen(f"{base}/api/animations") as r:
                    items = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(len(items), 75)

                with urllib.request.urlopen(f"{base}/api/animation/Swaying") as r:
                    anim = json.loads(r.read().decode("utf-8"))
                self.assertEqual(anim["key"], "Swaying")
                anim["frames"][0][0] = 0
                anim["frames"] = anim["frames"][:3]

                req = urllib.request.Request(
                    f"{base}/api/animation/Swaying",
                    data=json.dumps({
                        "w": anim["w"],
                        "h": anim["h"],
                        "fps": anim["fps"],
                        "palette": anim["palette"],
                        "frames": anim["frames"],
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req) as r:
                    resp = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(resp["ok"])
                    self.assertEqual(resp["frame_count"], 3)

                saved = json.loads(tmp_json.read_text(encoding="utf-8"))
                saved_frames = decode_entry(saved["Swaying"])
                self.assertEqual(len(saved_frames), 3)
                self.assertEqual(saved_frames[0][0], 0)
            finally:
                server.shutdown()
                server.server_close()


class TestMCPServer(unittest.TestCase):
    def test_mcp_stdio_protocol_tools_and_resources(self) -> None:
        import io
        from clawd_pet.mcp import ClawdMCPServer

        with tempfile.TemporaryDirectory() as td:
            state_path = Path(td) / "state.json"
            pet = PetState(name="MCPClawd", hunger=50.0, credits=25, xp=10)
            save_state(pet, state_path)

            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "clawd_status", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "clawd_care", "arguments": {"action": "feed_meal"}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "clawd_event", "arguments": {"event": "commit"}}},
                {"jsonrpc": "2.0", "id": 6, "method": "resources/list"},
                {"jsonrpc": "2.0", "id": 7, "method": "resources/read", "params": {"uri": "clawd://status"}},
                {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "clawd_care", "arguments": {"action": "nope"}}},
            ]
            out_buf = io.StringIO()
            server = ClawdMCPServer(state_path=state_path)
            rc = server.serve(inp=[json.dumps(r) + "\n" for r in requests], out=out_buf)
            self.assertEqual(rc, 0)

            responses = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
            # Notification produces no response -> 8 responses
            self.assertEqual([r["id"] for r in responses], [1, 2, 3, 4, 5, 6, 7, 8])

            self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "clawd-pet")
            tool_names = [t["name"] for t in responses[1]["result"]["tools"]]
            self.assertEqual(tool_names, ["clawd_status", "clawd_care", "clawd_event"])

            status_before = json.loads(responses[2]["result"]["content"][0]["text"])
            self.assertEqual(status_before["name"], "MCPClawd")
            self.assertEqual(status_before["stats"]["hunger"], 50)

            care_res = json.loads(responses[3]["result"]["content"][0]["text"])
            self.assertTrue(care_res["ok"])
            self.assertFalse(care_res["live_tui"])
            self.assertGreater(care_res["status"]["stats"]["hunger"], 50)

            ev_res = json.loads(responses[4]["result"]["content"][0]["text"])
            self.assertTrue(ev_res["ok"])
            self.assertTrue(ev_res["applied"])
            self.assertEqual(ev_res["status"]["credits"], 30)

            self.assertEqual(responses[5]["result"]["resources"][0]["uri"], "clawd://status")
            res_body = json.loads(responses[6]["result"]["contents"][0]["text"])
            self.assertEqual(res_body["credits"], 30)

            self.assertTrue(responses[7]["result"]["isError"])

    def test_mcp_live_tui_inbox_bridge(self) -> None:
        import threading
        from clawd_pet.mcp import dispatch_mutation
        from clawd_pet.pet import StateLock

        with tempfile.TemporaryDirectory() as td:
            state_path = Path(td) / "state.json"
            app = TamagotchiApp(state_path=state_path, name="LiveClawd", mode="compact")
            app.state.hunger = 40.0
            save_state(app.state, state_path)

            holder: dict[str, object] = {}
            with StateLock(state_path):
                def _call() -> None:
                    holder["res"] = dispatch_mutation(
                        state_path,
                        {"kind": "care", "action": "feed_meal"},
                        inbox_timeout=2.0,
                    )

                t = threading.Thread(target=_call)
                t.start()
                now = time.monotonic() + 1.0
                for step in range(40):
                    if not t.is_alive():
                        break
                    app.step_frame(now + step * 0.2)
                    time.sleep(0.02)
                t.join(timeout=2.0)

            res = holder.get("res")
            assert isinstance(res, dict)
            self.assertTrue(res["ok"])
            self.assertTrue(res["live_tui"])
            self.assertGreater(app.state.hunger, 40.0)
            self.assertEqual(app.behavior.current.anim_id, "excited")


if __name__ == "__main__":
    unittest.main()
