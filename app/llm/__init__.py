"""Shared errors for inference clients."""


class InferenceError(Exception):
    """An inference operation could not complete."""


class InferenceTimeout(InferenceError):
    pass


class ModelUnavailable(InferenceError):
    pass


class InsufficientMemory(InferenceError):
    """The local runtime could not allocate memory for inference."""


class MalformedResponse(InferenceError):
    pass
