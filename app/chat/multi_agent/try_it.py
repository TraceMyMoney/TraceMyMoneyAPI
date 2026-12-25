import asyncio
import sys

from langgraph.types import Command

from app.chat.agent.memory import scoped_thread_id
from app.chat.multi_agent.graph import build_multi_agent_graph
from app.core.database import AsyncSessionLocal, engine


async def run_turn(user_id: str, graph_input):
    """One chat request: new DB session, new graph, same memory."""
    config = {"configurable": {"thread_id": scoped_thread_id(user_id, "terminal")}}
    async with AsyncSessionLocal() as db:
        graph = await build_multi_agent_graph(db, user_id)
        return await graph.ainvoke(graph_input, config=config)


async def main(user_id: str):
    print("database host:", engine.url.host)
    while True:
        question = input("\nyou: ").strip()
        if question in ("", "exit"):
            break
        result = await run_turn(user_id, {"messages": [("human", question)]})

        while result.get("__interrupt__"):
            print("approve?", result["__interrupt__"][0].value["summary"])
            decision = "approve" if input("y/n: ").strip() == "y" else "reject"
            result = await run_turn(user_id, Command(resume=decision))

        # print(f"{result['next_agent']}: {result['messages'][-1].content}")
        print(f"bot: {result['messages'][-1].content}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
