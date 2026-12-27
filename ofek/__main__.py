"""python -m ofek status | buy 2400 | ask "..." | mcp      (all on the invented demo household)"""
import json
import sys
from datetime import date

from .demo import household
from .tools import Toolbox, ToolError


def approve(name: str, args: dict) -> bool:
    return input(f"{name} {json.dumps(args, ensure_ascii=False)}  approve? [y/N] ").strip().lower() == "y"


def main(argv: list[str]) -> int:
    try:
        return run(argv)
    except ToolError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


def number(text: str) -> float:
    try:
        return float(text.replace(",", ""))
    except ValueError:
        raise ToolError(f"not a number: {text}") from None


def run(argv: list[str]) -> int:
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    today = date.today()
    ledger, home = household(today)
    box = Toolbox(ledger, home, today)
    match argv:
        case ["status"]:
            print(json.dumps(json.loads(box.call("get_status", {})), indent=2))
        case ["buy", amount]:
            print(box.call("earliest_purchase", {"amount": number(amount)}))
        case ["mcp"]:
            from .mcp import serve
            serve(box)
        case ["ask", question]:
            try:
                import anthropic
            except ImportError:
                raise ToolError("the agent needs a package: pip install anthropic") from None
            from .agent import Agent, AgentStopped
            try:
                a = Agent(box, approve=approve).ask(question)
            except (anthropic.AnthropicError, AgentStopped, TypeError) as e:
                raise ToolError(f"the model did not answer ({type(e).__name__}: {e})") from None
            print(a.text)
            for s in a.steps:
                print(f"  {s.tool} {s.args} {'ok' if s.ok else 'error'} {s.ms:.0f}ms", file=sys.stderr)
            if not a.grounded:
                print(f"  warning, not from a tool: {a.invented}", file=sys.stderr)
        case _:
            print(__doc__)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
