def resolve_order(dependencies):
    nodes = set(dependencies)
    for values in dependencies.values(): nodes.update(values)
    remaining = {n:set(dependencies.get(n, [])) for n in nodes}
    answer = []
    while remaining:
        ready = sorted(n for n,v in remaining.items() if not v)
        if not ready: raise ValueError('cycle')
        n = ready[0]
        answer.append(n)
        del remaining[n]
        for values in remaining.values(): values.discard(n)
    return answer
