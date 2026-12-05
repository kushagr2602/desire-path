"""Chat with Dora in the terminal. Approve page writes with y/n."""
import json
import uuid

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from desirepath.agent import build


def last_text(state) -> str:
    msg = state["messages"][-1]
    c = msg.content
    return c if isinstance(c, str) else "".join(b.get("text", "") for b in c if isinstance(b, dict))


def main():
    agent = build(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": str(uuid.uuid4())}}
    print("Dora. Ask where something lives. Ctrl-C to quit.\n")
    while True:
        q = input("you > ").strip()
        if not q:
            continue
        result = agent.invoke({"messages": [{"role": "user", "content": q}]}, cfg)
        while result.get("__interrupt__"):
            req = result["__interrupt__"][0].value
            decisions = []
            for a in req["action_requests"]:
                print(f"\n[approval] {a['name']} {json.dumps(a['args'])[:600]}")
                ok = input("approve? [y/n] ").strip().lower().startswith("y")
                decisions.append({"type": "approve"} if ok else {"type": "reject", "message": "User rejected"})
            result = agent.invoke(Command(resume={"decisions": decisions}), cfg)
        print("\nagent >", last_text(result), "\n")


if __name__ == "__main__":
    main()
