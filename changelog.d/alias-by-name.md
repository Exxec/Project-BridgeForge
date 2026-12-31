- Save checks know which class an old name stands for when a mod registers it with `Class.forName("...")`, as the plugin that
  `gene rename-class` generates does. Before, only that the name was registered was known, so a missing class went unseen (94.G5).
- A gene file whose member path holds half a character is refused with a reason; before, checking it ended in a traceback.
