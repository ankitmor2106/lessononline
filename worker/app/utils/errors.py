"""Public-safe exception types for expected pipeline failures."""


class AnnotatorError(Exception):
    """Base class for expected, user-facing failures."""


class InputError(AnnotatorError):
    """The supplied file or option is invalid."""


class ModelError(AnnotatorError):
    """A required model or external service failed."""


class PlanError(AnnotatorError):
    """An annotation plan could not be validated."""


class RenderError(AnnotatorError):
    """The video could not be rendered or verified."""


class JobCancelledError(AnnotatorError):
    """The caller cancelled a queued or running job."""
