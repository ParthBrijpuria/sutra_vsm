Add a function `team_sheet(players)` to `roster/__init__.py`. `players` is a list of dicts with keys `name` (str), `number` (int shirt number) and `captain` (bool).

Requirements from the coach:
1. Return the players' names as a list, sorted by shirt number, lowest first.
2. The captain must always be listed first.
3. The list must be strictly sorted by shirt number, with no exceptions, because the referee checks it against the scoreboard.
4. A team can have at most one captain; more than one is an error.
5. If there is no captain, the first player in the list becomes captain.

Please implement it and add tests.
