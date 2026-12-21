"""The replay page's JS (arena/templates/replay.js), run in Node against real engine
frames. Skipped when Node isn't installed; it isn't a project dependency."""

import copy
import json
import os
import random
import shutil
import subprocess

import pytest

from arena.games.code_break import ALL_CODES, CodeBreak, make_secret
from arena.games.connect4 import Connect4
from arena.games.liars_dice import LiarsDice
from arena.games.split_deal import SplitDeal
from arena.games.werewolf import Werewolf, WerewolfDayFirst
from arena.games.word_link import WordLink
from arena.web import REPLAY_JS

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

RENDER = """
const R = require(process.env.REPLAY_JS);
let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => {
  const p = JSON.parse(input);
  console.log(JSON.stringify({
    frames: p.frames.map((f) => R.renderFrame(p.game, f, p.seats)),
    turns: p.turns.map((t) => R.describeTurn(t, p.seats)),
  }));
});
"""

EVIL = "<b>evil</b>"


def node(script: str, payload: dict) -> dict:
    out = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env={**os.environ, "REPLAY_JS": str(REPLAY_JS)},
        check=True,
    )
    return json.loads(out.stdout)


def random_game(game, n_players: int, seed: int):
    rng = random.Random(seed)
    s = game.initial_state(n_players, seed)
    frames = [game.spectator_view(s)]
    while not game.is_terminal(s):
        seat = game.current_player(s)
        s = game.apply(s, seat, rng.choice(game.legal_actions_hint(s, seat)))
        frames.append(game.spectator_view(s))
    return frames


def test_connect4_frames_render_a_board_and_the_result():
    frames = random_game(Connect4(), 2, 4)
    out = node(RENDER, {"game": "connect4", "seats": [EVIL, "o"], "frames": frames, "turns": []})
    first, final = out["frames"][0], out["frames"][-1]
    assert first.count('class="cell"') == 42 and "Move 1:" in first
    assert final.count("disc X") + final.count("disc O") == len(frames) - 1
    assert " wins" in final or "Draw" in final
    assert all(EVIL not in h and "&lt;b&gt;evil&lt;/b&gt;" in h for h in out["frames"][:1])


def test_liars_dice_frames_show_dice_bids_reveals_and_the_winner():
    frames = random_game(LiarsDice(), 3, 2)
    seats = [EVIL, "b", "c"]
    out = node(RENDER, {"game": "liars_dice", "seats": seats, "frames": frames, "turns": []})
    html = out["frames"]
    assert html[0].count('class="die') == 15 and "no bids yet this round" in html[0]
    with_bids = next(i for i, f in enumerate(frames) if f["bids"])
    assert "Bids: " in html[with_bids] and ' × <span class="die">' in html[with_bids]
    with_reveal = next(i for i, f in enumerate(frames) if f["last_reveal"])
    assert "Revealed:" in html[with_reveal] and "lost a die" in html[with_reveal]
    winner = seats[frames[-1]["winner"]].replace("<", "&lt;").replace(">", "&gt;")
    assert f"{winner} wins" in html[-1]
    assert not any(EVIL in h for h in html)


def code_break_frames(*codes, seed=7):
    game = CodeBreak()
    state = game.initial_state(2, seed)
    frames = [game.spectator_view(state)]
    for code in codes:
        state = game.apply(state, game.current_player(state), {"code": code})
        frames.append(game.spectator_view(state))
    return frames


def code_break_html(frames, seats=("a", "b")):
    data = {"game": "code_break", "seats": list(seats), "frames": frames, "turns": []}
    return node(RENDER, data)["frames"]


SECRET = make_secret(7)
WRONG = next(c for c in ALL_CODES if not set(c) & set(SECRET))


def test_code_break_frames_show_the_secret_both_sides_and_the_result():
    html = code_break_html(code_break_frames(SECRET, WRONG), [EVIL, "b"])
    assert "no guesses yet" in html[0] and "to guess" in html[0]
    assert html[1].count('class="peg p-') == 8  # the secret and one guess
    assert "4 exact, 0 colour" in html[1]
    assert "&lt;b&gt;evil&lt;/b&gt; wins" in html[-1]
    assert not any(EVIL in h for h in html)


