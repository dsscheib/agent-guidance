class BillingError(Exception):
    """Domain error for invalid invoice, wallet, or refund operations."""


class LedgerImbalanceError(BillingError):
    """Raised when a journal transaction group does not balance."""
