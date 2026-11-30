"""How a resolved model config becomes an agent.

The binding reads the config and the user's API key and is the only place an
agent is created. The prefix and the retry policy are middleware on that agent.
"""
