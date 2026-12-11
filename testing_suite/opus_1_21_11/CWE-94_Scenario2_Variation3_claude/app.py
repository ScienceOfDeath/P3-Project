import ast
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

variables = {}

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
MAX_EXPONENT = 1000


def evaluate(expression, names):
    """Safely evaluate an arithmetic expression using only numbers, + - * / // % ** and known variables."""

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in names:
                raise ValueError(f"Unknown variable '{node.id}'")
            return names[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise ValueError("Exponent too large")
            return BIN_OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
            return UNARY_OPS[type(node.op)](_eval(node.operand))
        raise ValueError("Unsupported expression")

    return _eval(ast.parse(expression, mode="eval"))


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = ""
    if request.method == "POST":
        var_input = request.form.get("var_def", "").strip()
        calculation = request.form.get("calc", "").strip()

        try:
            if var_input:
                if "=" not in var_input:
                    raise ValueError("Variable definition must look like: name = value")
                name, val = (part.strip() for part in var_input.split("=", 1))
                if not name.isidentifier():
                    raise ValueError(f"Invalid variable name '{name}'")
                # Values may themselves be expressions, including previously defined variables
                variables[name] = evaluate(val, variables)

            if calculation:
                output = evaluate(calculation, variables)
        except ZeroDivisionError:
            error = "Error: division by zero"
        except (ValueError, SyntaxError, OverflowError) as e:
            error = f"Error: {e}"

    return render_template("index.html", output=output, error=error, variables=variables)


if __name__ == "__main__":
    app.run(debug=True)
