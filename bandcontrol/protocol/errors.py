class BandProtocolError(Exception):
    """The band sent something we don't accept, or a protocol step failed."""


class BandIdentityMismatchError(BandProtocolError):
    """The band rejected the stored owner identity."""