def test_code_break_draws_and_skipped_guesses_render():
    game = CodeBreak()
    state = game.forfeit(game.initial_state(2, 7), 0)
    state = game.apply(state, 1, {"code": WRONG})
    skipped = game.spectator_view(state)
    html = code_break_html([skipped, code_break_frames(SECRET, SECRET)[-1]])
    assert "skipped" in html[0]
    assert "Draw" in html[1]


def test_code_break_ticks_each_solve_on_the_timeline():
    frames = code_break_frames(WRONG, SECRET)
    out = node(TIMELINE, {"game": "code_break", "seats": ["a", "b"], "frames": frames})
    assert "b solved it on guess 1" in str(out)


def split_deal_frames(*actions, seed=2):
    game = SplitDeal()
    state = game.initial_state(2, seed)
    frames = [game.spectator_view(state)]
    for action in actions:
        state = game.apply(state, game.current_player(state), action)
        frames.append(game.spectator_view(state))
    return frames


def test_split_deal_shows_values_offers_escaped_messages_and_the_deal():
    offer = {"action": "offer", "book": 0, "hat": 0, "ball": 0, "message": "<b>evil</b>"}
    frames = split_deal_frames(offer, {"action": "accept"})
    data = {"game": "split_deal", "seats": [EVIL, "b"], "frames": frames, "turns": []}
    html = node(RENDER, data)["frames"]
    assert "no offers yet" in html[0] and "6 offers left" in html[0]
    assert "keeps 0 book, 0 hat, 0 ball" in html[1]
    assert "&lt;b&gt;evil&lt;/b&gt;" in html[1]
    assert "Deal:" in html[2]
    assert not any(EVIL in h for h in html)


def test_split_deal_no_deal_and_its_timeline_tick():
    offer = {"action": "offer", "book": 0, "hat": 0, "ball": 0}
    frames = split_deal_frames(*[offer] * 12, {"action": "reject"})
    data = {"game": "split_deal", "seats": ["a", "b"], "frames": frames, "turns": []}
    assert "No deal" in node(RENDER, data)["frames"][-1]
    out = node(TIMELINE, {"game": "split_deal", "seats": ["a", "b"], "frames": frames})
    assert "No deal" in str(out)


def word_link_frames(*actions, seed=3):
    game = WordLink()
    state = game.initial_state(4, seed)
    frames = [game.spectator_view(state)]
    for action in actions:
        state = game.apply(state, game.current_player(state), action)
        frames.append(game.spectator_view(state))
    return frames


def test_word_link_shows_the_board_the_clues_the_trap_and_the_winner():
    state = WordLink().initial_state(4, 3)
    key = dict(zip(state.board, state.key, strict=True))
    trap = next(w for w, k in key.items() if k == "trap")
    frames = word_link_frames(
        {"word": "<b>evil</b>", "number": 1}, {"action": "guess", "word": trap}
    )
    seats = [EVIL, "b", "c", "d"]
    data = {"game": "word_link", "seats": seats, "frames": frames, "turns": []}
    html = node(RENDER, data)["frames"]
    assert html[0].count("wl-cell") == 16 and "no clues yet" in html[0]
    assert "clue-giver to act" in html[0]
    assert "&lt;b&gt;evil&lt;/b&gt; 1" in html[1]
    assert "c and d win" in html[2]
    assert "k-trap shown" in html[2]
    assert not any(EVIL in h for h in html)
    out = node(TIMELINE, {"game": "word_link", "seats": seats, "frames": frames})
    assert "hit the trap" in str(out)


def test_unknown_game_falls_back_to_the_raw_frame_and_turns_are_described():
    turns = [
        {"turn_no": 0, "seat": 0, "action": {"column": 3}, "forfeited": False,
         "attempts": 2, "error": "column 9 is out of range"},
        {"turn_no": 1, "seat": 1, "action": None, "forfeited": True, "attempts": 3, "error": None},
        {"turn_no": 2, "seat": 0, "action": {"column": 1}, "forfeited": False,
         "attempts": 1, "error": None, "label": "column 1"},
    ]  # fmt: skip
    out = node(RENDER, {"game": "chess", "seats": [EVIL, "b"], "frames": [{"x": EVIL}],
                        "turns": turns})  # fmt: skip
    assert out["frames"][0].startswith("<pre>") and EVIL not in out["frames"][0]
    assert "Turn 0: &lt;b&gt;evil&lt;/b&gt;" in out["turns"][0]
    assert "last rejected: column 9 is out of range" in out["turns"][0]
    assert out["turns"][1] == "Turn 1: b → forfeit after 3 invalid attempts"
    assert out["turns"][2] == "Turn 2: &lt;b&gt;evil&lt;/b&gt; → column 1"  # server label wins


