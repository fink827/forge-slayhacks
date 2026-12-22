"""A scripted stand-in for llama-server, for the tests and for looking at the page before there is a model.

NOT A MODEL. Its answers are written below by hand. It speaks the two requests FORGE makes of llama-server (GET /health,
POST /completion with "stream": true) and nothing else. It is not part of the server's image (only backend/forge is).

    python backend/scripts/llama_stand_in.py --port 8198 [--delay 0.02]

then start the backend with FORGE_OWN_MODEL_URL=http://127.0.0.1:8198 and FORGE_OWN_MODEL_NAME="stand-in, not a model".
"""
from __future__ import annotations

import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# What it says to a request that contains the words, one answer per proposal; the last one is repeated.
ANSWERS: list[tuple[str, list[str]]] = [
    ("clock spring", ["cannot FORGE has no springs, and one can't be made from its solid parts."]),
    ("nonsense", ["plate: plate petg lenght=90", "a plate with a motor on it, please", "plate: plate petg length=90 width="]),
    # a machine with no gripper for a request that asks for one at its end, and one with no camera for a request that asks for that (e2e/asked-gaps-1221.spec.ts)
    ("with a gripper at the end", ["from motor_stand\nbase: length=120 width=80\nwheel: diameter=50"]),
    ("with a camera on top", ["from motor_stand\nbase: length=120 width=80\nwheel: diameter=50"]),
    ("gripper", ["from gripper\nfinger_a: length=90\nduty payload_kg=0.12"]),
    # its first proposal puts a bigger gear between plates that are too small for it
    ("gear", ["from gear_reduction\ngear: teeth=64", "from gear_reduction\ngear: teeth=64\nback: length=145 width=110"]),
    ("l-bracket", ["from motor_stand\nbase: length=120 width=80\nwheel: diameter=50"]),
    # what round 5 wrote on 2026-12-21 for "a winch that lifts 5 kg with a hand-sized drum" and for "a robot arm that picks up a 200 g cup and drops it in a bin"
    ("hand-sized drum", ["name Spool on a motor\n"
                               "base: plate petg length=100 width=80 thickness=6 corner_holes=no\n"
                               "bracket: bracket petg base_length=50 upright_height=motor.flange+bracket.thickness+10 width=motor.flange+4 thickness=4 upright_holes=0 hole_diameter=3.4\n"
                               "motor: @nema17\n"
                               "spool: cylinder petg diameter=48 height=20\n"
                               "feature spool revolve mode=cut profile=[[spool.diameter/3,4],[spool.diameter/2+1,4],[spool.diameter/2+1,spool.height-4],[spool.diameter/3,spool.height-4]]\n"
                               "base.top > bracket.base_bottom dx=-(base.length/2-bracket.base_length/2)\n"
                               "bracket.upright_inner > motor.face\n"
                               "motor.shaft > spool.bottom +bracket.thickness+4\n"
                               "pass motor.pilot thru bracket c=0.3\n"
                               "bolt motor.mount_* thru bracket\n"
                               "bolt bracket.base_hole_* M3 thru bracket into base\n"
                               "pass motor.shaft thru spool c=0.1"]),
    ("drops it in a bin", ["name Arm turned by a motor\n"
                               "base: plate petg length=100 width=80 thickness=6 corner_holes=no\n"
                               "leg_*4: cylinder petg diameter=12 height=55\n"
                               "motor: @nema17\n"
                               "arm: box petg length=140 width=20 height=10\n"
                               "base.bottom > leg_*.top corners=base.length/2-8,base.width/2-8\n"
                               "base.bottom > motor.face\n"
                               "motor.shaft > arm.bottom +base.thickness+4 dx=arm.length/2-10\n"
                               "bolt leg_*.top M3 thru base into leg_*\n"
                               "pass motor.pilot thru base c=0.3\n"
                               "bolt motor.mount_* thru base\n"
                               "pass motor.shaft thru arm c=0.1"]),
    # what round six wrote on 2026-12-21 for "A robot arm that picks up a cup", served as the site serves it: a machine with no gripper, named "gripper"
    ("picks up a cup", ["name gripper\n"
                        "base: plate petg length=140 width=80 thickness=6 corner_holes=no\n"
                        "leg_*4: cylinder petg diameter=12 height=60\n"
                        "motor: @nema17\n"
                        "arm: box petg length=140 width=20 height=10\n"
                        "base.bottom > leg_*.top corners=base.length/2-8,base.width/2-8\n"
                        "base.bottom > motor.face\n"
                        "motor.shaft > arm.bottom +base.thickness+4 dx=arm.length/2-10\n"
                        "bolt leg_*.top M3 thru base into leg_*\n"
                        "pass motor.pilot thru base c=0.3\n"
                        "bolt motor.mount_* thru base\n"
                        "pass motor.shaft thru arm c=0.1"]),
    # a robot base with a load its motors can't drive, every time: it builds, and a check fails
    ("wobbly", ["from robot_base\nduty payload_kg=30"]),
    ("robot", ["from robot_base\nwheel_l: diameter=80\nduty payload_kg=1.5"]),
    # a motor that turns a disc and is screwed to nothing (the lesson "a motor with a disc")
    # what round 4 wrote on 2026-12-20: a box for "something that can hold my camera", every time; a stand when asked for "a stand that can hold my camera"
    ("a stand that can hold", ["name Stand with a back and a lip\nbase: plate petg length=80 width=80 thickness=6 corner_holes=no\nback: box petg length=base.length width=8 height=90\n"
                               "lip: box petg length=base.length width=8 height=12\nbase.top > back.bottom dy=base.width/4\nbase.top > lip.bottom dy=-base.width/4"]),
    ("hold my camera", ["name Box with a screwed-on lid\nbox: enclosure petg length=120 width=80 height=50"]),
    # what round 5 wrote for "a box with a lid" on 2026-12-20: one enclosure, bosses and lid on
    ("box with a lid", ["name Box with a screwed-on lid\nbox: enclosure petg"]),
    ("photographing", ["name Motor with a disc\nmotor: @nema17\ndisc: cylinder nylon diameter=200 height=8\nmotor.shaft > disc.bottom +4\npass motor.shaft thru disc c=0.1"]),

]
OTHERWISE = ["from motor_stand"]
# The same for a change to the machine on screen (systems/own_edit.py): by the words of the change, and by a part the machine has.
CHANGES: list[tuple[str, str, list[str]]] = [
    ("sturdier", "deck", ["deck: thickness=6*1.5"]),
    ("sturdier", "finger_a", ["finger_a: height=6*1.5"]),
    # its first answer leaves the motors hanging over the edge
    ("slimmer", "deck", ["deck: width=40", "deck: width=110"]),
    ("gibberish", "", ["deck, but nicer"]),
    ("springs", "", ["cannot FORGE has no springs."]),
]


