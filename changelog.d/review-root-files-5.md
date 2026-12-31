- An independent review of seventeen more root files found 13 faults, all fixed (106.3). A rig's running game is now found by the folder it runs in,
  so a launcher that uses another rig's JDK no longer hides it, and `_rig` no longer claims the game of `_rig-0985a`. A run deletes the logs an
  earlier run of its name left before the game starts: a boot could pass on them. The game is stopped and the rig given back whatever goes wrong
  between start and stop. `suite-graph --run` keeps its time limit and calls a crash after `OK` a failure. `vendor-copy` quotes a row that
  starts with `#`, which the game would drop. The launcher self-test names a launcher whose java is gone.