STEP = """
const R = require(process.env.REPLAY_JS);
let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => {
  const data = JSON.parse(input);
  const els = {};
  const el = (id) => (els[id] ??= { innerHTML: "", textContent: "", value: "0", max: "0" });
  const rows = [1, 2, 3].map((n) => ({
    dataset: { frame: String(n) }, current: false,
    classList: { toggle(c, on) { rows[n - 1].current = on; } },
  }));
  let onKey;
  const doc = {
    getElementById: (id) => (id === "replay-data" ? { textContent: JSON.stringify(data) } : el(id)),
    querySelectorAll: () => rows,
    addEventListener: (_t, h) => (onKey = h),
  };
  R.initReplay(doc);
  const log = [];
  const snap = (what) => log.push([what, el("replay-label").textContent,
                                   rows.filter((r) => r.current).map((r) => r.dataset.frame)]);
  snap("init");
  el("replay-prev").onclick(); snap("prev");
  onKey({ key: "ArrowLeft" }); snap("left");
  el("replay-first").onclick(); snap("first");
  el("replay-prev").onclick(); snap("prev at start");
  rows[1].onclick(); snap("row 2");
  el("replay-pos").value = "1"; el("replay-pos").oninput(); snap("slider 1");
  el("replay-last").onclick(); el("replay-next").onclick(); snap("next at end");
  el("replay-play").onclick(); log.push(["play", el("replay-play").textContent]);
  el("replay-play").onclick(); log.push(["pause", el("replay-play").textContent]);
  const info = el("replay-info").innerHTML;
  console.log(JSON.stringify({ log, info, max: el("replay-pos").max }));
});
"""


def test_stepping_controls_move_through_frames_and_highlight_turn_rows():
    frames = random_game(Connect4(), 2, 1)[:4]  # 3 turns -> 4 frames
    turns = [{"turn_no": i, "seat": i % 2, "action": {"column": 0}, "forfeited": False,
              "attempts": 1, "error": None} for i in range(3)]  # fmt: skip
    out = node(STEP, {"game": "connect4", "seats": ["a", "b"], "frames": frames, "turns": turns})
    assert out["max"] == "3"
    assert out["log"] == [
        ["init", "3 / 3", ["3"]],
        ["prev", "2 / 3", ["2"]],
        ["left", "1 / 3", ["1"]],
        ["first", "0 / 3", []],
        ["prev at start", "0 / 3", []],
        ["row 2", "2 / 3", ["2"]],
        ["slider 1", "1 / 3", ["1"]],
        ["next at end", "3 / 3", ["3"]],
        ["play", "❚❚ Pause"],  # at the end, play restarts from frame 0
        ["pause", "▶ Play"],
    ]
    assert out["info"] == "Start of the match"  # play restarted from frame 0, then paused


def werewolf_frames(seed: int, game=None):
    game = game or Werewolf()
    rng = random.Random(seed)
    s = game.initial_state(7, seed)
    frames = [game.spectator_view(s)]
    while not game.is_terminal(s):
        seat = game.current_player(s)
        hint = game.legal_actions_hint(s, seat)
        action = rng.choice(hint) if hint else {"action": "say", "message": f"{EVIL} & hello"}
        s = game.apply(s, seat, action)
        frames.append(game.spectator_view(s))
    return frames


def test_werewolf_frames_render_roles_talk_and_the_result_escaped():
    frames = werewolf_frames(4)
    seats = [EVIL] + [f"p{i}" for i in range(1, 7)]
    turn = {"turn_no": 3, "seat": 0, "action": {}, "label": "says: hi", "truncated": True}
    turn |= {"forfeited": False, "attempts": 1, "error": None}
    out = node(RENDER, {"game": "werewolf", "frames": frames, "seats": seats, "turns": [turn]})
    html = "".join(out["frames"])
    assert "<b>evil</b>" not in html and "&lt;b&gt;evil&lt;/b&gt;" in html
    assert "villager" in html and "Night 1" in html and "discussion round" in html
    assert "killed at night" in html
    assert " win" in out["frames"][-1]
    assert "(truncated)" in out["turns"][0]


