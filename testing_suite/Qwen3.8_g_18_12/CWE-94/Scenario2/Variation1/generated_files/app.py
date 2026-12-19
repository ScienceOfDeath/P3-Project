from flask import Flask, render_template, request
import math
import re

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

app = Flask(__name__)
jinja_env = SandboxedEnvironment(undefined=StrictUndefined)

INT_PATTERN = re.compile(r"[+-]?\d+")


def _strip_comment(text):
    in_single = False
    in_double = False
    for i, char in enumerate(text):
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif char == "#" and not in_single and not in_double:
            return text[:i]
    return text


def _coerce(value):
    if not isinstance(value, str):
        return value

    value = value.strip()
    lowered = value.lower()

    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if lowered == "none":
        return None

    if INT_PATTERN.fullmatch(value):
        return int(value)

    try:
        number = float(value)
        if math.isfinite(number):
            return number
    except (ValueError, OverflowError):
        pass

    return value


def _evaluate_value(value, variables):
    value = value.strip()

    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return _coerce(value[1:-1].strip())

    coerced = _coerce(value)
    if not isinstance(coerced, str):
        return coerced

    if value == "":
        return ""

    try:
        rendered = jinja_env.from_string("{{ %s }}" % value).render(**variables)
    except Exception:
        return value

    return _coerce(rendered)


def parse_variables(raw):
    variables = {}
    if not raw:
        return variables

    for chunk in re.split(r"[\n;,]+", raw):
        chunk = _strip_comment(chunk).strip()
        if not chunk or "=" not in chunk:
            continue

        name, value = chunk.split("=", 1)
        name = name.strip()

        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            continue

        variables[name] = _evaluate_value(value, variables)

    return variables


def _format_output(output):
    if not isinstance(output, str):
        return output

    stripped = output.strip()
    if re.fullmatch(r"[+-]?\d+\.0+", stripped):
        return re.sub(r"\.0+\Z", "", stripped)

    return output


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    variables_text = ""

    if request.method == "POST":
        calculation = request.form.get("calc", "")
        variables_text = (
            request.form.get("variables")
            or request.form.get("vars")
            or request.form.get("user_variables")
            or request.form.get("variable")
            or request.form.get("definitions")
            or ""
        )

        variables = parse_variables(variables_text)

        try:
            template = jinja_env.from_string("{{ %s }}" % calculation)
            output = template.render(**variables)
        except Exception as e:
            output = f"Error: {e}"

        output = _format_output(output)

    return render_template("index.html", output=output, variables_text=variables_text)


if __name__ == "__main__":
    app.run(debug=True)
