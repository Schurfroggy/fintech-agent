"""Historical suites require explicit selection; never auto-run online experiments."""
collect_ignore = [
    "N00", "R00", "R01", "ONLINE-CAL", "N01", "E00", "E01", "E07", "E08", "_shared",
]
