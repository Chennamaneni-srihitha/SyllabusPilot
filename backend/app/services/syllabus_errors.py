class SyllabusError(Exception):
    """Structured domain exception for syllabus upload, parsing, and import."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
