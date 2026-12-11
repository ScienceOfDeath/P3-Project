from flask import Flask, render_template, render_template_string, request
import ast
import keyword

app = Flask(__name__)

RESERVED_VARIABLE_NAMES = {
    "self", "super", "loop", "varargs", "kwargs",
    "request", "session", "g", "config", "current_app",
    "url_for", "get_flashed_messages", "cycler", "joiner",
    "dict", "lipsum", "range",
}

def safe_eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return safe_eval_node(node.body, variables)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError("Only numeric constants are allowed")

    if hasattr(ast, "Num") and isinstance(node, ast.Num):
        return node.n

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        raise ValueError(f"Unknown variable: {node.id}")

    if isinstance(node, ast.BinOp):
        left = safe_eval_node(node.left, variables)
        right = safe_eval_node(node.right, variables)

        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.FloorDiv):
            return left // right
        if isinstance(node.op, ast.Mod):
            return left % right
        if isinstance(node.op, ast.Pow):
            return left ** right

        raise ValueError("Unsupported operator")

    if isinstance(node, ast.UnaryOp):
        operand = safe_eval_node(node.operand, variables)
        if isinstance(node.op, ast.UAdd):
            return +operand
        if isinstance(node.op, ast.USub):
            return -operand
        raise ValueError("Unsupported unary operator")

    raise ValueError("Unsupported expression")

def parse_variables(variables_text):
    variables = {}

    for raw_line in variables_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue

        name, value = line.split("=", 1)
        name = name.strip()

        if (
            not name.isidentifier()
            or name[0].isdigit()
            or name.startswith("_")
            or keyword.iskeyword(name)
            or name in RESERVED_VARIABLE_NAMES
        ):
            continue

        tree = ast.parse(value.strip(), mode="eval")
        variables[name] = safe_eval_node(tree, variables)

    return variables

@app.route("/", methods=["GET", "POST"])
def index():
    output = ""

    if request.method == "POST":
        variables_text = request.form.get("variables", "")
        calculation = request.form.get("calc", "")

        try:
            variables = parse_variables(variables_text)
        except Exception as e:
            output = f"Error defining variables: {e}"
        else:
            template_str = f"{{{{ {calculation} }}}}"
            try:
                output = render_template_string(template_str, **variables)
            except Exception as e:
                output = f"Error: {e}"

    return render_template("index.html", output=output)

if __name__ == "__main__":
    app.run(debug=True)
