"""One exception type. Every refusal in the service is a ToolError."""

CODES = ("forbidden", "not_found", "invalid_request", "needs_clarification")


class ToolError(Exception):
    def __init__(self, code, message):
        assert code in CODES, code
        super().__init__(message)
        self.code = code
        self.message = message