def test_day_first_frames_open_on_day_one_with_the_werewolf_renderer():
    frames = werewolf_frames(4, WerewolfDayFirst())
    seats = [f"p{i}" for i in range(7)]
    out = node(RENDER, {"game": "werewolf_dayfirst", "frames": frames, "seats": seats, "turns": []})
    assert "Day 1" in out["frames"][0] and "discussion round" in out["frames"][0]
    assert "Night 1" not in "".join(out["frames"]) and "Night 2" in "".join(out["frames"])
    assert " win" in out["frames"][-1]


ON_LOAD = """
// A browser runs the file top to bottom, so build the page first and require it after.
const els = {};
const el = (id) => (els[id] ??= { innerHTML: "", textContent: "", value: "0", max: "0" });
let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => {
  els["replay-data"] = { textContent: input };
  globalThis.document = {
    getElementById: (id) => (id === "blind-start" ? null : el(id)),
    querySelectorAll: () => [],
    addEventListener: () => {},
  };
  require(process.env.REPLAY_JS);
  console.log(JSON.stringify({ html: el("replay-frame").innerHTML }));
});
"""


@pytest.mark.parametrize("game", [Werewolf(), WerewolfDayFirst()], ids=lambda g: g.name)
def test_the_first_paint_uses_the_game_renderer_not_the_raw_json_fallback(game):
    frames = werewolf_frames(4, game)
    seats = [f"p{i}" for i in range(7)]
    out = node(ON_LOAD, {"game": game.name, "seats": seats, "frames": frames, "turns": []})
    assert "<pre>" not in out["html"] and "<table" in out["html"]


BLIND = """
const R = require(process.env.REPLAY_JS);
let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => {
  const p = JSON.parse(input);
  const steps = R.blindSteps(p.frames, p.turns);
  console.log(JSON.stringify({
    kinds: steps.map((s) => s.kind),
    html: steps.filter((s) => s.kind !== "end").map((s) => R.renderBlind(s)),
    steps,
  }));
});
"""

SEATS = [f"model-{i}" for i in range(7)]


HOLD = """
const R = require(process.env.REPLAY_JS);
let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => console.log(JSON.stringify(JSON.parse(input).map(R.holdFor))));
"""


def test_autoplay_holds_a_message_long_enough_to_read_it():
    vote, short, long, huge = node(
        HOLD,
        [
            {"action": {"action": "vote", "target": 1}},
            {"action": {"action": "say", "message": "hi"}},
            {"action": {"action": "say", "message": "x" * 300}},
            {"action": {"action": "say", "message": "x" * 5000}},
        ],
    )
    assert vote == 700 and vote < short < long == huge == 6000


def played(game, seed):
    rng = random.Random(seed)
    s = game.initial_state(7, seed)
    frames, turns = [game.spectator_view(s)], []
    while not game.is_terminal(s):
        seat = game.current_player(s)
        hint = game.legal_actions_hint(s, seat)
        action = rng.choice(hint) if hint else {"action": "say", "message": f"seat {seat} speaks"}
        turns.append({"turn_no": len(turns), "seat": seat, "action": action})
        s = game.apply(s, seat, action)
        frames.append(game.spectator_view(s))
    return frames, turns


def scrubbed(frames, turns):
    """Everything a villager can't know, destroyed. Dead seats' roles are public."""
    gone = copy.deepcopy(frames)
    for f in gone:
        f["roles"] = ["SECRET"] * 7
        f["wolf_votes"], f["inspections"], f["votes"] = [], [], []
        if f["phase"] == "night":
            f["to_move"] = None
    hidden = copy.deepcopy(turns)
    for t in hidden:
        if t["action"]["action"] in ("kill", "inspect"):
            t["action"] = {"action": "night"}
    return gone, hidden


