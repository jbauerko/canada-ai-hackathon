"""Case state store and A -> B -> C stage machine.

TODO(implementation):
- [ ] In-memory case store (swap for SQLite later if needed)
- [ ] Extraction merge with provenance; newest non-null value wins
- [ ] Stage status tracking (missing / partial / complete)
- [ ] Score history across stages (for the narrowing-CI timeline)
"""
