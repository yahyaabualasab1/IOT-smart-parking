class ParkingError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 409, *, preserve_changes=False):
        self.code = code
        self.message = message
        self.status_code = status_code
        # Only used after a deliberate, safe transition into EXCEPTION.
        self.preserve_changes = preserve_changes
        super().__init__(message)