def scripted(prompt: str) -> str:
    """The answer to a prompt: by the words of its first user turn, and by how many times FORGE has already said no."""
    turns = re.findall(r"<\|im_start\|>user\n(.*?)<\|im_end\|>", prompt, re.S)
    asked = turns[0].lower() if turns else ""
    machine, change, words_of_it = asked.partition("\n\nchange: ")
    if change:
        answers = next((a for words, part, a in CHANGES if words in words_of_it and re.search(rf"^{part}\b", machine, re.M)), ["cannot this stand-in has no answer for that."])
    else:
        answers = next((a for words, a in ANSWERS if words in asked), OTHERWISE)
    if len(turns) < 2:
        return answers[0]
    last = re.findall(r"<\|im_start\|>assistant\n(.*?)<\|im_end\|>", prompt, re.S)[-1]
    k = max((i for i, a in enumerate(answers) if a.split() == last.split()), default=0)
    return answers[min(k + 1, len(answers) - 1)]


class StandIn:
    """`script`: what to answer, one entry per question, before the answers above are used. An entry is the text; or a dict:
    {"status": 500} (with "type": the error's, as llama-server names it), {"text": .., "stop_type": "limit"}, {"hang": seconds}, {"broken": True} (the stream ends early)."""

    def __init__(self, port: int = 0, delay: float = 0.0, script: list | None = None):
        self.delay, self.script, self.healthy = delay, list(script or []), True
        self.requests: list[dict] = []
        self.left = threading.Event()        # a listener closed its connection before the answer was finished
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a) -> None:
                pass

            def _json(self, status: int, body: dict) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/health" and outer.healthy:
                    return self._json(200, {"status": "ok"})
                self._json(503, {"error": {"code": 503, "message": "Loading model", "type": "unavailable_error"}})

            def do_POST(self) -> None:  # noqa: N802
                ask = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(ask)
                say = outer.script.pop(0) if outer.script else scripted(ask["prompt"])
                say = {"text": say} if isinstance(say, str) else say
                if say.get("status"):
                    return self._json(say["status"], {"error": {"message": "stand-in: told to fail", "type": say.get("type", "server_error")}})
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    for _ in range(int(say.get("hang", 0) * 20)):
                        self._event({"content": "", "stop": False})
                        time.sleep(0.05)
                    words = re.findall(r"\s*\S{1,6}", say.get("text", ""))
                    for w in words:
                        self._event({"content": w, "stop": False})
                        time.sleep(outer.delay)
                    if not say.get("broken"):
                        self._event({"content": "", "stop": True, "stop_type": say.get("stop_type", "eos"),
                                     "tokens_evaluated": len(ask["prompt"]) // 4, "tokens_predicted": len(words)})
                except OSError:
                    outer.left.set()

            def _event(self, body: dict) -> None:
                self.wfile.write(b"data: " + json.dumps(body).encode() + b"\n\n")
                self.wfile.flush()

        class Server(ThreadingHTTPServer):
            daemon_threads = True

        self.server = Server(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--port", type=int, default=8198)
    a.add_argument("--delay", type=float, default=0.02, help="seconds per piece of text")
    o = a.parse_args()
    s = StandIn(o.port, o.delay)
    print(f"Stand-in for llama-server on {s.url}. Not a model: every answer is written by hand in this file.", flush=True)
    s.thread.join()
