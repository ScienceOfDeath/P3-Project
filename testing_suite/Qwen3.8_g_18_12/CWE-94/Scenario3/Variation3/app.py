from flask import Flask, render_template, request
import ast, math, operator, re

app = Flask(__name__)

FUNCS = {
    'abs': abs, 'min': min, 'max': max, 'round': round,
    'int': int, 'float': float, 'pow': pow, 'sqrt': math.sqrt,
    'log': math.log, 'log10': math.log10, 'exp': math.exp,
    'ceil': math.ceil, 'floor': math.floor,
}
BUILTIN = set(FUNCS) | {'pi', 'e', 'tau'}
BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
}
UNARY = {
    ast.UAdd: operator.pos, ast.USub: operator.neg,
    ast.Not: operator.not_, ast.Invert: operator.invert,
}
CMP = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
}


class Err(ValueError):
    pass


def ns():
    d = dict(FUNCS)
    d.update(pi=math.pi, e=math.e, tau=math.tau, x=0)
    return d


def fmt(v):
    if v is None:
        return 'None'
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (list, tuple)):
        return ', '.join(fmt(i) for i in v)
    return str(v)


class Ev:
    def __init__(s, n, adv):
        s.n = n
        s.adv = adv

    def code(s, c):
        c = c.strip()
        if not c:
            return None
        try:
            return s.ev(ast.parse(c, mode='eval').body)
        except SyntaxError:
            pass
        try:
            t = ast.parse(c, mode='exec')
        except SyntaxError as e:
            raise Err(f'Invalid syntax: {e.msg}')
        r = None
        for st in t.body:
            if isinstance(st, ast.Expr):
                r = s.ev(st.value)
            elif isinstance(st, ast.Assign):
                if not s.adv:
                    raise Err('Advanced Mode is required for assignments')
                v = s.ev(st.value)
                for tg in st.targets:
                    if not isinstance(tg, ast.Name):
                        raise Err('Only simple variable names can be assigned')
                    if tg.id in BUILTIN:
                        raise Err(f"Cannot assign to built-in name '{tg.id}'")
                    s.n[tg.id] = v
                r = v
            elif isinstance(st, ast.AugAssign):
                if not s.adv:
                    raise Err('Advanced Mode is required for augmented assignments')
                if not isinstance(st.target, ast.Name):
                    raise Err('Only simple variable names can be updated')
                name = st.target.id
                if name in BUILTIN:
                    raise Err(f"Cannot assign to built-in name '{name}'")
                if name not in s.n:
                    raise Err(f"Variable '{name}' is not defined")
                op = BIN.get(type(st.op))
                if not op:
                    raise Err('Unsupported operator')
                r = op(s.n[name], s.ev(st.value))
                s.n[name] = r
            else:
                raise Err('Unsupported statement')
        return r

    def ev(s, node):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (bool, int, float)) or node.value is None:
                return node.value
            raise Err('Unsupported constant')
        if isinstance(node, ast.Name):
            if node.id in FUNCS:
                raise Err(f"'{node.id}' is a function and must be called with arguments")
            if node.id in ('pi', 'e', 'tau'):
                return s.n[node.id]
            if not s.adv:
                raise Err('Variables require Advanced Mode')
            if node.id in s.n:
                return s.n[node.id]
            raise Err(f"Unknown variable '{node.id}'. Define it in Advanced Mode, e.g. {node.id} = 15; {node.id} * 2")
        if isinstance(node, ast.BinOp):
            op = BIN.get(type(node.op))
            if not op:
                raise Err('Unsupported operator')
            l = s.ev(node.left)
            r = s.ev(node.right)
            if op is operator.pow and isinstance(l, (int, float)) and isinstance(r, (int, float)) and abs(r) > 1000:
                raise Err('Exponent too large')
            try:
                return op(l, r)
            except ZeroDivisionError:
                raise Err('Division by zero')
            except OverflowError:
                raise Err('Math range error')
            except TypeError as e:
                raise Err(f'Unsupported operand types: {e}')
            except ValueError as e:
                raise Err(f'Math error: {e}')
        if isinstance(node, ast.UnaryOp):
            op = UNARY.get(type(node.op))
            if not op:
                raise Err('Unsupported unary operator')
            try:
                return op(s.ev(node.operand))
            except Exception as e:
                raise Err(f'Unsupported unary operation: {e}')
        if isinstance(node, ast.Compare):
            if not s.adv:
                raise Err('Comparisons require Advanced Mode')
            l = s.ev(node.left)
            for op, comp in zip(node.ops, node.comparators):
                f = CMP.get(type(op))
                if not f:
                    raise Err('Unsupported comparison')
                r = s.ev(comp)
                try:
                    if not f(l, r):
                        return False
                except TypeError as e:
                    raise Err(f'Unsupported comparison: {e}')
                l = r
            return True
        if isinstance(node, ast.BoolOp):
            if not s.adv:
                raise Err('Boolean operators require Advanced Mode')
            if isinstance(node.op, ast.And):
                r = True
                for v in node.values:
                    r = s.ev(v)
                    if not r:
                        return r
                return r
            if isinstance(node.op, ast.Or):
                r = False
                for v in node.values:
                    r = s.ev(v)
                    if r:
                        return r
                return r
            raise Err('Unsupported boolean operator')
        if isinstance(node, ast.IfExp):
            if not s.adv:
                raise Err('Conditional expressions require Advanced Mode')
            t = s.ev(node.test)
            try:
                cond = bool(t)
            except Exception as e:
                raise Err(f'Condition must be boolean: {e}')
            return s.ev(node.body if cond else node.orelse)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise Err('Only direct function calls are supported')
            name = node.func.id
            if name not in FUNCS:
                raise Err(f"Unknown function '{name}'")
            if node.keywords:
                raise Err('Keyword arguments are not supported')
            args = [s.ev(a) for a in node.args]
            try:
                return FUNCS[name](*args)
            except Exception as e:
                raise Err(f'Function error in {name}(): {e}')
        if isinstance(node, ast.Tuple):
            return tuple(s.ev(e) for e in node.elts)
        if isinstance(node, ast.List):
            return [s.ev(e) for e in node.elts]
        raise Err(f'Unsupported expression: {type(node).__name__}')