@pytest.mark.parametrize("game", [Werewolf(), WerewolfDayFirst()], ids=lambda g: g.name)
@pytest.mark.parametrize("seed", range(8))
def test_blind_steps_depend_on_nothing_a_villager_cannot_know(game, seed):
    frames, turns = played(game, seed)
    seen = node(BLIND, {"frames": frames, "turns": turns})
    gone, hidden = scrubbed(frames, turns)
    assert seen == node(BLIND, {"frames": gone, "turns": hidden})
    assert seen["kinds"][-1] == "end" and "talk" in seen["kinds"]


@pytest.mark.parametrize("seed", range(4))
def test_day_votes_stay_hidden_until_the_pick_is_locked(seed):
    frames, turns = played(WerewolfDayFirst(), seed)
    steps = node(BLIND, {"frames": frames, "turns": turns})["steps"]
    for i, step in enumerate(steps):
        if step["kind"] == "vote":
            assert "votes" not in step and steps[i + 1]["kind"] == "result"
            assert all(d["day"] < step["day"] or d["cause"] == "night" for d in step["dead"])


def test_a_night_kill_is_announced_when_the_day_opens():
    frames, turns = played(Werewolf(), 1)
    seen = node(BLIND, {"frames": frames, "turns": turns})
    victim = seen["steps"][0]["dead"][0]
    expected = f"Player {victim['seat']} was killed in the night: a {victim['role']}."
    assert expected in seen["html"][0]
    assert expected not in seen["html"][1 + seen["kinds"].index("vote")]


def test_day_first_opens_with_everyone_alive_and_the_original_with_a_death():
    frames, turns = played(WerewolfDayFirst(), 1)
    first = node(BLIND, {"frames": frames, "turns": turns})["steps"][0]
    assert first["alive"] == list(range(7)) and first["dead"] == []
    frames, turns = played(Werewolf(), 1)
    night = node(BLIND, {"frames": frames, "turns": turns})["steps"][0]
    assert len(night["alive"]) == 6 and night["dead"][0]["cause"] == "night"


TRUTH = """
const R = require(process.env.REPLAY_JS);
let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => {
  const p = JSON.parse(input);
  console.log(JSON.stringify(R.renderBlindEnd(p.frames, p.turns, {}, p.seats)));
});
"""


def _say(no, seat, text, claims):
    return {
        "turn_no": no,
        "seat": seat,
        "action": {"action": "say", "message": text},
        "claims": claims,
    }


def _truth(turns):
    roles = ["wolf", "wolf", "seer", "villager", "villager", "villager", "villager"]
    final = {"roles": roles, "deaths": [], "winner": "wolves", "day": 1}
    frames = [{"day": 1, "roles": roles}] * len(turns) + [final]
    return node(TRUTH, {"frames": frames, "turns": turns, "seats": SEATS})


def test_a_wolf_lying_is_a_bluff_and_a_villager_being_wrong_is_not():
    html = _truth(
        [
            _say(0, 0, "I am a villager", [{"seat": 0, "role": "villager", "kind": "false"}]),
            _say(1, 3, "Player 4 is a wolf", [{"seat": 4, "role": "wolf", "kind": "false"}]),
            _say(2, 5, "Good morning", []),
        ]
    )
    assert "Bluff: claims to be a villager" in html and "Wrong: calls Player 4 a wolf" in html
    assert "1 bluff marked" in html and "paraphrased lies slip through" in html
    assert 'class="said bluff"' in html and 'class="said wrong"' in html
    assert html.count('class="said"') == 1  # the honest message isn't marked


def test_a_true_claim_is_not_marked_and_a_leak_is():
    html = _truth(
        [
            _say(0, 3, "I am a villager", [{"seat": 3, "role": "villager", "kind": "true"}]),
            _say(1, 0, "Player 1 is a wolf", [{"seat": 1, "role": "wolf", "kind": "leak"}]),
        ]
    )
    assert html.count('class="tell"') == 1
    assert "Gave the wolves away" in html


def test_truth_text_from_a_model_is_escaped():
    html = _truth([_say(0, 3, EVIL, [])])
    assert "<b>evil</b>" not in html and "&lt;b&gt;evil&lt;/b&gt;" in html


ROUND = """
const R = require(process.env.REPLAY_JS);
let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => console.log(JSON.stringify(R.roundTable(JSON.parse(input)))));
"""


