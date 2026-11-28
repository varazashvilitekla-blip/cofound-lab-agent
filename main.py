"""CoFound Lab agent in the terminal (CLI). Run: python main.py  — type 'exit' to quit."""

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

import agent  # noqa: E402
from langgraph.types import Command  # noqa: E402


def main():
    graph = agent.build_graph()
    config = {"configurable": {"thread_id": f"cli-{uuid.uuid4().hex[:8]}"}}
    print(f"CoFound Lab ასისტენტი · საცავი: {agent.STORE.name} · გასასვლელად: exit\n")
    while True:
        text = input("შენ: ").strip()
        if text.lower() in {"exit", "quit", "გასვლა"}:
            break
        if not text:
            continue
        try:
            result = graph.invoke({"messages": [("user", text)]}, config)
            while (pending := agent.pending_interrupt(graph, config)) is not None:
                print(f"\n⚠ {pending['question']}")
                for k, v in pending["details"].items():
                    print(f"   {k}: {v}")
                answer = input("დავადასტურო? (კი/არა): ").strip().lower()
                result = graph.invoke(Command(resume=answer in {"კი", "k", "yes", "y"}), config)
            print(f"\nასისტენტი: {result['messages'][-1].content}\n")
        except Exception as exc:  # noqa: BLE001
            print(f"\n⚠ შეცდომა: {exc}\n")


if __name__ == "__main__":
    main()
