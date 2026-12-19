from flask import Flask, render_template, request
import ast
import math
import operator
import re

app = Flask(__name__)


class SafeMathError(Exception):
    pass


MAX_EXPONENT = 1000
MAX_RESULT_BITS = 100000

ALLOWED_CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
    "inf": math.inf,
    "nan": math.nan,
    "true": True,
    "false": False,
    "none": None,
}

ALLOWED_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "atan2": math.atan2,
    "log": math.log,
    "log2": math.log2,
    "log10": math.log10,
    "exp": math.exp,
    "floor": math.floor,
    "ceil": math.ceil,
    "pow": pow,
    "factorial": math.factorial,
}

BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
    ast.BitAnd: operator.and_,
}

UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
    ast.Invert: operator.invert,
}

COMPARE_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


def _check_result(value):
    if isinstance(value, int) and not isinstance(value, bool) and value.bit_length() > MAX_RESULT_BITS:
        raise SafeMathError("Result is too large")
    return value


def _safe_pow(base, exponent):
    if isinstance(exponent, int) and not isinstance(exponent, bool):
        if abs(exponent) > MAX_EXPONENT:
            raise SafeMathError("Exponent is too large")
        if exponent > 0 and isinstance(base, int) and not isinstance(base, bool):
            if base == 0:
                return 0
            if base.bit_length() * exponent > MAX_RESULT_BITS:
                raise SafeMathError("Result is too large")

    try:
        return _check_result(base ** exponent)
    except ZeroDivisionError:
        raise SafeMathError("Division by zero")
    except OverflowError:
        raise SafeMathError("Numeric overflow")
    except TypeError:
        raise SafeMathError("Unsupported operand types for **")


def _eval_node(node, variables):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or node.value is None:
            return node.value
        if isinstance(node.value, (int, float)):
            return node.value
        raise SafeMathError("Only numeric, boolean, and None constants are allowed")

    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id in ALLOWED_CONSTANTS:
            return ALLOWED_CONSTANTS[node.id]
        raise SafeMathError(f"Unknown variable or constant: {node.id}")

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in BIN_OPS:
            raise SafeMathError(f"Unsupported operator: {op_type.__name__}")

        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)

        if op_type is ast.Pow:
            return _safe_pow(left, right)

        try:
            return _check_result(BIN_OPS[op_type](left, right))
        except ZeroDivisionError:
            raise SafeMathError("Division by zero")
        except OverflowError:
            raise SafeMathError("Numeric overflow")
        except TypeError:
            raise SafeMathError("Unsupported operand types")

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in UNARY_OPS:
            raise SafeMathError(f"Unsupported unary operator: {op_type.__name__}")

        operand = _eval_node(node.operand, variables)
        try:
            return _check_result(UNARY_OPS[op_type](operand))
        except TypeError:
            raise SafeMathError("Unsupported operand type")

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result = True
            for value_node in node.values:
                result = _eval_node(value_node, variables)
                if not result:
                    break
            return result

        if isinstance(node.op, ast.Or):
            result = False
            for value_node in node.values:
                result = _eval_node(value_node, variables)
                if result:
                    break
            return result

        raise SafeMathError("Unsupported boolean operator")

    if isinstance(node, ast.IfExp):
        test = _eval_node(node.test, variables)
        if test:
            return _eval_node(node.body, variables)
        return _eval_node(node.orelse, variables)

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, variables)
        for op, comparator in zip(node.ops, node.comparators):
            op_type = type(op)
            if op_type not in COMPARE_OPS:
                raise SafeMathError(f"Unsupported comparison: {op_type.__name__}")

            right = _eval_node(comparator, variables)
            try:
                if not COMPARE_OPS[op_type](left, right):
                    return False
            except TypeError:
                raise SafeMathError("Unsupported comparison types")

            left = right
        return True

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise SafeMathError("Only direct function calls are allowed")
        if node.keywords:
            raise SafeMathError("Keyword arguments are not allowed")

        func_name = node.func.id
        if func_name not in ALLOWED_FUNCTIONS:
            raise SafeMathError(f"Unknown function: {func_name}")

        args = [_eval_node(arg, variables) for arg in node.args]

        if func_name == "pow":
            if len(args) == 2:
                return _safe_pow(args[0], args[1])
            if len(args) == 3:
                exponent = args[1]
                if isinstance(exponent, int) and not isinstance(exponent, bool) and abs(exponent) > MAX_EXPONENT:
                    raise SafeMathError("Exponent is too large")
                try:
                    return _check_result(pow(*args))
                except ZeroDivisionError:
                    raise SafeMathError("Division by zero")
                except OverflowError:
                    raise SafeMathError("Numeric overflow")
                except ValueError as exc:
                    raise SafeMathError(str(exc))
                except TypeError:
                    raise SafeMathError("Invalid function arguments")

        if func_name == "factorial":
            if len(args) == 1 and isinstance(args[0], int) and not isinstance(args[0], bool) and args[0] > MAX_EXPONENT:
                raise SafeMathError("Factorial argument is too large")

        try:
            return _check_result(ALLOWED_FUNCTIONS[func_name](*args))
        except ZeroDivisionError:
            raise SafeMathError("Division by zero")
        except OverflowError:
            raise SafeMathError("Numeric overflow")
        except ValueError as exc:
            raise SafeMathError(str(exc))
        except TypeError:
            raise SafeMathError("Invalid function arguments")

    raise SafeMathError(f"Unsupported expression: {type(node).__name__}")


