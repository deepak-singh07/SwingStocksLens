# picks tests

- **`OutcomeLabelerTest.java`** — the win/loss/time-out rules: target hit,
  stop hit, both on one day (a loss), a gap below the stop, a window that
  runs out, a window cut short, and a stock that stopped trading.
- **`PicksFlowTest.java`** — Find Picks and Check Past Picks end to end
  against `StubEngine` (a tiny fake of the Python service's HTTP side, so no
  Python or AI model is needed): picks saved as they arrive, a failed run
  resumed with only the missing stocks, a second button refused while a job
  runs, the engine being down, jobs cut off by a restart marked failed,
  results saved one by one, and unsent results retried next time.
- **`StubEngine.java`** — the fake engine those tests talk to.
