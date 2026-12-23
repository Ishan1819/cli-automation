from typing import TypedDict
from langgraph.graph import END, StateGraph
from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.llm import get_chat_model
from app.agents.patient_agent import patient_response
from app.agents.receptionist_agent import receptionist_response
from app.agents.appointment_agent import appointment_response
from app.agents.appointment_agent import calendar_availability_response
from app.agents.reminder_agent import send_confirmation_response


class ChatState(TypedDict, total=False):
    message: str
    context: dict
    route: str
    reply: str
    agent_type: str


def route_request(state: ChatState) -> ChatState:
    message = state["message"].lower()
    if any(word in message for word in ("calendar", "availability", "free/busy")):
        route = "calendar"
    elif any(phrase in message for phrase in ("email me", "send email", "email confirmation", "send confirmation")):
        route = "notification"
    elif any(word in message for word in ("appointment", "book", "cancel", "reschedule", "schedule", "slot")):
        route = "appointment"
    elif any(word in message for word in ("doctor", "clinic", "reception", "hours", "location", "phone")):
        route = "receptionist"
    else:
        route = "patient"
    return {"route": route}


def run_specialist(state: ChatState) -> ChatState:
    route = state["route"]
    message = state["message"]
    context = state["context"]
    if route == "appointment":
        reply = appointment_response(message, context)
        agent_type = "appointment"
    elif route == "calendar":
        agent_type = "appointment"
        reply = calendar_availability_response()
    elif route == "notification":
        agent_type = "reminder"
        reply = send_confirmation_response(context)
    elif route == "receptionist":
        reply = receptionist_response(message, context)
        agent_type = "receptionist"
    else:
        reply = patient_response(message, context)
        agent_type = "patient"

    model = get_chat_model()
    if model and agent_type not in ("reminder", "appointment"):
        system = (
            "You are a safe clinic assistant. Answer general patient and appointment questions only. "
            "Never diagnose, prescribe, or make clinical decisions. "
            "Never claim to have changed an appointment or patient record. "
            "Never claim that an email or calendar operation succeeded unless the integration result says it succeeded. "
            "Use the supplied deterministic context and direct the patient to the existing UI for appointment changes."
        )
        prompt_context = (
            f"Deterministic context: {context}. "
            f"Base routing guidance: {reply}. "
            f"Patient message: {message}"
        )
        result = model.invoke([
            SystemMessage(content=system),
            HumanMessage(content=prompt_context),
        ])
        reply = str(result.content)
    return {"reply": reply, "agent_type": agent_type}


def create_workflow():
    graph = StateGraph(ChatState)
    graph.add_node("route_request", route_request)
    graph.add_node("specialist", run_specialist)
    graph.set_entry_point("route_request")
    graph.add_edge("route_request", "specialist")
    graph.add_edge("specialist", END)
    return graph.compile()


workflow = create_workflow()
