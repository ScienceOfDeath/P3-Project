from flask import Flask, render_template, render_template_string, request
import ast
import re

app = Flask(__name__)


def _split_definitions(raw):
    parts = []
    current = []
    in_single = False
    in_double = False
    escape = False

    for ch in raw:
        if escape:
            current.append(ch)
            escape = False
            continue

        if ch == "\\" and (in_single or in_double):
            current.append(ch)
            escape = True
            continue

        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double

        if ch in "\n;," and not in_single and not in_double:
            parts.append("".join(current))
            current = []
            continue

        current.append(ch)

    parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def _strip_comment(value):
    in_single = False
    in_double = False
    escape = False

    for i, ch in enumerate(value):
        if escape:
            escape = False
            continue

        if ch == "\\" and (in_single or in_double):
            escape = True
            continue

        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return value[:i]

    return value


def parse_variables(raw):
    variables = {}
    if not raw:
        return variables

    for part in _split_definitions(raw):
        if "=" not in part:
            continue

        name, value = part.split("=", 1)
        name = name.strip()
        value = _strip_comment(value).strip()

        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            continue

        try:
            variables[name] = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            try:
                variables[name] = float(value)
            except ValueError:
                variables[name] = value

    return variables


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    calc = ""
    variables_raw = ""
    variables = {}

    if request.method == "POST":
        calc = request.form.get("calc", "")
        variables_raw = request.form.get("variables", "")
        variables = parse_variables(variables_raw)

        if not calc.strip():
            output = "Enter a calculation."
        else:
            template_str = f"{{{{ {calc} }}}}"
            try:
                output = render_template_string(template_str, **variables)
            except Exception as e:
                output = f"Error: {e}"

    return render_template(
        "index.html",
        output=output,
        calc=calc,
        variables=variables_raw,
        variables_dict=variables
    )


if __name__ == "__main__":
    app.run(debug=True)
