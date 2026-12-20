"""The error of the services for invalid input of the owner."""


class InvalidInputError(Exception):
    """Tell that the owner gave a value that is not valid, and what is wrong.

    A service raises this error only for a value that its caller gave. The
    domain types raise ``ValueError`` for each bad value, also for a bad value
    that is stored, which is a bug. Thus a service converts the ``ValueError``
    only where it checks the input. ``str(error)`` tells the problem.
    """