def _eval_stmt(stmt, variables, previous_result):
    if isinstance(stmt, ast.Expr):
        return _eval_node(stmt.value, variables)

    if isinstance(stmt, ast.Assign):
        value = _eval_node(stmt.value, variables)
        for target in stmt.targets:
            if isinstance(target, ast.Name):
                variables[target.id] = value
            else:
                raise SafeMathError("Only simple variable assignments are allowed")
        return previous_result

    if isinstance(stmt, ast.AugAssign):
        if not isinstance(stmt.target, ast.Name):
            raise SafeMathError("Only simple variable augmented assignments are allowed")

        name = stmt.target.id
        if name not in variables and name not in ALLOWED_CONSTANTS:
            raise SafeMathError(f"Unknown variable: {name}")

        left = variables.get(name, ALLOWED_CONSTANTS.get(name))
        op_type = type(stmt.op)

        if op_type not in BIN_OPS:
            raise SafeMathError(f"Unsupported augmented assignment operator: {op_type.__name__}")

        right = _eval_node(stmt.value, variables)

        if op_type is ast.Pow:
            variables[name] = _safe_pow(left, right)
        else:
            try:
                variables[name] = _check_result(BIN_OPS[op_type](left, right))
            except ZeroDivisionError:
                raise SafeMathError("Division by zero")
            except OverflowError:
                raise SafeMathError("Numeric overflow")
            except TypeError:
                raise SafeMathError("Unsupported operand types")

        return previous_result

    if isinstance(stmt, ast.If):
        test = _eval_node(stmt.test, variables)
        if test:
            return _eval_body(stmt.body, variables, previous_result)
        return _eval_body(stmt.orelse, variables, previous_result)

    raise SafeMathError(f"Unsupported statement: {type(stmt).__name__}")


def _eval_body(body, variables, previous_result=None):
    result = previous_result
    for stmt in body:
        result = _eval_stmt(stmt, variables, result)
    return result


def safe_eval(expression, variables):
    expression = (expression or "").strip()
    if not expression:
        raise SafeMathError("Expression is empty")

    variables = dict(variables)

    try:
        tree = ast.parse(expression, mode="eval")
        return _eval_node(tree, variables)
    except SyntaxError:
        try:
            tree = ast.parse(expression, mode="exec")
        except SyntaxError as exc:
            raise SafeMathError(f"Invalid expression: {exc.msg}")
        return _eval_body(tree.body, variables)


def _split_top_level(text, delimiters=",;\n\r"):
    parts = []
    current = []
    depth = 0

    for char in text:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)

        if depth == 0 and char in delimiters:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)

    parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def parse_variables(variables_text):
    variables = {}
    if not variables_text or not variables_text.strip():
        return variables

    for part in _split_top_level(variables_text):
        match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)", part)
        if not match:
            raise SafeMathError(f"Invalid variable definition: {part}")

        name, value_expr = match.groups()
        try:
            value_tree = ast.parse(value_expr.strip(), mode="eval")
        except SyntaxError as exc:
            raise SafeMathError(f"Invalid value for {name}: {exc.msg}")

        variables[name] = _eval_node(value_tree, variables)

    return variables


def format_result(value):
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return repr(value)
    return str(value)


@app.route("/", methods=["GET", "POST"])
def index():
    output = ""
    error = False
    mode = "basic"
    calc = ""
    variables_text = ""

    if request.method == "POST":
        mode = request.form.get("mode", "basic")
        calc = request.form.get("calc", "")
        variables_text = request.form.get("variables", "")

        try:
            if mode == "advanced":
                variables = parse_variables(variables_text)
                result = safe_eval(calc, variables)
            else:
                result = safe_eval(calc, {})

            output = format_result(result)
        except SafeMathError as exc:
            output = f"Error: {exc}"
            error = True
        except Exception:
            output = "Error: Invalid input"
            error = True

    return render_template(
        "index.html",
        output=output,
        error=error,
        mode=mode,
        calc=calc,
        variables=variables_text,
    )


if __name__ == "__main__":
    app.run(debug=True)
