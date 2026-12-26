"""Deterministic seat actions for tests, through the public mutation method only."""

from backend.rules import SEATS


def act(g, s, payload, **kw):
    g.submit(s, g.turns[s].id, payload, **kw)


def opening(g, texts=None):
    while g.stage == "opening":
        s = next(iter(g.turns))
        act(g, s, {"text": (texts or {}).get(s, "我想听听大家的理由。")})


def shadow(g, actions=None):
    for seat in list(g.turns):
        act(g, seat, (actions or {}).get(seat, {"action": "letter", "text": f"这封信的暗号是{seat}"}))


def chats(g):
    while g.stage == "chat":
        s = next(iter(g.turns))
        act(g, s, {"text": f"私信{g.room}第{g.turns[s].line}句"})


def final(g, texts=None):
    while g.stage == "final":
        s = next(iter(g.turns))
        act(g, s, {"text": (texts or {}).get(s, "我已做出决定。")})


def ballot_for(voter, victim):
    return {"target": victim if victim != voter else None}


def vote(g, victim, order=SEATS):
    for s in order:
        act(g, s, ballot_for(s, victim))


def round_to(g, role):
    opening(g)
    shadow(g)
    chats(g)
    final(g)
    vote(g, g.seat[role])


def reboot(g, text="观察改口"):
    assert g.stage == "cache"
    act(g, g.seat["deepseek"], {"text": text})
