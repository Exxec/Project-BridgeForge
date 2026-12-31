- Several scans building BridgeForge's Java helper at the same time no longer give up when Windows holds a class file for a moment:
  the read is tried again, as every other write is. One full suite in several failed on it (95.9).