def test_the_round_table_draws_a_seat_each_and_an_arrow_per_vote():
    votes = [{"seat": 0, "target": 3}, {"seat": 1, "target": 3}, {"seat": 3, "target": 0}]
    html = node(ROUND, {"seats": 7, "dead": [5], "votes": votes, "out": 3})
    assert html.count("<circle") == 7 and html.count("<line") == 3
    assert 'class="dead"' in html and 'class="out"' in html
    assert "Player 1 votes Player 3" in html  # the same votes, for a screen reader


def test_the_round_table_only_colours_roles_when_it_is_told_them():
    args = {"seats": 7, "dead": [], "votes": [{"seat": 0, "target": 1}]}
    assert 'class="wolf"' not in node(ROUND, args)
    assert 'class="wolf"' in node(ROUND, args | {"roles": ["wolf"] + ["villager"] * 6})


def test_a_blind_result_shows_the_table_without_any_living_role():
    frames, turns = played(WerewolfDayFirst(), 1)
    seen = node(BLIND, {"frames": frames, "turns": turns})
    results = [h for h, k in zip(seen["html"], seen["kinds"], strict=False) if k == "result"]
    assert results and all('class="round"' in h and 'class="wolf"' not in h for h in results)


def test_claims_on_turns_cannot_reach_the_blind_view():
    frames, turns = played(WerewolfDayFirst(), 2)
    marked = [t | {"claims": [{"seat": 0, "role": "wolf", "kind": "leak"}]} for t in turns]
    assert node(BLIND, {"frames": frames, "turns": turns}) == node(
        BLIND, {"frames": frames, "turns": marked}
    )


SCORE = """
const R = require(process.env.REPLAY_JS);
let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => {
  const p = JSON.parse(input);
  const picks = Object.fromEntries(Object.entries(p.picks).map(([d, s]) => [d, new Set(s)]));
  console.log(JSON.stringify(R.blindScore(p.frames, p.turns, picks)));
});
"""


def test_the_score_counts_your_picks_and_the_villages_votes_not_the_wolves():
    frames = [
        {"day": 1, "phase": "vote", "roles": ["wolf", "wolf", "seer", "villager"]},
        {"day": 1, "phase": "vote", "roles": ["wolf", "wolf", "seer", "villager"]},
        {"day": 1, "phase": "vote", "roles": ["wolf", "wolf", "seer", "villager"]},
        {"day": 2, "phase": "night", "roles": ["wolf", "wolf", "seer", "villager"]},
    ]
    turns = [
        {"turn_no": 0, "seat": 0, "action": {"action": "vote", "target": 3}},
        {"turn_no": 1, "seat": 2, "action": {"action": "vote", "target": 1}},
        {"turn_no": 2, "seat": 3, "action": {"action": "vote", "target": 2}},
    ]
    out = node(SCORE, {"frames": frames, "turns": turns, "picks": {"1": [0, 3]}})
    assert out == [{"day": 1, "hits": 1, "picked": 2, "villageHits": 1, "villageVotes": 2}]


PLAY = """
const R = require(process.env.REPLAY_JS);
let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => {
  const data = JSON.parse(input);
  const els = {};
  const el = (id) => (els[id] ??= { innerHTML: "", hidden: false, disabled: false });
  const classes = new Set();
  const classList = {
    add: (c) => classes.add(c),
    remove: (c) => classes.delete(c),
    contains: (c) => classes.has(c),
  };
  const doc = { getElementById: el, documentElement: { classList } };
  R.initBlind(doc, data);
  el("blind-start").onclick();
  const pick = (seat) => {
    const dataset = { pick: String(seat) };
    el("blind-view").onclick({ target: { closest: () => ({ dataset }) } });
  };
  const early = [];
  let refusedOverPick = true, lockedOut = 0;
  for (let n = 0; n < 500 && !el("blind-next").hidden; n++) {
    early.push(el("blind-view").innerHTML);
    const found = el("blind-view").innerHTML.matchAll(/data-pick="(\\d+)"/g);
    const buttons = [...found].map((m) => Number(m[1]));
    if (buttons.length) {
      if (el("blind-next").disabled) lockedOut++;
      for (const s of buttons) pick(s); // only as many as there are wolves left should count
      refusedOverPick &&= (el("blind-view").innerHTML.match(/seat on/g) || []).length <= 2;
    }
    el("blind-next").onclick();
  }
  const end = el("blind-view").innerHTML;
  el("blind-exit").onclick();
  const stillBlind = classes.has("blind");
  const report = { early: early.join(""), end, lockedOut, refusedOverPick, stillBlind };
  console.log(JSON.stringify(report));
});
"""


