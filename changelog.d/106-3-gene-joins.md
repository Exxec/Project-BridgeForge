- ROADMAP-3 106.3, review of the genes' joining, editing and clash checks: `gene insert` and `gene compose` now see ids in every folder the
  game reads, `data/shipsystems/wpn` and `proj` included; `gene collisions` looks up projectile ids, knows variants by their `variantId`
  and skins one folder down, always includes vanilla (also with `--host`), and needs a rebuilt atlas (`bridgeforge atlas build`) for hull,
  variant and projectile ids; a gene edit may not comment a table row out or in; `gene compose` refuses a file it cannot read by name
  instead of ending in a traceback; an interrupted `gene bank alleles` scans a copy again when any file in it changed.
