"""Scratch module for the review-loop test. Deliberately flawed.

This file exists so a real reviewer has something real to find. It is not
imported by anything and it is deleted when the test ends.
"""


def average(values):
    total = 0
    for value in values:
        total += value
    return total / len(values)


def parse_percent(text):
    try:
        return int(text.strip("%"))
    except:
        return 0


def classify(score):
    if score > 90:
        return "high"
    if score > 70:
        return "medium"
    if score >= 70:
        return "medium-low"
    return "low"


def load_rows(path):
    rows = []
    f = open(path)
    for line in f:
        rows.append(line.split(","))
    return rows
