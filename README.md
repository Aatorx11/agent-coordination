# Agent coordination with SQLite

An operator sends a request to move a parcel. The reply times out. Did the move fail, or did the confirmation get lost? Sending a second request could repeat the action.

This is the offline dispatch logic from a three-role game coordination prototype, adapted to a fictional parcel example. The player proposes work, the operator handles dispatch and the programmer investigates failures. This sample focuses on the operator's decision to send or wait.

## Run the example

Use Python 3.10 or newer with the standard library. Run these commands in this directory.

```sh
python coordinator.py
python -m unittest -v
```

The first call times out. A new task with a different ID is blocked. A later snapshot places the parcel in bin B, satisfying the original goal. Only one dispatch occurs. No network, game installation or AI service is involved.

## Decisions worth inspecting

1. [Check the observation](coordinator.py). The task specifies the snapshot version it was planned against. The predicate evaluator distinguishes a missing value from a false condition. A goal that already holds needs no action.
2. **Commit intent first.** SQLite records the task and its expected outcome before the callback runs. The callback may acknowledge receipt, time out or fail. None of those outcomes alone proves completion.
3. **Check the original goal.** A fresh observation must satisfy the stored conditions. A changed task ID cannot bypass an unresolved request. A matching observation proves the goal now holds, though another actor may have caused the change.

[The tests](test_coordinator.py) cover the retry barrier, stale observations, malformed conditions, role checks and the transaction boundary.

## Scope

This AI-assisted standalone adaptation keeps the original predicate evaluator and condenses the task store and dispatch path. The sample permits one unresolved task at a time, including acknowledged requests. That conservative choice can halt the queue if the evidence never arrives.

The demo uses one thread and an in-memory database. The role check is cooperative. There is no identity service, durable restart guarantee, game bridge or third-party game code.
