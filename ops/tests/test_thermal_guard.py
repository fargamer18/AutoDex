"""Tests of the temperature guard's decisions with made-up readings (no systemd, no sensors).
    python3 -m pytest ops/tests      (or: python3 -m unittest discover ops/tests)"""
import importlib.util, pathlib, unittest

spec = importlib.util.spec_from_file_location("thermal_guard", pathlib.Path(__file__).resolve().parents[1] / "thermal_guard.py")
g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)  # importing runs nothing


def run(pol, seq, start=0.0, dt=2.0):
    """Feed (cpu, gpu) readings every dt seconds; return all actions and the time after the last one."""
    acts, now = [], start
    for c, gp in seq:
        acts += pol.decide({"cpu": c, "gpu": gp}, now); now += dt
    return acts, now


def kinds(acts): return [a for a in acts if a[0] != "log"]


class Limits(unittest.TestCase):
    def test_owner_marks(self):
        self.assertEqual(g.LIMITS["cpu"], {"reduce": 75, "throttle": 80, "suspend": 85, "emergency": 90, "resume": 70})
        self.assertEqual(g.LIMITS["resume_hold_s"], 60)
        self.assertEqual((g.LIMITS["break_every_s"], g.LIMITS["break_s"]), (3600, 720))

    def test_bands(self):
        for c, b in [(60, 0), (72, 0), (75, 1), (80, 2), (85, 3), (90, 4), (104, 4)]:
            self.assertEqual(g.band({"cpu": c, "gpu": 40}), b, c)
        self.assertEqual(g.band({"cpu": 60, "gpu": 81}), 3)  # GPU alone can suspend


class Decisions(unittest.TestCase):
    def test_cool_does_nothing(self):
        acts, _ = run(g.Policy(start_step=0), [(65, 40)] * 100)
        self.assertEqual(kinds(acts), [])

    def test_reduce_steps_every_6s(self):
        p = g.Policy(start_step=0); acts, _ = run(p, [(77, 40)] * 7)  # 14 s at 77
        self.assertEqual([a for a in kinds(acts)], [("quota", 1), ("quota", 2), ("quota", 3)])

    def test_hold_between_resume_and_reduce(self):
        p = g.Policy(start_step=0); run(p, [(77, 40)] * 4); s = p.step
        acts, _ = run(p, [(72, 40)] * 200, start=100)
        self.assertEqual(kinds(acts), []); self.assertEqual(p.step, s)

    def test_throttle_jumps_then_floor(self):
        p = g.Policy(start_step=0); acts, _ = run(p, [(81, 40)] * 7)
        self.assertEqual(kinds(acts), [("quota", 4), ("quota", 5)])

    def test_suspend_and_gradual_resume(self):
        p = g.Policy(start_step=0); acts, now = run(p, [(86, 40)])
        self.assertEqual(kinds(acts), [("freeze", "intensive")])
        acts, now = run(p, [(69, 40)] * 25, start=now)  # 50 s below 70: not yet
        self.assertNotIn(("thaw", None), acts)
        acts, now = run(p, [(71, 40)], start=now)        # back above 70 resets the 60 s
        acts, now = run(p, [(69, 40)] * 30, start=now)   # 58 s
        self.assertNotIn(("thaw", None), acts)
        acts, now = run(p, [(69, 40)] * 2, start=now)
        self.assertIn(("thaw", None), acts); self.assertEqual(p.step, 4)  # thawed at 200 %
        acts, now = run(p, [(65, 40)] * 31, start=now)   # one step per further 60 s
        self.assertEqual(kinds(acts), [("quota", 3)])

    def test_emergency_freezes_all_and_three_stop(self):
        p = g.Policy(start_step=0); acts, now = run(p, [(91, 40)])
        self.assertEqual(kinds(acts), [("freeze", "all")])
        for _ in range(2):
            _, now = run(p, [(60, 40)] * 32, start=now); _, now = run(p, [(92, 40)], start=now)
        self.assertTrue(p.stopped)

    def test_sensor_failure_fail_safe(self):
        p = g.Policy(start_step=0); acts, now = run(p, [(None, 40)])
        self.assertEqual(kinds(acts), [])                 # one miss tolerated
        acts, now = run(p, [(None, 40)], start=now)
        self.assertEqual(kinds(acts), [("freeze", "all")])
        acts, now = run(p, [(None, 40)] * 150, start=now)  # 5 min without readings
        self.assertIn(("stop", "intensive"), acts)

    def test_implausible_reading_is_a_failure(self):
        p = g.Policy(start_step=0); acts, _ = run(p, [(0.0, 40), (200.0, 40)])
        self.assertEqual(kinds(acts), [("freeze", "all")])

    def test_gpu_loss_counts_only_when_expected(self):
        acts, _ = run(g.Policy(gpu_expected=False, start_step=0), [(60, None)] * 5); self.assertEqual(kinds(acts), [])
        acts, _ = run(g.Policy(gpu_expected=True, start_step=0), [(60, None)] * 2); self.assertEqual(kinds(acts), [("freeze", "all")])

    def test_failure_recovery_needs_cool(self):
        p = g.Policy(start_step=0); _, now = run(p, [(None, 40)] * 3)
        acts, now = run(p, [(73, 40)] * 40, start=now); self.assertNotIn(("thaw", None), acts)
        acts, now = run(p, [(68, 40)] * 31, start=now); self.assertIn(("thaw", None), acts)

    def test_one_long_emergency_is_one_episode(self):
        p = g.Policy(start_step=0); run(p, [(95, 40)] * 60)  # 2 minutes above 90: one episode
        self.assertEqual(len(p.emergencies), 1); self.assertFalse(p.stopped)

    def test_new_jobs_start_at_500(self):
        p = g.Policy(); self.assertEqual(g.STEPS[p.step], 500)
        acts, _ = run(p, [(65, 40)] * 31); self.assertEqual(kinds(acts), [("quota", 1)])  # 800 % after 60 s cool

    def test_break_hold(self):
        p = g.Policy(start_step=0); p.frozen, p.hold_until = "intensive", 720
        acts, now = run(p, [(60, 40)] * 300); self.assertNotIn(("thaw", None), acts)  # 600 s, cool, but in the break
        acts, now = run(p, [(60, 40)] * 70, start=now); self.assertIn(("thaw", None), acts)


if __name__ == "__main__": unittest.main()