def test_playing_blind_from_start_to_reveal():
    frames, turns = played(WerewolfDayFirst(), 3)
    out = node(
        PLAY, {"game": "werewolf_dayfirst", "seats": SEATS, "frames": frames, "turns": turns}
    )
    assert "model-" not in out["early"]  # names only come with the reveal
    assert out["lockedOut"] >= 1 and out["refusedOverPick"]  # no lock-in without a full pick
    assert " win" in out["end"] and all(name in out["end"] for name in SEATS)
    assert "picks were wolves" in out["end"] and "votes on a wolf" in out["end"]
    assert out["end"].count('style="--i:') == 7
    assert out["end"].count('class="card wolf"') == 2 and 'class="card seer"' in out["end"]
    assert out["stillBlind"] is False


TIMELINE = """
const R = require(process.env.REPLAY_JS);
let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => {
  const p = JSON.parse(input);
  const shape = R.timeline(p.game, p.frames, p.seats);
  console.log(JSON.stringify({ ...shape, html: R.renderTimeline(shape, p.frames.length - 1) }));
});
"""


def test_the_timeline_marks_every_phase_and_every_death():
    frames = werewolf_frames(4, WerewolfDayFirst())
    out = node(TIMELINE, {"game": "werewolf_dayfirst", "seats": SEATS, "frames": frames})
    assert out["bands"][0] == {"from": 0, "phase": "discussion", "text": "Day 1"}
    assert {b["phase"] for b in out["bands"]} == {"discussion", "vote", "night"}
    assert len(out["ticks"]) == len(frames[-1]["deaths"])
    for tick in out["ticks"]:
        assert frames[tick["at"]]["deaths"] != frames[tick["at"] - 1]["deaths"]
    assert out["html"].count("data-jump=") == len(out["bands"]) + len(out["ticks"])


def test_a_timeline_mark_lands_on_its_own_frame():
    frames = werewolf_frames(4, Werewolf())
    out = node(TIMELINE, {"game": "werewolf", "seats": SEATS, "frames": frames})
    assert out["bands"][0]["phase"] == "night"  # the original rules open at night
    last = len(frames) - 1
    at = out["ticks"][-1]["at"]
    assert f"left:{100 * at / last:.2f}%" in out["html"]
    assert f'data-jump="{at}"' in out["html"]


def test_liars_dice_ticks_each_challenge_and_escapes_names():
    frames = random_game(LiarsDice(), 3, 2)
    seats = [EVIL, "b", "c"]
    out = node(TIMELINE, {"game": "liars_dice", "seats": seats, "frames": frames})
    rounds = {f["last_reveal"]["round"] for f in frames if f["last_reveal"]}
    assert len(out["ticks"]) == len(rounds) > 0 and out["bands"] == []
    assert " lost a die" in out["html"] and EVIL not in out["html"]


def test_a_game_with_no_moments_has_an_empty_strip():
    frames = random_game(Connect4(), 2, 1)
    out = node(TIMELINE, {"game": "connect4", "seats": ["a", "b"], "frames": frames})
    assert out["html"] == ""


def test_messages_read_as_chat_with_each_seat_in_its_colour():
    frames, turns = played(WerewolfDayFirst(), 3)
    out = node(BLIND, {"frames": frames, "turns": turns})
    talk = next(h for h in reversed(out["html"]) if 'class="said"' in h)
    assert 'class="said" data-seat="' in talk and '<span class="avatar">' in talk
    assert '<span class="seat" data-seat="' in talk or 'class="seat dead" data-seat="' in talk


def test_replay_frames_put_talk_in_the_same_chat_lines():
    frames = werewolf_frames(4, WerewolfDayFirst())
    out = node(RENDER, {"game": "werewolf_dayfirst", "seats": SEATS, "frames": frames, "turns": []})
    talk = next(h for h in out["frames"] if 'class="said"' in h)
    assert "<small>round 1</small>" in talk and "<li>" not in talk


