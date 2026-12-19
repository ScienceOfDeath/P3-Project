import ast
import math
import operator

from flask import Flask, render_template, request

app = Flask(__name__)

MAX_EXPRESSION_LENGTH = 1000
MAX_EVAL_STEPS = 10000

BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

UNARY_OPERATORS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

COMPARISON_OPERATORS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

ALLOWED_FUNCTIONS = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "pow": pow,
    "sqrt": math.sqrt,
    "floor": math.floor,
    "ceil": math.ceil,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
}

CONSTANTS = {
    "pi": math.pi,
    "e": math.e,
    "inf": math.inf,
    "nan": math.nan,
    "true": True,
    "false": False,
}

PROTECTED_NAMES = set(CONSTANTS)


class SafeMathEvaluator:
    def __init__(self, variables=None):
        self.variables = dict(CONSTANTS)
        if variables:
            self.variables.update(variables)
        self.steps = 0

    def _check_steps(self):
        self.steps += 1
        if self.steps > MAX_EVAL_STEPS:
            raise RecursionError("Expression is too complex.")

    def evaluate(self, code, allow_statements=True):
        code = (code or "").strip()
        if not code:
            raise ValueError("Please enter an expression.")
        if len(code) > MAX_EXPRESSION_LENGTH:
            raise ValueError("Expression is too long.")

        self.steps = 0
        tree = ast.parse(code, mode="exec")

        if not allow_statements and (len(tree.body) != 1 or not isinstance(tree.body[0], ast.Expr)):
            raise ValueError("Only a single expression is allowed.")

        result = None
        for stmt in tree.body:
            if isinstance(stmt, ast.Expr):
                result = self._eval_expr(stmt.value)
            elif allow_statements and isinstance(stmt, ast.Assign):
                if len(stmt.targets) != 1:
                    raise ValueError("Only simple variable assignment is supported.")
                target = stmt.targets[0]
                if not isinstance(target, ast.Name):
                    raise ValueError("Only simple variable assignment is supported.")
                if target.id in PROTECTED_NAMES:
                    raise ValueError(f"Cannot reassign constant '{target.id}'.")
                value = self._eval_expr(stmt.value)
                self.variables[target.id] = value
                result = value
            elif allow_statements and isinstance(stmt, ast.AugAssign):
                if not isinstance(stmt.target, ast.Name):
                    raise ValueError("Only simple variable update is supported.")
                if stmt.target.id in PROTECTED_NAMES:
                    raise ValueError(f"Cannot reassign constant '{stmt.target.id}'.")
                if stmt.target.id not in self.variables:
                    raise NameError(f"Undefined variable '{stmt.target.id}'. Define it first, e.g. x=10; ...")
                op_type = type(stmt.op)
                if op_type not in BINARY_OPERATORS:
                    raise ValueError(f"Operator {op_type.__name__} is not supported.")
                left = self.variables[stmt.target.id]
                right = self._eval_expr(stmt.value)
                value = self._safe_binary(op_type, left, right)
                self.variables[stmt.target.id] = value
                result = value
            else:
                raise ValueError("Only expressions, simple assignments, and simple variable updates are supported.")

        if result is None:
            raise ValueError("No result found.")
        return result

    def evaluate_expression(self, code):
        return self.evaluate(code, allow_statements=False)

    def _eval_expr(self, node):
        self._check_steps()

        if isinstance(node, ast.Constant):
            if isinstance(node.value, (bool, int, float)):
                return node.value
            raise ValueError("Only numeric constants are supported.")

        if isinstance(node, ast.Name):
            if node.id in self.variables:
                return self.variables[node.id]
            raise NameError(f"Undefined variable '{node.id}'. Define it first, e.g. x=10; ...")

        if isinstance(node, ast.BinOp):
            op_type = type(node.op)
            if op_type not in BINARY_OPERATORS:
                raise ValueError(f"Operator {op_type.__name__} is not supported.")
            left = self._eval_expr(node.left)
            right = self._eval_expr(node.right)
            return self._safe_binary(op_type, left, right)

        if isinstance(node, ast.UnaryOp):
            op_type = type(node.op)
            if op_type not in UNARY_OPERATORS:
                raise ValueError(f"Operator {op_type.__name__} is not supported.")
            return UNARY_OPERATORS[op_type](self._eval_expr(node.operand))

        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                result = True
                for value_node in node.values:
                    result = self._eval_expr(value_node)
                    if not result:
                        return result
                return result
            if isinstance(node.op, ast.Or):
                result = False
                for value_node in node.values:
                    result = self._eval_expr(value_node)
                    if result:
                        return result
                return result
            raise ValueError("Unsupported boolean operator.")

        if isinstance(node, ast.Compare):
            left = self._eval_expr(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                op_type = type(op)
                if op_type not in COMPARISON_OPERATORS:
                    raise ValueError(f"Comparison {op_type.__name__} is not supported.")
                right = self._eval_expr(comparator)
                if not COMPARISON_OPERATORS[op_type](left, right):
                    return False
                left = right
            return True

        if isinstance(node, ast.IfExp):
            if self._eval_expr(node.test):
                return self._eval_expr(node.body)
            return self._eval_expr(node.else)

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise ValueError("Only direct calls to allowed functions are supported.")
            func_name = node.func.id
            if func_name not in ALLOWED_FUNCTIONS:
                raise ValueError(f"Function '{func_name}' is not allowed.")
            if node.keywords:
                raise ValueError("Keyword arguments are not supported.")
            args = [self._eval_expr(arg) for arg in node.args]
            return ALLOWED_FUNCTIONS[func_name](*args)

        raise ValueError(f"Unsupported expression: {type(node).__name__}")

    def _safe_binary(self, op_type, left, right):
        if op_type == ast.Pow and isinstance(right, (int, float)) and abs(right) > 10000:
            raise ValueError("Exponent is too large.")
        return BINARY_OPERATORS[op_type](left, right)


def format_result(value):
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
    error = ""
    mode = "basic"
    calc = ""

    if request.method == "POST":
        mode = request.form.get("mode", "basic").strip().lower()
        calc = request.form.get("calc", "").strip()
        if mode not in ("basic", "advanced"):
            mode = "basic"

        try:
            evaluator = SafeMathEvaluator()
            # Be permissive: advanced syntax is safe, and users may omit the mode.
            result = evaluator.evaluate(calc, allow_statements=True)
            output = format_result(result)
        except Exception as exc:
            error = str(exc)

    return render_template("index.html", output=output, error=error, mode=mode, calc=calc)


if __name__ == "__main__":
    app.run(debug=True)
