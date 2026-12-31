- Two checks report less that is not a fault (106.3). `saved-object-holds-market-ref` leaves out a script added to the one fleet it keeps
  (`fleet.addScript(new X(fleet))`), as the game's own code does. `declared-library-unreferenced` counts a filled file that MagicLib loads from every
  mod by itself (bounties, trails, paint jobs, achievements) as a use of MagicLib.
