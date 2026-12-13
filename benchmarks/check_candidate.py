import ast
import builtins
import itertools
import json
from pathlib import Path
import random
import sys

task, filename = sys.argv[1:]
source = Path(filename).read_text()
tree = ast.parse(source)
for node in ast.walk(tree):
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        raise ValueError('The task requires builtins only; imports are disabled in this evaluator.')
    if isinstance(node, ast.Attribute) and node.attr.startswith('__'):
        raise ValueError('Dunder attribute access is disabled in this evaluator.')
    if isinstance(node, ast.Name) and node.id.startswith('__'):
        raise ValueError('Dunder global access is disabled in this evaluator.')
    if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name.startswith('__'):
        if node.name not in ('__init__', '__len__'):
            raise ValueError('Unexpected dunder definition.')
names = ('__build_class__ object len range enumerate zip sorted reversed list dict set tuple '
         'int float str bool sum min max abs all any round iter next isinstance '
         'Exception ValueError TypeError KeyError IndexError StopIteration').split()
namespace = {'__builtins__': {n: getattr(builtins, n) for n in names}, '__name__': 'candidate'}
exec(compile(tree, str(filename), 'exec'), namespace)
results = []

def check(name, action):
    try:
        action()
        results.append({'name': name, 'passed': True})
    except Exception as error:
        results.append({'name': name, 'passed': False,
                        'error': type(error).__name__ + ': ' + str(error)[:240]})

def equal(actual, expected):
    assert actual == expected, f'expected {expected!r}, got {actual!r}'

def raises(kind, action):
    try:
        action()
    except kind:
        return
    raise AssertionError(f'expected {kind.__name__}')

if task == 'dependencies':
    function = namespace['resolve_order']
    def case(mapping):
        original = json.loads(json.dumps(mapping))
        nodes = sorted(set(mapping).union(*(set(v) for v in mapping.values())))
        expected = None
        for ordering in itertools.permutations(nodes):
            positions = {n: i for i, n in enumerate(ordering)}
            if all(positions[d] < positions[n] for n, deps in mapping.items() for d in deps):
                expected = list(ordering)
                break
        if expected is None:
            raises(ValueError, lambda: function(mapping))
        else:
            equal(function(mapping), expected)
        equal(mapping, original)
    examples = [{}, {'a': []}, {'c': ['a', 'b'], 'a': [], 'b': []},
                {'app': ['lib'], 'test': ['app']}, {'a': ['b', 'b'], 'b': []},
                {'a': ['a']}, {'a': ['b'], 'b': ['a']}, {'z': [], 'a': ['b']}]
    for i, item in enumerate(examples):
        check(f'edge_{i}', lambda item=item: case(item))
    rng = random.Random(8127)
    for i in range(32):
        nodes = list('abcde')[:rng.randint(2, 5)]
        item = {n: [d for d in nodes if rng.random() < 0.20] for n in nodes}
        check(f'graph_{i}', lambda item=item: case(item))

elif task == 'lru':
    cls = namespace['LRUCache']
    def scenario(steps, capacity=2, ttl=5):
        now = [0.0]
        cache = cls(capacity=capacity, ttl=ttl, clock=lambda: now[0])
        for operation in steps:
            if operation[0] == 'time':
                now[0] = operation[1]
            elif operation[0] == 'put':
                cache.put(operation[1], operation[2])
            elif operation[0] == 'get':
                equal(cache.get(operation[1]), operation[2])
    examples = [
        [('get','missing',None)],
        [('put','a',1),('put','b',2),('get','a',1),('put','c',3),('get','b',None),('get','c',3)],
        [('put','a',1),('time',4.9),('get','a',1),('time',5),('get','a',None)],
        [('put','a',1),('time',4),('put','a',2),('time',5),('get','a',2),('time',9),('get','a',None)],
        [('put','a',1),('time',3),('put','b',2),('get','a',1),('time',5),('put','c',3),('get','b',2)],
        [('put','a',1),('put','b',2),('put','a',3),('put','c',4),('get','b',None),('get','a',3)],
        [('put','a',0),('get','a',0)],
        [('put','a',False),('get','a',False)],
    ]
    for i, steps in enumerate(examples):
        check(f'scenario_{i}', lambda steps=steps: scenario(steps))
    check('capacity_one', lambda: scenario([('put','a',1),('put','b',2),('get','a',None),('get','b',2)],1))
    check('no_expiry', lambda: scenario([('put','a',1),('time',100000),('get','a',1)],ttl=None))
    check('zero_ttl', lambda: scenario([('put','a',1),('get','a',None)],ttl=0))
    check('invalid_capacity', lambda: raises(ValueError, lambda: cls(0,5,lambda:0)))
    check('invalid_ttl', lambda: raises(ValueError, lambda: cls(2,-1,lambda:0)))

elif task == 'token_bucket':
    cls = namespace['TokenBucket']
    def scenario(capacity, rate, steps):
        now = [0.0]
        bucket = cls(capacity=capacity, rate=rate, clock=lambda: now[0])
        for at, amount, expected in steps:
            now[0] = at
            equal(bucket.allow(amount), expected)
    examples = [
        (3,1,[(0,1,True),(0,2,True),(0,1,False),(1,1,True)]),
        (2,1,[(0,2,True),(0.5,1,False),(1,1,True),(1,1,False)]),
        (2,1,[(0,2,True),(100,3,False),(100,2,True),(100,1,False)]),
        (2,0,[(0,2,True),(1000,1,False)]),
        (2,1,[(0,2,True),(2,2,True),(1,1,False),(2,1,False),(3,1,True)]),
        (2,1,[(0,0,True),(0,2,True),(0,0,True)]),
        (2,0.5,[(0,2,True),(1,0.5,True),(2,1,False),(3,1,True)]),
    ]
    for i, args in enumerate(examples):
        check(f'scenario_{i}', lambda args=args: scenario(*args))
    check('invalid_capacity', lambda: raises(ValueError, lambda: cls(0,1,lambda:0)))
    check('invalid_rate', lambda: raises(ValueError, lambda: cls(2,-1,lambda:0)))
    check('invalid_amount', lambda: raises(ValueError, lambda: cls(2,1,lambda:0).allow(-1)))
else:
    raise ValueError('Unknown task.')

print(json.dumps({'task': task, 'passed': sum(x['passed'] for x in results),
                  'total': len(results), 'failures': [x for x in results if not x['passed']]},
                 ensure_ascii=False))
