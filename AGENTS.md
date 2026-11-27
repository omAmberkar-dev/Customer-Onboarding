# Architecture

All data storage, caching, file storage must be done on SAP.

For data storage and caching tables must be created on SAP. For file storage, both temporary and permanent SAP's DMS must be used(track via SAP Tables).

Do not cache/store data in any other forms of storage, be it files, sqlite style databases, or any remote database technologies.



# Agents
Only use subagents if explicitly instructed by the user. Do not auto spawn agents. And when asked to spawning subagents, confirm with the user on what model and reasoning level to use for the subagents, and if to spawn the same model and reasoning subagents, or to use varying models with different reasoning, and when using varying models, which model to use for the most complex task and which to use for the simplest of tasks.
When spawning agents, always make sure to provide enough context and allow a question and answer pipeline between the spawned agent, the spawning agent and the human. For queries that the spawning agent has enough clarity on, resolve the queries between the agents themselves, but for anything that requires the human user to resolve, forward and hold the processing.
