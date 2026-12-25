class ImagegenError(Exception):
    """A problem the person can act on; shown as one message, without a traceback."""


class Cancelled(Exception):
    """The person stopped the run."""
