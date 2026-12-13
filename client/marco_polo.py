"""Marco Polo game: move tag 10 or 11 to find the hidden target coordinate."""

import random
import sys

from robotparty import ArenaClient, Esp32Led

host = sys.argv[1] if len(sys.argv) > 1 else "dry-run"
bot_id = int(sys.argv[2]) if len(sys.argv) > 2 else None
target = (random.uniform(0.1, 0.9), random.uniform(0.1, 0.9))
print(f"Marco Polo! Target=({target[0]:.2f}, {target[1]:.2f}) -> ESP32={host}")

with ArenaClient() as arena, Esp32Led(host) as led:
    while True:
        state = arena.wait_state()
        bot = state.bot(bot_id) if state else None
        if bot is None:
            led.off()
            continue
        dist = bot.distance_to(*target)
        if dist <= 0.05:
            print(f"FOUND! ({bot.x:.2f}, {bot.y:.2f}) dist={dist:.3f}")
            led.flash(0.35)
            target = (random.uniform(0.1, 0.9), random.uniform(0.1, 0.9))
            print(f"New target=({target[0]:.2f}, {target[1]:.2f})")
        else:
            hz = led.blink_for_distance(dist)
            print(f"bot#{bot.id}=({bot.x:.2f},{bot.y:.2f}) dist={dist:.2f} hz={hz:.1f}")
