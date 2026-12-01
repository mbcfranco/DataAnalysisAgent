from pathlib import Path

from langchain_experimental.agents import create_pandas_dataframe_agent
import pandas as pd
from fal_config import make_chat_openai

ROOT = Path(__file__).resolve().parent
llm = make_chat_openai()

df = pd.read_csv(ROOT / "data" / "qualidade_ar_toulouse.csv")

agent = create_pandas_dataframe_agent(
    llm,
    df,
    verbose=True,
    agent_type="tool-calling",
)

if __name__ == "__main__":
    agent.invoke("Quantas linhas há no conjunto de dados?")


