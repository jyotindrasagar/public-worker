"""Houdini runs this once its window is up."""
try:
    import claude_studio_houdini
    claude_studio_houdini.start()
except Exception as e:  # never in the way of Houdini starting
    print("Claude Studio did not start:", e)
