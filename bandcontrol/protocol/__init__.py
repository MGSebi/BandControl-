"""Neural Band wire protocol, ported from Kinesis (MIT, github.com/callbacked/kinesis).

Everything in this package is platform independent and has no Bluetooth code:
it turns bytes from the band's L2CAP channel into events, and builds the bytes
to send back.
"""

from .errors import BandProtocolError, BandIdentityMismatchError

__all__ = ["BandProtocolError", "BandIdentityMismatchError"]
