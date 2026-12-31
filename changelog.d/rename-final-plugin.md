- `gene rename-class` accepts a mod whose plugin class is final, as every plain Kotlin class is: the class is opened in the copy, and
  the report says so. Such mods were refused before (94.G5).