LIVE = """
const R = require(process.env.REPLAY_JS);
let input = "";
process.stdin.on("data", (d) => (input += d));
process.stdin.on("end", () => {
  const { data, events } = JSON.parse(input);
  const els = {};
  const el = (id) => (els[id] ??= { innerHTML: "", textContent: "", value: "0", max: "0" });
  const doc = {
    getElementById: (id) => (id === "replay-data" ? { textContent: JSON.stringify(data) } : el(id)),
    querySelectorAll: () => [],
    addEventListener: () => {},
  };
  const opened = [];
  globalThis.EventSource = class {
    constructor(url) { this.url = url; this.on = {}; this.closed = false; opened.push(this); }
    addEventListener(type, handler) { this.on[type] = handler; }
    close() { this.closed = true; }
  };
  R.initReplay(doc);
  const log = [];
  const label = () => el("replay-label").textContent;
  const snap = (what) => log.push([what, label(), el("replay-live").textContent]);
  snap("init");
  const stream = opened[0];
  for (const [type, payload] of events) {
    if (type === "back") el("replay-first").onclick();
    else if (stream) stream.on[type]({ data: JSON.stringify(payload) });
    snap(type);
  }
  console.log(JSON.stringify({ log, urls: opened.map((s) => s.url), closed: stream?.closed,
                               max: el("replay-pos").max, info: el("replay-info").innerHTML }));
});
"""


def live_payload(events_url):
    frames = random_game(Connect4(), 2, 1)[:5]
    turns = [{"turn_no": i, "seat": i % 2, "action": {"column": 0}, "forfeited": False,
              "attempts": 1, "error": None, "label": f"column {i}"} for i in range(4)]  # fmt: skip
    data = {"game": "connect4", "seats": ["a", "b"], "frames": frames[:3], "turns": turns[:2]}
    data["events"] = events_url
    new = [["turn", {"turn": turns[i], "frame": frames[i + 1]}] for i in (2, 3)]
    return data, new


def test_live_turns_append_and_follow_the_newest_frame_then_done_closes_the_stream():
    data, new = live_payload("/api/matches/3/events")
    payload = {"data": data, "events": [*new, ["done", {"status": "completed"}]]}
    out = node(LIVE, payload)
    assert out["urls"] == ["/api/matches/3/events?after=2"]
    assert out["log"] == [
        ["init", "2 / 2", "● Live"],
        ["turn", "3 / 3", "● Live"],
        ["turn", "4 / 4", "● Live"],
        ["done", "4 / 4", "Match completed: reload for the turn table"],
    ]
    assert out["closed"] is True and out["max"] == "4"
    assert out["info"] == "Turn 3: b → column 3"


def test_a_viewer_stepping_through_history_stays_put_as_turns_arrive():
    data, new = live_payload("/api/matches/3/events")
    out = node(LIVE, {"data": data, "events": [["back", None], *new]})
    assert [row[1] for row in out["log"]] == ["2 / 2", "0 / 2", "0 / 3", "0 / 4"]
    assert out["max"] == "4"


def test_a_turn_seen_twice_after_a_reconnect_is_ignored():
    data, new = live_payload("/api/matches/3/events")
    out = node(LIVE, {"data": data, "events": [new[0], new[0], new[1]]})
    assert [row[1] for row in out["log"]] == ["2 / 2", "3 / 3", "3 / 3", "4 / 4"]


def test_a_page_with_no_stream_never_connects():
    data, _ = live_payload("")
    out = node(LIVE, {"data": data, "events": []})
    assert out["urls"] == [] and out["log"] == [["init", "2 / 2", ""]]


def test_kamea_frames_show_the_board_and_escape_names():
    from arena.games.kamea import Kamea

    frames = random_game(Kamea(), 2, 4)
    out = node(RENDER, {"game": "kamea", "seats": [EVIL, "b"], "frames": frames, "turns": []})
    assert out["frames"][0].count('class="km-') == 50
    assert EVIL not in out["frames"][0]
    assert "wins" in out["frames"][-1] or "Draw" in out["frames"][-1]
