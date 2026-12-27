from app.chat.multi_agent.state import ChatState


def create_agent_node(agent):
    """Turn an agent into the graph node that gets one task and returns one answer."""

    async def run(state: ChatState) -> dict:
        messages = [*state["messages"], ("human", f"Your task: {state['task']}")]
        result = await agent.ainvoke({"messages": messages})
        return {"messages": result["messages"][-1]}

    return run
