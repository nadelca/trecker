"""Local reminder text for the console tracker (step 8).

There is no real push notification in the console: habit_tracker.py owns the
scheduling and the loop that shows this text.
"""


def reminder_text(title):
    return f"{title} — отметить?"
