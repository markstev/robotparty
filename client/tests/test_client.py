"""Unit tests for the RobotParty Python client SDK and Marco Polo loop."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from robotparty import ArenaClient, BoardState, BotState, Esp32Led  # noqa: E402


class ClientSdkTests(unittest.TestCase):
    def test_board_state_bot_selection_and_distance(self) -> None:
        b11 = BotState(id=11, x=0.4, y=0.8, theta=0.0)
        state = BoardState(frame=1, t=1.0, calibrated=True, live=True, bots={11: b11})

        # Auto-selects tag 11 when only 11 is present
        self.assertEqual(state.bot(None), b11)
        self.assertEqual(state.bot(11), b11)
        self.assertIsNone(state.bot(10))
        self.assertAlmostEqual(b11.distance_to(0.1, 0.4), 0.5, places=6)

    def test_arena_client_handles_packets_and_drops_stale_frames(self) -> None:
        client = ArenaClient(start=False)
        seen: list[int] = []
        client.on_state(lambda s: seen.append(s.frame))

        pkt5 = json.dumps(
            {
                "frame": 5,
                "t": 10.0,
                "board": {"calibrated": True, "live": True},
                "bots": [{"id": 10, "x": 0.2, "y": 0.3, "theta": 0.5}],
            }
        ).encode("utf-8")
        pkt3 = json.dumps({"frame": 3, "t": 9.0, "board": {}, "bots": []}).encode("utf-8")

        s5 = client._handle_packet(pkt5)
        self.assertIsNotNone(s5)
        self.assertEqual(s5.bots[10].x, 0.2)

        # Out-of-order stale frame is dropped
        self.assertIsNone(client._handle_packet(pkt3))
        self.assertEqual(seen, [5])
        self.assertEqual(client.wait_state(timeout=0.05).frame, 5)
        self.assertIsNone(client.wait_state(timeout=0.02))

    def test_esp32_led_deduplicates_and_ramps_with_distance(self) -> None:
        led = Esp32Led("dry-run", min_hz_delta=0.25, min_interval=0.05)
        self.addCleanup(led.close)

        self.assertTrue(led.blink(2.0))
        self.assertFalse(led.blink(2.05))  # below min_hz_delta
        self.assertEqual(led.send_count, 1)

        time.sleep(0.06)
        self.assertTrue(led.blink(5.0))
        self.assertEqual(led.send_count, 2)

        hz_far = led.blink_for_distance(0.9)
        time.sleep(0.06)
        hz_near = led.blink_for_distance(0.1)
        self.assertGreater(hz_near, hz_far)

        self.assertTrue(led.off())
        self.assertFalse(led.off())  # deduplicates repeated off()

    def test_marco_polo_main_loop_at_most_20_non_import_lines(self) -> None:
        path = Path(__file__).resolve().parents[1] / "marco_polo.py"
        lines = path.read_text(encoding="utf-8").splitlines()
        code_lines = []
        for raw in lines:
            stripped = raw.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith('"""'):
                continue
            if stripped.startswith("import ") or stripped.startswith("from "):
                continue
            code_lines.append(stripped)

        self.assertLessEqual(
            len(code_lines),
            20,
            f"marco_polo.py has {len(code_lines)} non-import lines (max 20): {code_lines}",
        )


if __name__ == "__main__":
    unittest.main()
