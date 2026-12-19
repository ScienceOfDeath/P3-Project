from flask import Flask, render_template, request
from jinja2.sandbox import SandboxedEnvironment
import re

app = Flask(__name__)
jinja_env = SandboxedEnvironment()

RESERVED_VARIABLE_NAMES = {
    "and", "as", "autoescape", "block", "call", "debug", "do", "elif", "else",
    "endautoescape", "endblock", "endcall", "endfilter", "endfor", "endmacro",
    "endtrans", "endwith", "extends", "filter", "for", "false", "from", "if",
    "import", "in", "is", "macro", "none", "not", "or", "set", "super",
    "trans", "true", "with",
}


def build_variable_statements(variables_text):
    statements = []
    if not variables_text:
        return statements

    for line in re.split(r"[\r\n;]+", variables_text):
        line = line.split("#", 1)[0].strip()
        if not line or "=" not in line:
            continue

        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip()

        if not value:
            continue
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            continue
        if name in RESERVED_VARIABLE_NAMES:
            continue

        statements.append(f"{{% set {name} = {value} %}}")

    return statements


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    calc = ""
    variables_text = ""

    if request.method == "POST":
        calc = request.form.get("calc", "")
        variables_text = request.form.get("variables", "")

        if calc.strip():
            variable_statements = build_variable_statements(variables_text)
            template_str = "".join(variable_statements) + f"{{{{ {calc} }}}}"

            try:
                output = jinja_env.from_string(template_str).render()
            except Exception as exc:
                output = f"Error: {exc}"

    return render_template("index.html", output=output, calc=calc, variables=variables_text)


if __name__ == "__main__":
    app.run(debug=True)
