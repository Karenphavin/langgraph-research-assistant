from dotenv import load_dotenv
load_dotenv()

from pydantic import BaseModel
from langchain_groq import ChatGroq
from langchain_tavily import TavilySearch
from langchain_community.document_loaders import WikipediaLoader

llm = ChatGroq(model="openai/gpt-oss-120b", temperature=0)

# 1. Plain LLM call
print("1.", llm.invoke("Say hello in five words.").content)

# 2. Structured output (the original needs this for analysts and search queries)
class Person(BaseModel):
    name: str
    role: str
print("2.", llm.with_structured_output(Person).invoke("Invent a robotics researcher."))

# 3. Tavily web search
data = TavilySearch(max_results=2).invoke({"query": "What is LangGraph?"})
print("3.", [r["url"] for r in data["results"]])

# 4. Wikipedia
docs = WikipediaLoader(query="LangGraph", load_max_docs=1).load()
print("4.", docs[0].metadata["source"])