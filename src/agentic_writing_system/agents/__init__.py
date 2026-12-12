"""How a resolved model config becomes an agent.

The binding reads the config and the user's API key and is the only place an
agent is created. The prefix, the retry policy, and the call log are
middleware on that agent. The story tools read and write one story.
"""
