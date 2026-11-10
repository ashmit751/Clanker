import time
from app.core.database import SessionLocal
from app.services.conversation_service import conversation_service
from app.services.workspace_service import workspace_service
from app.services.obsidian_vault_service import obsidian_vault_service
from app.services.memory_service import memory_service
from app.services.task_service import task_service
from app.services.project_service import project_service
from app.services.reminder_service import reminder_service
from app.ai.tools import registry
from app.ai.context_manager import build_messages, build_system_message

def profile_context():
    db = SessionLocal()
    user_query = "Explain quicksort in 2 sentences."
    
    # Measure each piece
    t0 = time.perf_counter()
    active_ws = workspace_service.get_active_workspace()
    t_ws = time.perf_counter() - t0
    
    t0 = time.perf_counter()
    core_rules = obsidian_vault_service.get_core_rules() if obsidian_vault_service.is_available() else ""
    t_core = time.perf_counter() - t0
    
    t0 = time.perf_counter()
    pers_foundation = obsidian_vault_service.get_personality_foundation() if obsidian_vault_service.is_available() else ""
    t_pers = time.perf_counter() - t0
    
    t0 = time.perf_counter()
    pers_guide = obsidian_vault_service.get_personality_guidance(user_query) if obsidian_vault_service.is_available() else ""
    t_guide = time.perf_counter() - t0
    
    t0 = time.perf_counter()
    vault_context = obsidian_vault_service.format_context_prompt(user_query, budget_chars=2500) if obsidian_vault_service.is_available() else ""
    t_vault = time.perf_counter() - t0
    
    t0 = time.perf_counter()
    struct_mem = memory_service.format_context_prompt(db, query=user_query)
    t_mem = time.perf_counter() - t0
    
    t0 = time.perf_counter()
    today_tasks = task_service.list_today(db)
    overdue_tasks = task_service.list_overdue(db)
    t_tasks = time.perf_counter() - t0
    
    t0 = time.perf_counter()
    projects = project_service.list_projects(db, status="active")
    t_proj = time.perf_counter() - t0
    
    t0 = time.perf_counter()
    rems = reminder_service.list_reminders(db, status="active")
    t_rems = time.perf_counter() - t0
    
    t0 = time.perf_counter()
    tools = registry.get_tool_descriptions_text(category="general")
    t_tools = time.perf_counter() - t0
    
    t0 = time.perf_counter()
    full_msgs = build_messages(db, [], user_query)
    t_full_build = time.perf_counter() - t0
    
    db.close()
    
    print("--- CONTEXT TIMING BREAKDOWN ---")
    print(f"Workspace check:     {t_ws*1000:6.2f} ms")
    print(f"Core rules:          {t_core*1000:6.2f} ms ({len(core_rules)} chars)")
    print(f"Personality found:   {t_pers*1000:6.2f} ms ({len(pers_foundation)} chars)")
    print(f"Personality guide:   {t_guide*1000:6.2f} ms ({len(pers_guide or '')} chars)")
    print(f"Vault retrieval:     {t_vault*1000:6.2f} ms ({len(vault_context)} chars)")
    print(f"Structured memory:   {t_mem*1000:6.2f} ms ({len(struct_mem)} chars)")
    print(f"Tasks query:         {t_tasks*1000:6.2f} ms")
    print(f"Projects query:      {t_proj*1000:6.2f} ms")
    print(f"Reminders query:     {t_rems*1000:6.2f} ms")
    print(f"Tools description:   {t_tools*1000:6.2f} ms ({len(tools)} chars)")
    print(f"TOTAL BUILD TIME:    {t_full_build*1000:6.2f} ms")
    print(f"TOTAL PROMPT TOKENS: ~{len(full_msgs[0]['content'])//4} tokens ({len(full_msgs[0]['content'])} chars)")

if __name__ == "__main__":
    profile_context()
