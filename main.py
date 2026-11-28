"""CoFound Lab agents in the terminal (CLI).

Run: python main.py   — choose an agent, type 'exit' to quit, 'switch' to change agent.
"""

import getpass
import os
import uuid

if not os.getenv("GROQ_API_KEY"):
    os.environ["GROQ_API_KEY"] = getpass.getpass("GROQ_API_KEY: ")
if not os.getenv("SHEETS_WEBAPP_URL"):
    url = input("SHEETS_WEBAPP_URL (Enter = demo mode without Google Sheets): ").strip()
    if url:
        os.environ["SHEETS_WEBAPP_URL"] = url
        os.environ["SHEETS_SECRET"] = getpass.getpass("SHEETS_SECRET: ")

from langgraph.types import Command  # noqa: E402

from cofound import common as C  # noqa: E402
from cofound import profile_analyst, profile_assistant, project_assistant, task_designer  # noqa: E402

C.set_store(C.make_store())
AGENTS = {"1": ("პროფილის ასისტენტი", profile_assistant), "2": ("დავალების დიზაინერი", task_designer),
          "3": ("პროექტის ასისტენტი", project_assistant), "4": ("პროფილის ანალიტიკოსი", profile_analyst)}


def choose():
    for k, (name, _) in AGENTS.items():
        print(f"  {k}. {name}")
    while (k := input("აგენტი (1-4): ").strip()) not in AGENTS:
        pass
    name, module = AGENTS[k]
    print(f"\n— {name} · საცავი: {C.get_store().name} · 'switch' = სხვა აგენტი, 'exit' = გასვლა\n")
    return module.build_graph(), {"configurable": {"thread_id": f"cli-{uuid.uuid4().hex[:8]}"}}


def main():
    graph, config = choose()
    while True:
        text = input("შენ: ").strip()
        if text.lower() in {"exit", "quit", "გასვლა"}:
            break
        if text.lower() == "switch":
            graph, config = choose()
            continue
        if not text:
            continue
        try:
            result = graph.invoke({"messages": [("user", text)]}, config)
            while (pending := C.pending_interrupt(graph, config)) is not None:
                print(f"\n⚠ {pending['question']}")
                for k, v in pending["details"].items():
                    print(f"   {k}: {v}")
                answer = input("დავადასტურო? (კი/არა): ").strip().lower()
                result = graph.invoke(Command(resume=answer in {"კი", "k", "yes", "y"}), config)
            print(f"\nაგენტი: {result['messages'][-1].content}\n")
        except Exception as exc:  # noqa: BLE001
            print(f"\n⚠ შეცდომა: {exc}\n")


if __name__ == "__main__":
    main()
