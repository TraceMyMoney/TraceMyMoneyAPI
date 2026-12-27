import asyncio
import base64
import sys
import tempfile
from pathlib import Path

from langgraph.types import Command

from app.chat.multi_agent.graph import build_multi_agent_graph
from app.core.checkpointer import scoped_thread_id
from app.core.database import AsyncSessionLocal, engine


async def run_turn(user_id: str, graph_input, export_box: dict):
    """One chat request: new DB session, new graph, same memory."""
    config = {"configurable": {"thread_id": scoped_thread_id(user_id, "terminal")}}
    async with AsyncSessionLocal() as db:
        graph = await build_multi_agent_graph(db, user_id, export_box)
        return await graph.ainvoke(graph_input, config=config)


async def main(user_id: str):
    export_box = {}
    print("database host:", engine.url.host)
    while True:
        question = input("\nyou: ").strip()
        if question in ("", "exit"):
            break
        result = await run_turn(user_id, {"messages": [("human", question)]}, export_box)

        while result.get("__interrupt__"):
            print("approve?", result["__interrupt__"][0].value["summary"])
            decision = "approve" if input("y/n: ").strip() == "y" else "reject"
            result = await run_turn(user_id, Command(resume=decision), export_box)

        # print(f"{result['next_agent']}: {result['messages'][-1].content}")
        print(f"bot: {result['messages'][-1].content}")
        if export_box:
            path = Path(tempfile.gettempdir()) / export_box["filename"]
            await asyncio.to_thread(path.write_bytes, base64.b64decode(export_box["content_b64"]))
            print("file saved !", path)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
