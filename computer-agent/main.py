import sys
from datetime import datetime
from dotenv import load_dotenv
from steadesk.orchestrator.core import Agent
from steadesk.llms.factory import build_runtime_llm
from steadesk.logs.setup import configure_logging

load_dotenv()
configure_logging("WARNING")   # keep the terminal quiet; STEADESK_LOG_LEVEL=DEBUG for detail

if __name__ == "__main__":
    prompt = input("Enter prompt to execute: ")
    start_time = datetime.now()
    if not prompt.strip():
        print("Prompt can't be empty")
        sys.exit(1)

    runtime = build_runtime_llm(default_provider="anthropic")
    agent = Agent(llm=runtime.llm, auto_minimize=True)
    agent.print_response(prompt, start_time=start_time)
