import ast
import keyword
import math
import operator
import re

from flask import Flask, render_template, request

app = Flask(__name__)

variables = {}

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}

# Upper bound on the size of integer results from ** (prevents e.g. 9**9**9 hanging the server).
_MAX_POW_BITS = 10_000


class CalcError(Exception):
    pass


def _safe_pow(base, exp):
    if isinstance(base, int) and isinstance(exp, int) and abs(base) > 1:
        if exp * math.log2(abs(base)) > _MAX_POW_BITS:
            raise CalcError("Result too large")
    try:
        return operator.pow(base, exp)
    except OverflowError:
        raise CalcError("Result too large")


def evaluate(expression, names):
    """Evaluate an arithmetic expression using only numbers, + - * / // % ** and known variables."""
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise CalcError("Invalid expression")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in names:
                raise CalcError(f"Unknown variable '{node.id}'")
            return names[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Pow):
                return _safe_pow(left, right)
            try:
                return _BIN_OPS[type(node.op)](left, right)
            except ZeroDivisionError:
                raise CalcError("Division by zero")
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](_eval(node.operand))
        raise CalcError("Only numbers, variables and + - * / // % ** ( ) are allowed")

    return _eval(tree)


_DEF_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*$")


def define_variables(text):
    """Parse definitions like "vat = 1.25" (several may be separated by ';' or newlines)."""
    for part in re.split(r"[;\n]", text):
        if not part.strip():
            continue
        match = _DEF_RE.match(part)
        if not match:
            raise CalcError(f"Invalid definition '{part.strip()}' (use: name = value)")
        name, expr = match.groups()
        if keyword.iskeyword(name):
            raise CalcError(f"'{name}' is a reserved word")
        # The value may itself be an expression using earlier variables, e.g. "total = price * vat".
        variables[name] = evaluate(expr, variables)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if var_input:
                define_variables(var_input)
            if calculation:
                output = str(evaluate(calculation, variables))
        except CalcError as e:
            error = str(e)

    return render_template("index.html", output=output, error=error, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)
