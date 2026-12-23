class DomainError(Exception):
    """Transport-independent business error."""

    def __init__(self, code: str, message: str, field: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = (
            [{"field": field, "issue": "business_rule", "message": message}]
            if field
            else []
        )
