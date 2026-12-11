import ast
import keyword
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

# NOTE: module-level storage is shared by every visitor of the app.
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
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

MAX_EXPR_LEN = 200
MAX_EXPONENT = 1000


class CalcError(Exception):
    pass


def safe_eval(expr, names):
    """Evaluate a pure arithmetic expression. Only numbers, the operators
    + - * / // % ** and parentheses, and the names in `names` are allowed."""
    if len(expr) > MAX_EXPR_LEN:
        raise CalcError(f"Expression is too long (max {MAX_EXPR_LEN} characters)")
    try:
        tree = ast.parse(expr, mode="eval")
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
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise CalcError(f"Exponent too large (max {MAX_EXPONENT})")
            return _BIN_OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](_eval(node.operand))
        raise CalcError("Only numbers, variables and + - * / // % ** ( ) are allowed")

    try:
        return _eval(tree)
    except ZeroDivisionError:
        raise CalcError("Division by zero")
    except (OverflowError, ValueError, TypeError) as e:
        raise CalcError(f"Math error: {e}")


def define_variable(definition):
    """Parse 'name = expression' and store the evaluated value."""
    if "=" not in definition:
        raise CalcError("Variable definitions must look like: name = value")
    name, value_expr = (part.strip() for part in definition.split("=", 1))
    if not name.isidentifier() or keyword.iskeyword(name):
        raise CalcError(f"'{name}' is not a valid variable name")
    # The value may itself use previously defined variables, e.g. "gross = net * vat"
    variables[name] = safe_eval(value_expr, variables)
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
                name = define_variable(var_input)
                if not calculation:
                    output = f"{name} = {variables[name]}"
            if calculation:
                output = safe_eval(calculation, variables)
        except CalcError as e:
            error = str(e)

    return render_template("index.html", output=output, error=error, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)
