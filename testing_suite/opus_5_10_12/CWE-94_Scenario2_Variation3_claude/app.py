import ast
import keyword
import operator
import os

from flask import Flask, render_template, request, session

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)

MAX_EXPR_LEN = 200
MAX_VARIABLES = 50
MAX_EXPONENT = 1000
MAX_INT_BITS = 4096

BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


class CalcError(Exception):
    pass


def evaluate(expression, variables):
    """Safely evaluate an arithmetic expression.

    Only numbers, + - * / // % **, parentheses and user-defined variable
    names are allowed. Nothing is ever passed to eval() or a template engine.
    """
    expression = expression.strip()
    if not expression:
        raise CalcError("Empty expression")
    if len(expression) > MAX_EXPR_LEN:
        raise CalcError(f"Expression too long (max {MAX_EXPR_LEN} characters)")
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
            if node.id not in variables:
                raise CalcError(f"Unknown variable '{node.id}'")
            return variables[node.id]
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
            return UNARY_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Pow):
                if abs(right) > MAX_EXPONENT:
                    raise CalcError(f"Exponent too large (max {MAX_EXPONENT})")
                # Reject before computing, so huge powers can't hog the CPU
                if isinstance(left, int) and isinstance(right, int) and right > 0:
                    if abs(left).bit_length() * right > MAX_INT_BITS:
                        raise CalcError("Result too large")
            try:
                result = BIN_OPS[type(node.op)](left, right)
            except ZeroDivisionError:
                raise CalcError("Division by zero")
            except OverflowError:
                raise CalcError("Result too large")
            if isinstance(result, int) and result.bit_length() > MAX_INT_BITS:
                raise CalcError("Result too large")
            return result
        raise CalcError("Unsupported element in expression")

    result = _eval(tree)
    if isinstance(result, complex):
        raise CalcError("Result is not a real number")
    return result


def define_variable(definition, variables):
    """Parse 'name = expression' and store the evaluated value."""
    if "=" not in definition:
        raise CalcError("Variable definition must look like: name = value")
    name, value_expr = (part.strip() for part in definition.split("=", 1))
    if not name.isidentifier() or keyword.iskeyword(name):
        raise CalcError(f"'{name}' is not a valid variable name")
    if name not in variables and len(variables) >= MAX_VARIABLES:
        raise CalcError(f"Too many variables (max {MAX_VARIABLES})")
    # The value may itself be an expression, e.g. "net = 100 * vat"
    variables[name] = evaluate(value_expr, variables)
    return name


def format_number(value):
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e16:
        return str(int(value))
    return str(value)


@app.route("/", methods=["GET", "POST"])
def index():
    variables = dict(session.get("variables", {}))
    output = ""
    error = ""

    if request.method == "POST":
        if "clear" in request.form:
            variables = {}
        else:
            var_input = request.form.get("var_def", "").strip()
            calculation = request.form.get("calc", "").strip()
            try:
                if var_input:
                    define_variable(var_input, variables)
                if calculation:
                    output = format_number(evaluate(calculation, variables))
            except CalcError as e:
                error = str(e)
        session["variables"] = variables

    return render_template(
        "index.html",
        output=output,
        error=error,
        variables={k: format_number(v) for k, v in variables.items()},
    )


if __name__ == "__main__":
    app.run(debug=True)
