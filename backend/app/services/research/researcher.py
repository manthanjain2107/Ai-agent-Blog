from sqlalchemy.orm import Session
from backend.app.services.research.base import ResearchPacket

def build_research_packet(db: Session, event_id: int) -> ResearchPacket:
    """
    Invokes the multi-agent parallel LangGraph workflow to collect, verify,
    and aggregate research nodes concurrently.
    """
    from backend.app.services.research.research_graph import research_graph
    
    # Initialize ResearchState
    initial_state = {
        "event_id": event_id,
        "db_session": db,
        "historical_results": {},
        "official_results": {},
        "market_results": {},
        "macro_results": {},
        "comparable_results": {},
        "publication_results": {},
        "free_web_results": {},
        "industry_ripple_results": {},
    }
    
    # Run the graph
    output = research_graph.invoke(initial_state)
    return output["compiled_packet"]
