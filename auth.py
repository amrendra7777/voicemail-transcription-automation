"""
auth.py - Microsoft Graph OAuth2 Authentication

Handles token acquisition and refresh using MSAL (Microsoft Authentication Library).
Uses the client credentials flow with application-level permissions.
Required Azure AD App Registration permissions (Application, NOT Delegated):
    - Mail.ReadWrite
    - Mail.Send
    - User.Read
"""

import os
import logging
from typing import Optional

import msal

logger = logging.getLogger(__name__)


class GraphAuthManager:
    """Manages OAuth2 token acquisition for Microsoft Graph API using client credentials."""

    AUTHORITY_BASE = "https://login.microsoftonline.com"
    # Application-level scope for client credentials flow.
    # Individual permissions (Mail.ReadWrite, Mail.Send) are configured in Azure AD,
    # not passed at runtime. The .default scope requests all granted app permissions.
    SCOPE = ["https://graph.microsoft.com/.default"]

    def __init__(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> None:
        """
        Initializes the MSAL ConfidentialClientApplication.

        Args:
            client_id: Azure AD application (client) ID. Falls back to env var.
            client_secret: Azure AD client secret. Falls back to env var.
            tenant_id: Azure AD tenant ID. Falls back to env var.

        Raises:
            ValueError: If any required credential is missing.
        """
        self._client_id = client_id or os.getenv("AZURE_CLIENT_ID")
        self._client_secret = client_secret or os.getenv("AZURE_CLIENT_SECRET")
        self._tenant_id = tenant_id or os.getenv("AZURE_TENANT_ID")

        if not all([self._client_id, self._client_secret, self._tenant_id]):
            raise ValueError(
                "AZURE_CLIENT_ID, AZURE_CLIENT_SECRET, and AZURE_TENANT_ID must all be set."
            )

        authority = f"{self.AUTHORITY_BASE}/{self._tenant_id}"
        self._app = msal.ConfidentialClientApplication(
            client_id=self._client_id,
            client_credential=self._client_secret,
            authority=authority,
        )
        self._cached_token: Optional[str] = None
        logger.info("GraphAuthManager initialized for tenant %s", self._tenant_id)

    def get_access_token(self, force_refresh: bool = False) -> str:
        """
        Acquires an access token, using the MSAL cache when possible.

        Args:
            force_refresh: If True, bypasses the cache and acquires a new token.

        Returns:
            A valid access token string.

        Raises:
            RuntimeError: If token acquisition fails.
        """
        if not force_refresh and self._cached_token:
            # Attempt to get token from MSAL's internal cache first.
            result = self._app.acquire_token_silent(self.SCOPE, account=None)
            if result and "access_token" in result:
                logger.info("Access token acquired from cache.")
                return result["access_token"]

        # Cache miss or forced refresh: acquire a new token.
        logger.info("Acquiring new access token from Azure AD.")
        result = self._app.acquire_token_for_client(scopes=self.SCOPE)

        if "access_token" in result:
            self._cached_token = result["access_token"]
            return result["access_token"]

        error = result.get("error_description", result.get("error", "Unknown error"))
        raise RuntimeError(f"Failed to acquire access token: {error}")
