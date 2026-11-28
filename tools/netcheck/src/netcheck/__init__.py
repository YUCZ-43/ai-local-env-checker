"""Read-only network environment checks.

netcheck never changes proxy, DNS, or system settings, and it does not upload
local reports. Public IP and DNS-identity lookups are the only network writes,
and they send only the address being identified.
"""

__version__ = "0.1.0"
