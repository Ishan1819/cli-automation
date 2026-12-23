from app.agents.llm import get_chat_model
from langchain_core.messages import HumanMessage, SystemMessage


def generate_report_observations(metrics: dict) -> str:
    deterministic_summary = (
        f"The clinic had {metrics['total_appointments']} appointments on {metrics['date']}: "
        f"{metrics['completed_appointments']} completed, "
        f"{metrics['cancelled_appointments']} cancelled, "
        f"{metrics['missed_appointments']} missed, and "
        f"{metrics['upcoming_appointments']} upcoming. "
        f"{metrics['waitlist_offers_sent']} waitlist offers were sent and "
        f"{metrics['successful_waitlist_conversions']} converted successfully."
    )
    model = get_chat_model()
    if not model:
        return deterministic_summary
    system = (
        "Summarize only the supplied clinic metrics. Do not calculate, estimate or invent numbers. "
        "You may describe operational observations using those exact values."
    )
    response = model.invoke([
        SystemMessage(content=system),
        HumanMessage(content=deterministic_summary),
    ])
    return str(response.content)