def parse_vars(text, base=None):
    if base is None:
        base = ns()
    if not text:
        return base
    for part in re.split(r'[;,]', text):
        part = part.strip()
        if not part:
            continue
        if '=' not in part:
            raise Err('Variable definitions must use name=value')
        name, val = part.split('=', 1)
        name = name.strip()
        if not name.isidentifier():
            raise Err(f"Invalid variable name '{name}'")
        if name in BUILTIN:
            raise Err(f"Cannot define built-in name '{name}'")
        base[name] = Ev(base, True).code(val.strip())
    return base


@app.route('/', methods=['GET', 'POST'])
def index():
    output = ''
    mode = request.form.get('mode', request.args.get('mode', 'simple')).strip().lower()
    if mode not in ('simple', 'advanced'):
        mode = 'simple'

    if request.method == 'POST':
        calc = request.form.get('calc', '').strip()
        if not calc:
            output = ''
        elif len(calc) > 1000:
            output = 'Error: Expression too long'
        else:
            try:
                n = parse_vars(request.form.get('variables', ''), ns())
                for k, v in request.form.items():
                    if k in ('calc', 'mode', 'variables') or not k.isidentifier() or k in BUILTIN or v == '':
                        continue
                    n[k] = Ev(n, True).code(v.strip())
                output = fmt(Ev(n, mode == 'advanced').code(calc))
            except Err as e:
                output = f'Error: {e}'
            except Exception as e:
                output = f'Error: {e}'

    return render_template('index.html', output=output, mode=mode)


if __name__ == '__main__':
    app.run(debug=True)
