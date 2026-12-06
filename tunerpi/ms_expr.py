"""Tiny evaluator for TunerStudio INI expressions ( { a > 0 ? b * 2 : c } ).

Supports numbers, identifiers, unary - ! ~, the C binary operators, ternary
?:, parentheses and a few TunerStudio helper functions.  Expressions are
compiled once to Python closures so evaluating 100+ channels at 15-20 Hz is
cheap on a Pi.
"""
import math
import re

_TOKEN = re.compile(r'\s*(?:(0x[0-9a-fA-F]+|\d+\.\d*(?:[eE][-+]?\d+)?|\.\d+|\d+(?:[eE][-+]?\d+)?)'
                    r'|([A-Za-z_$][A-Za-z0-9_.$]*)|(\|\||&&|==|!=|<=|>=|<<|>>|[-+*/%<>?:!~&|^(),\[\]]))')


class ExprError(ValueError):
    pass


def tokenize(text):
    pos, out = 0, []
    text = text.strip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            if text[pos:].strip() == '':
                break
            raise ExprError(f'bad token at {text[pos:pos + 10]!r}')
        num, ident, op = m.groups()
        if num is not None:
            out.append(('num', float(int(num, 16)) if num.lower().startswith('0x') else float(num)))
        elif ident is not None:
            out.append(('id', ident))
        else:
            out.append(('op', op))
        pos = m.end()
    out.append(('end', None))
    return out


def _b(v):
    return 1.0 if v else 0.0


def _div(a, b):
    return a / b if b else 0.0


def _mod(a, b):
    return math.fmod(a, b) if b else 0.0


BINARY = {
    '||': (1, lambda a, b: _b(a or b)), '&&': (2, lambda a, b: _b(a and b)),
    '|': (3, lambda a, b: float(int(a) | int(b))), '^': (4, lambda a, b: float(int(a) ^ int(b))),
    '&': (5, lambda a, b: float(int(a) & int(b))),
    '==': (6, lambda a, b: _b(a == b)), '!=': (6, lambda a, b: _b(a != b)),
    '<': (7, lambda a, b: _b(a < b)), '>': (7, lambda a, b: _b(a > b)),
    '<=': (7, lambda a, b: _b(a <= b)), '>=': (7, lambda a, b: _b(a >= b)),
    '<<': (8, lambda a, b: float(int(a) << int(b))), '>>': (8, lambda a, b: float(int(a) >> int(b))),
    '+': (9, lambda a, b: a + b), '-': (9, lambda a, b: a - b),
    '*': (10, lambda a, b: a * b), '/': (10, _div), '%': (10, _mod),
}

FUNCS = {
    'abs': abs, 'sqrt': lambda x: math.sqrt(x) if x >= 0 else 0.0, 'log': lambda x: math.log(x) if x > 0 else 0.0,
    'exp': math.exp, 'sin': math.sin, 'cos': math.cos, 'tan': math.tan, 'round': round,
    'floor': math.floor, 'ceil': math.ceil, 'min': min, 'max': max,
    'pow': lambda a, b: math.pow(a, b),
    'isNaN': lambda x: _b(x != x), 'isOnline': lambda: 1.0, 'isAdvancedMathAvailable': lambda: 1.0,
}


class _Parser:
    def __init__(self, tokens, env_get):
        self.t, self.i, self.get = tokens, 0, env_get

    def peek(self):
        return self.t[self.i]

    def take(self, op=None):
        tok = self.t[self.i]
        if op is not None and tok != ('op', op):
            raise ExprError(f'expected {op!r} got {tok!r}')
        self.i += 1
        return tok

    def parse(self):
        node = self.ternary()
        if self.peek()[0] != 'end':
            raise ExprError(f'trailing {self.peek()!r}')
        return node

    def ternary(self):
        cond = self.binary(1)
        if self.peek() == ('op', '?'):
            self.take('?')
            a = self.ternary()
            self.take(':')
            b = self.ternary()
            return lambda env, c=cond, a=a, b=b: a(env) if c(env) else b(env)
        return cond

    def binary(self, min_prec):
        left = self.unary()
        while True:
            tok = self.peek()
            if tok[0] != 'op' or tok[1] not in BINARY or BINARY[tok[1]][0] < min_prec:
                return left
            prec, fn = BINARY[tok[1]]
            self.take()
            right = self.binary(prec + 1)
            left = (lambda env, l=left, r=right, f=fn: f(l(env), r(env)))

    def unary(self):
        tok = self.peek()
        if tok == ('op', '-'):
            self.take(); v = self.unary(); return lambda env, v=v: -v(env)
        if tok == ('op', '+'):
            self.take(); return self.unary()
        if tok == ('op', '!'):
            self.take(); v = self.unary(); return lambda env, v=v: _b(not v(env))
        if tok == ('op', '~'):
            self.take(); v = self.unary(); return lambda env, v=v: float(~int(v(env)))
        return self.primary()

    def primary(self):
        kind, val = self.take()
        if kind == 'num':
            return lambda env, v=val: v
        if kind == 'op' and val == '(':
            node = self.ternary()
            self.take(')')
            return node
        if kind == 'id':
            if self.peek() == ('op', '('):
                self.take('(')
                args = []
                if self.peek() != ('op', ')'):
                    args.append(self.ternary())
                    while self.peek() == ('op', ','):
                        self.take(','); args.append(self.ternary())
                self.take(')')
                fn = FUNCS.get(val)
                if fn is None:
                    raise ExprError(f'unsupported function {val}')
                return lambda env, f=fn, a=args: float(f(*[x(env) for x in a]))
            if self.peek() == ('op', '['):            # array element -> unsupported, treat as 0
                raise ExprError('array access unsupported')
            return lambda env, n=val, g=self.get: g(env, n)
        raise ExprError(f'unexpected {val!r}')


def _default_get(env, name):
    v = env.get(name)
    if v is None:
        raise KeyError(name)
    return v


def compile_expr(text, env_get=_default_get):
    """Return f(env) -> float.  Raises ExprError for unsupported syntax."""
    return _Parser(tokenize(text), env_get).parse()


def identifiers(text):
    try:
        return {v for k, v in tokenize(text) if k == 'id' and v not in FUNCS}
    except ExprError:
        return set()
