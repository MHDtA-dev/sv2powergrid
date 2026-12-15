"""Deterministic rectangle placement and two-layer terminal-tree routing."""
from collections import defaultdict, deque
from random import Random

from .model import Board, DesignError, PARTS, Part
from .technology import electrical_check

DIRECTIONS = ((0, -1), (0, 1), (-1, 0), (1, 0))


def place(board: Board, spacing=0, seed=0):
    if board.stage != "mapped" or spacing < 0:
        raise DesignError("Placement requires a mapped board and nonnegative spacing")
    board.check()
    electrical_check(board)
    used = set()
    pins = defaultdict(list)
    rng = Random(seed)
    # Pack complete logical groups together. Put connectors along the perimeter first.
    for p in sorted(board.parts, key=lambda p: p.kind != "connector"):
        fp = PARTS[p.kind]
        positions = []
        for y in range(board.height - fp.height + 1):
            for x in range(board.width - fp.width + 1):
                if any((i, j) in used for i in range(x, x+fp.width) for j in range(y, y+fp.height)):
                    continue
                edge = min(x, y, board.width-x-fp.width, board.height-y-fp.height)
                distance = sum(min(abs(x+dx-a)+abs(y+dy-b) for a, b in pins[n])
                               for (dx, dy), n in zip(fp.pads, p.nets) if pins[n])
                # Aligned rows avoid slivers that cannot accommodate another 3-high part.
                positions.append(((y % (3+spacing), edge if p.kind == "connector" else 0,
                                   distance, y, rng.random()), x, y))
        if not positions:
            raise DesignError(
                f"Cannot fit {len(board.parts)} components on {board.width}x{board.height} at {p.group}; reduce spacing or split RTL at explicit ports")
        _, p.x, p.y = min(positions)
        used.update((x, y) for x in range(p.x-spacing, p.x+fp.width+spacing)
                    for y in range(p.y-spacing, p.y+fp.height+spacing))
        for (dx, dy), n in zip(fp.pads, p.nets):
            pins[n].append((p.x+dx, p.y+dy))
    board.stage = "placed"
    board.check()
    return board


def pad_map(board):
    return {(p.x+dx, p.y+dy): n for p in board.parts for (dx, dy), n in zip(PARTS[p.kind].pads, p.nets)}


def route(board: Board, seed=0):
    if board.stage != "placed":
        raise DesignError("Routing requires a placed board")
    board.check()
    electrical_check(board)
    pads = pad_map(board)
    groups = defaultdict(list)
    for pt, n in pads.items():
        groups[n].append(pt)
    nets = sorted(groups, key=lambda n: (-len(groups[n]), n))
    rng = Random(seed)
    for attempt in range(48):
        if attempt:
            rng.shuffle(nets)
        owner = {}
        vias = {}
        edges = set()
        for n in nets:
            targets = set(groups[n])
            start = min(targets)
            targets.remove(start)
            tree = {(start[0], start[1], z) for z in (0, 1)}
            while targets:
                queue = deque(sorted(tree))
                parent = dict.fromkeys(tree)
                found = None
                while queue:
                    v = queue.popleft()
                    x, y, z = v
                    if (x, y) in targets:
                        found = v
                        break
                    neighbors = [(x+dx, y+dy, z) for dx, dy in DIRECTIONS]
                    if ((x, y) in pads or (attempt and 0 < x < 15 and 0 < y < 15
                                           and owner.get((x, y, 1-z), n) == n)):
                        neighbors.append((x, y, 1-z))
                    for u in neighbors:
                        a, b, _ = u
                        if (0 <= a < board.width and 0 <= b < board.height and u not in parent
                                and pads.get((a, b), n) == n and owner.get(u, n) == n):
                            parent[u] = v
                            queue.append(u)
                if found is None:
                    break
                targets.remove(found[:2])
                tree.update((found[0], found[1], z) for z in (0, 1))
                v = found
                while parent[v] is not None:
                    u = parent[v]
                    if u[2] == v[2]:
                        edges.add(tuple(sorted((u, v))))
                    elif v[:2] not in pads:
                        vias[v[:2]] = n
                    tree.add(v)
                    v = u
            if targets:
                failed = n
                break
            owner.update(dict.fromkeys(tree, n))
        else:
            if len(board.parts) + len(vias) > board.metrics.get("component_limit", 100000):
                failed = "component budget (including vias)"
                continue
            for (x, y), n in sorted(vias.items()):
                board.parts.append(Part("via", [n], "routing", x=x, y=y))
            board.edges = sorted(edges)
            board.stage = "routed"
            verify(board)
            return board
    raise DesignError(
        f"No disjoint route for {failed} after 48 net orders; change placement seed or reduce board density")


def bundles(edges, pads, width=16, height=16):
    """Recover connected copper from geometry independently of router ownership."""
    graph = defaultdict(set)
    for a, b in edges:
        for x, y, z in (a, b):
            if not (0 <= x < width and 0 <= y < height and z in (0, 1)):
                raise DesignError("Trace leaves board")
        if a[2] != b[2] or abs(a[0]-b[0])+abs(a[1]-b[1]) != 1:
            raise DesignError("Trace is not an adjacent same-layer segment")
        graph[a].add(b)
        graph[b].add(a)
    for x, y in pads:
        a, b = (x, y, 0), (x, y, 1)
        graph[a].add(b)
        graph[b].add(a)
    seen = set()
    for start in graph:
        if start in seen:
            continue
        queue = [start]
        points = set()
        seen.add(start)
        while queue:
            v = queue.pop()
            if v[:2] in pads:
                points.add(v[:2])
            for u in graph[v] - seen:
                seen.add(u)
                queue.append(u)
        if not points:
            raise DesignError("Isolated copper without terminals")
        yield frozenset(points)


def verify(board):
    board.check()
    electrical_check(board)
    if board.stage != "routed":
        raise DesignError("Export requires a routed board")
    pads = pad_map(board)
    expected = defaultdict(set)
    for pt, n in pads.items():
        expected[n].add(pt)
    actual = set(bundles(board.edges, pads, board.width, board.height))
    if actual != {frozenset(v) for v in expected.values()}:
        raise DesignError("Copper connectivity differs from electrical netlist (open or short)")
