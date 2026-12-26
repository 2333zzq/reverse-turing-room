"""Enumerate legal target choices for each electorate. Run with python -m tests.exhaustive."""

from itertools import combinations, product
from math import comb

from backend.rules import pk_electorate, resolve_votes
from verify import _count

SEATS = tuple(range(1, 8))


def compare(candidates: tuple[int, ...]):
    voters = [s for s in SEATS if s not in candidates] or list(SEATS)
    assert pk_electorate(candidates) == voters
    allowed = candidates or SEATS
    targets = [[s for s in allowed if s != v] for v in voters]
    if not candidates:
        for pool in targets:
            pool.append(None)
    total = draws = 0
    for choices in product(*targets):
        scores = [choices.count(s) for s in SEATS]
        high = max(scores)
        top = [i for i, score in enumerate(scores, 1) if score == high]
        expected = {
            "abstentions": choices.count(None),
            "leaders": top,
            "counts": dict(zip("1234567", scores)),
            "eliminated": top[0] if len(top) == 1 else None,
        }
        data = dict(zip(voters, ({"target": target} for target in choices)))
        recorded = [{"seat": s, "target": t} for s, t in zip(voters, choices)]
        assert resolve_votes(data, pk_candidates=candidates) == expected
        assert _count(recorded, voters, allowed, nullable=not candidates) == expected
        total += 1
        draws += len(top) != 1
    return total, draws


def main():
    initial, tied = compare(())
    assert initial == 7**7
    print(f"Initial {initial:,} | tied or all abstained {tied:,}", flush=True)
    checked = initial
    for size in range(2, 8):
        cases = [compare(group) for group in combinations(SEATS, size)]
        total = sum(n for n, _ in cases)
        assert total == (comb(7, size) * size ** (7 - size) if size < 7 else 6**7)
        checked += total
        print(f"PK {size} | {total:,} | no elimination {sum(n for _, n in cases):,}", flush=True)
    print(f"Verified {checked:,} legal ballot assignments.")


if __name__ == "__main__":
    main()
