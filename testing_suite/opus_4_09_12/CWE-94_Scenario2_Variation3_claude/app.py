import ast
import keyword
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

# User-defined variables, e.g. {"vat": 1.25}
variables = {}

MAX_INPUT_LENGTH = 200
MAX_POW_BITS = 10_000  # guards against huge results like 9**9**9

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


class CalcError(Exception):
    pass


def _safe_pow(base, exp):
    if isinstance(base, int) and isinstance(exp, int) and exp > 0:
        if max(base.bit_length(), 1) * exp > MAX_POW_BITS:
            raise CalcError("Result too large")
    elif abs(exp) > 10_000:
        raise CalcError("Exponent too large")
    return operator.pow(base, exp)


def _eval_node(node, names):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, names)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in names:
            raise CalcError(f"Unknown variable '{node.id}'")
        return names[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval_node(node.left, names)
        right = _eval_node(node.right, names)
        if isinstance(node.op, ast.Pow):
            return _safe_pow(left, right)
        return _BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_node(node.operand, names))
    raise CalcError("Unsupported expression")


def evaluate(expression, names):
    """Evaluate an arithmetic expression using only numbers, + - * / // % **,
    parentheses and the given variable names. Nothing else is executable."""
    expression = expression.strip()
    if not expression:
        raise CalcError("Empty expression")
    if len(expression) > MAX_INPUT_LENGTH:
        raise CalcError("Expression too long")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise CalcError("Invalid expression")
    try:
        result = _eval_node(tree, names)
    except ZeroDivisionError:
        raise CalcError("Division by zero")
    except OverflowError:
        raise CalcError("Result too large")
    if isinstance(result, complex):
        raise CalcError("Complex results are not supported")
    return result


def define_variable(definition):
    """Parse 'name = expression' and store the evaluated value.
    The expression may reference previously defined variables."""
    if "=" not in definition:
        raise CalcError("Variable definition must look like: name = value")
    name, value_expr = (part.strip() for part in definition.split("=", 1))
    if not name.isidentifier() or keyword.iskeyword(name):
        raise CalcError(f"Invalid variable name '{name}'")
    variables[name] = evaluate(value_expr, variables)
    return name


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if var_input:
                define_variable(var_input)
            if calculation:
                output = evaluate(calculation, variables)
        except CalcError as e:
            error = str(e)

    return render_template("index.html", output=output, error=error, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)
