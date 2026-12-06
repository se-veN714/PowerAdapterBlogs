"""Presentation-only worldline geometry; versions and ancestry remain unchanged."""

from collections import defaultdict
from graphlib import TopologicalSorter
from heapq import heapify, heappop, heappush


def _version_rows(ordered_versions, fork_sources):
    """Group siblings by fork and version number, with descendants above ancestors."""
    row_for_version = {}
    row_for_siblings = {}
    newer_by_branch = {}
    order = TopologicalSorter()
    for version in ordered_versions:
        source = fork_sources.get(version.branch_id)
        row = version.pk
        if source is not None:
            row = row_for_siblings.setdefault((source, version.semantic_version), row)
        row_for_version[version.pk] = row
        order.add(row)
        if version.branch_id in newer_by_branch:
            order.add(row, newer_by_branch[version.branch_id])
        newer_by_branch[version.branch_id] = row

    for branch_id, source in fork_sources.items():
        if branch_id in newer_by_branch:
            order.add(row_for_version[source], newer_by_branch[branch_id])

    # Row IDs are their newest commit ID. Prefer newer ready rows without
    # letting a late sibling pull the shared row above any of its descendants.
    order.prepare()
    ready = [-row for row in order.get_ready()]
    heapify(ready)
    row_indices = {}
    while ready:
        row = -heappop(ready)
        row_indices[row] = len(row_indices)
        order.done(row)
        for next_row in order.get_ready():
            heappush(ready, -next_row)
    return {pk: row_indices[row] for pk, row in row_for_version.items()}, len(row_indices)


def build_worldlines(main, rows, cards, recent_versions, *, selected, full=False):
    # Selection changes emphasis, not lane placement, so switching does not shuffle the tree.
    ordered_cards = sorted(cards, key=lambda card: (card["branch"].last_activity, card["branch"].pk), reverse=True)
    if full:
        branches = [main, *sorted((card["branch"] for card in cards), key=lambda branch: branch.pk)]
        width = len(branches) * 186
        lanes = {branch.pk: 93 + index * 186
                 for index, branch in enumerate(branches)}
    else:
        width = 680
        lanes = {main.pk: 340, **{card["branch"].pk: x for card, x in zip(ordered_cards, (110, 230, 550))}}

    versions = {row["version"].pk: row["version"] for row in rows}
    for card in cards:
        branch = card["branch"]
        if card["head"]:
            versions[card["head"].pk] = card["head"]
        if branch.forked_from_id:
            versions[branch.forked_from_id] = branch.forked_from
    for version in recent_versions:
        if version.branch_id in lanes:
            versions[version.pk] = version

    hidden_sources = defaultdict(list)
    fork_sources = {}
    for card in ordered_cards:
        branch = card["branch"]
        source = branch.forked_from
        if source:
            fork_sources[branch.pk] = source.pk
            if source.branch_id not in lanes:
                hidden_sources[source.pk].append(lanes[branch.pk])

    ordered_versions = sorted(versions.values(), key=lambda version: version.pk, reverse=True)
    row_indices, row_count = _version_rows(ordered_versions, fork_sources)
    step = 58 if full else max(20, min(34, 300 / max(row_count - 1, 1)))
    y = {pk: round(94 + index * step, 2) for pk, index in row_indices.items()}
    main_versions = [version for version in ordered_versions if version.branch_id == main.pk]
    main_x = lanes[main.pk]
    if main_versions:
        main_head = main_versions[0]
        main_head_y = y[main_head.pk]
        crossing_rows = [y[source_id] for source_id, xs in hidden_sources.items()
                         if min(xs) < main_x < max(xs) and y[source_id] < main_head_y]
        if crossing_rows:
            # Leave room for the main head below a shared connector that crosses its lane.
            gap = max(0, max(crossing_rows) + 54 - main_head_y)
            y = {pk: round(top + gap, 2) if top >= main_head_y else top for pk, top in y.items()}
    height = round(max(260, (max(y.values()) if y else 180) + 42))
    paths, nodes, heads, origins = [], [], [], []

    # Place each hidden fork on one of its child lanes. Siblings share the real
    # source version and a single point, even when their parent has no lane here.
    source_positions = {}
    for source_id, positions in hidden_sources.items():
        source = versions[source_id]
        x = sorted(positions)[len(positions) // 2]
        source_positions[source_id] = x
        origins.append({"left": x * 100 / width, "top": y[source_id], "version": source,
                        "label": f"源于 {source.branch.name} · v{source.semantic_version}"})

    if main_versions:
        oldest = main_versions[-1]
        paths.append({"d": f"M {main_x} {y[oldest.pk]} V {y[main_head.pk]}", "kind": "main"})
        heads.append({"branch": main, "version": main_head, "left": main_x * 100 / width,
                      "top": y[main_head.pk] - 52, "selected": selected.pk == main.pk, "main": True})

    for card in ordered_cards:
        branch = card["branch"]
        head = card["head"]
        source = branch.forked_from
        x = lanes[branch.pk]
        head_y = y[head.pk] if head else y[source.pk] - 42 if source else 94
        if source:
            source_x = lanes.get(source.branch_id, source_positions.get(source.pk))
            source_y = y[source.pk]
            start = f"M {source_x} {source_y}"
            if source_x != x:
                corner_y = source_y - min(20, (source_y - head_y) / 2)
                start += f" H {x - (12 if x > source_x else -12)} L {x} {corner_y}"
            paths.append({"d": f"{start} V {head_y}", "kind": "selected" if card["selected"] else "branch",
                          "branch_id": branch.pk, "source_id": source.pk})
        heads.append({"branch": branch, "version": head, "left": x * 100 / width, "top": head_y - 52,
                      "selected": card["selected"], "main": False})

    head_ids = {item["version"].pk for item in heads if item["version"]}
    for version in ordered_versions:
        if version.branch_id not in lanes:
            continue
        is_main = version.branch_id == main.pk
        # Every visible lane gets its actual recent iterations, while descriptions
        # remain expanded only in the selected branch inspector.
        nodes.append({"version": version, "left": lanes[version.branch_id] * 100 / width,
                      "top": y[version.pk], "main": is_main, "selected": selected.pk == version.branch_id,
                      "head": version.pk in head_ids})
    paths.sort(key=lambda path: {"main": 0, "branch": 1, "selected": 2}[path["kind"]])
    return {"height": height, "width": width, "paths": paths, "nodes": nodes, "heads": heads, "origins": origins}
