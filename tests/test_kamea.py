from arena.engine import InMemoryTurnStore, MatchRunner, MatchSpec
from arena.games.kamea import Kamea, KameaState, play
from arena.games.registry import get_game
from arena.players.bots import RandomPlayer


def test_opening_and_prism():
    game = get_game("kamea")
    start = game.initial_state(2, seed=4)
    assert len(game.legal_actions_hint(start, 0)) == 24
    assert not game.legal_actions_hint(start, 1)
    assert game.validate_action(start, 1, {"move": "a7-d4"})
    assert game.validate_action(start, 0, {"move": "a1-a7"})
    assert game.validate_action(start, 0, {"move": []})
    assert "a1-d4" in game.render_view(game.player_view(start, 0))
    after = game.apply(start, 0, {"move": "a1-d4"})
    assert start == KameaState()
    assert after.board[24] == "W"
    assert game.apply(after, 1, {"move": "a7-d4"}).board[24] == "B"
    assert game.scores(game.forfeit(after, 1)) == [1.0, 0.0]


def test_wins_and_repetition():
    game = Kamea()
    for line, scores in [
        ("f1-f3 e7-e4 b1-e4 g7-e5 e4-b7 a7-d4 g1-d4 e5-e2 d4-d7", [1, 0]),
        ("c1-c4 f7-c4 g1-e3 c4-f1 e1-d3 f1-d1 d3-e2 d1-e3 a1-d4 g7-d4 e2-e3 d4-e3", [0, 1]),
        ("f1-f4 b7-b4 f4-f1 b4-b7 " * 2, [0.5, 0.5]),
    ]:
        state = KameaState()
        for move in line.split():
            state = play(state, move)
        assert game.scores(state) == scores
        assert game.legal_actions_hint(state, state.current_player) == []


async def test_random_match_replays():
    game = get_game("kamea")
    runner = MatchRunner(game, [RandomPlayer("a", 1), RandomPlayer("b", 2)], InMemoryTurnStore())
    spec = MatchSpec(match_id="demo", game="kamea", seed=1, seats=["a", "b"])
    out = await runner.run(spec)
    assert not out.forfeits and 0 < out.num_turns <= 120
    assert sum(out.scores) == 1
    assert game.scores(runner.replay(spec, out.turns)) == out.scores
