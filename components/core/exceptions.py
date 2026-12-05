class OrganizationRequiredError(Exception):
    """Creating data needs an organization, which superadmins do not have."""

    def __init__(self) -> None:
        super().__init__(
            "A superadmin has no organization and cannot own data; "
            "use an organization account"
        )


class PricingConfigError(Exception):
    """The configured pricing file is missing or invalid."""

    def __init__(self, path: str, reason: str) -> None:
        super().__init__(f"Pricing file {path!r} is unusable: {reason}")
        self.path = path
        self.reason = reason


class CredentialDecryptionError(Exception):
    """Stored credentials could not be decrypted: tampered, truncated or
    encrypted under a key that is no longer configured. The message never
    carries the ciphertext, a key or the underlying error."""

    def __init__(self) -> None:
        super().__init__(
            "Stored credentials could not be decrypted with the configured "
            "keys"
        )
