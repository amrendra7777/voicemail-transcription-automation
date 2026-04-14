"""
auth.py - Microsoft Graph OAuth2 Authentication

Handles token acquisition and refresh using MSAL (Microsoft Authentication Library).

Two modes of operation:
    - Production (TEST_MODE=false): Client credentials flow with application-level
      permissions. Requires AZURE_CLIENT_SECRET and AZURE_TENANT_ID.
    - Test (TEST_MODE=true): Interactive device code flow for personal Microsoft
      accounts (@outlook.com, @hotmail.com, @live.com). Uses delegated permissions
      with authority "https://login.microsoftonline.com/common". No admin consent
      or Exchange Online license required.
"""

import os
import logging
from typing import Optional

import msal

logger = logging.getLogger(__name__)


class GraphAuthManager:
    """Manages OAuth2 token acquisition for Microsoft Graph API."""

    AUTHORITY_BASE = "https://login.microsoftonline.com"

    # Application-level scope for client credentials flow (production).
    SCOPE_CLIENT_CREDENTIALS = ["https://graph.microsoft.com/.default"]

    # Delegated scopes for device code flow (test mode).
    # MSAL automatically adds offline_access, openid, and profile.
    # Do NOT include them here or initiate_device_flow will raise an error.
    SCOPE_DEVICE_CODE = ["Mail.ReadWrite", "Mail.Send"]

    def __init__(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> None:
        """
        Initializes the appropriate MSAL application based on TEST_MODE.

        In test mode, uses PublicClientApplication with /common authority
        for personal Microsoft accounts. In production mode, uses
        ConfidentialClientApplication with tenant-specific authority.

        Args:
            client_id: Azure AD application (client) ID. Falls back to env var.
            client_secret: Azure AD client secret (production only). Falls back to env var.
            tenant_id: Azure AD tenant ID (production only). Falls back to env var.

        Raises:
            ValueError: If required credentials are missing for the active mode.
        """
        self._client_id = client_id or os.getenv("AZURE_CLIENT_ID")
        self._test_mode = os.getenv("TEST_MODE", "false").lower() == "true"
        self._cached_account = None

        if not self._client_id:
            raise ValueError("AZURE_CLIENT_ID must be set.")

        if self._test_mode:
            # Device code flow: PublicClientApplication with /consumers authority.
            # /consumers is required when signInAudience is PersonalMicrosoftAccount
            # (@outlook.com, @hotmail.com, @live.com).
            authority = f"{self.AUTHORITY_BASE}/consumers"
            self._app = msal.PublicClientApplication(
                client_id=self._client_id,
                authority=authority,
            )
            self._scope = self.SCOPE_DEVICE_CODE
            logger.info("GraphAuthManager initialized in TEST MODE (device code flow).")
        else:
            # Client credentials flow: ConfidentialClientApplication.
            self._client_secret = client_secret or os.getenv("AZURE_CLIENT_SECRET")
            self._tenant_id = tenant_id or os.getenv("AZURE_TENANT_ID")

            if not all([self._client_secret, self._tenant_id]):
                raise ValueError(
                    "AZURE_CLIENT_SECRET and AZURE_TENANT_ID must be set in production mode."
                )

            authority = f"{self.AUTHORITY_BASE}/{self._tenant_id}"
            self._app = msal.ConfidentialClientApplication(
                client_id=self._client_id,
                client_credential=self._client_secret,
                authority=authority,
            )
            self._scope = self.SCOPE_CLIENT_CREDENTIALS
            logger.info("GraphAuthManager initialized for tenant %s", self._tenant_id)

    def _acquire_token_device_code(self) -> dict:
        """
        Initiates the device code flow and blocks until the user authenticates.

        Returns:
            MSAL token result dict.

        Raises:
            RuntimeError: If the device code flow fails.
        """
        flow = self._app.initiate_device_flow(scopes=self._scope)
        if "user_code" not in flow:
            raise RuntimeError(
                f"Device code flow initiation failed: {flow.get('error_description', 'Unknown error')}"
            )

        # Print the device code instructions clearly to the terminal.
        logger.info("-" * 60)
        logger.info("DEVICE CODE AUTHENTICATION REQUIRED")
        logger.info("-" * 60)
        logger.info(flow["message"])
        logger.info("-" * 60)

        result = self._app.acquire_token_by_device_flow(flow)
        return result

    def get_access_token(self, force_refresh: bool = False) -> str:
        """
        Acquires an access token, using the MSAL cache when possible.

        In test mode, uses device code flow on first call and
        acquire_token_silent on subsequent calls. In production mode,
        uses client credentials flow.

        Args:
            force_refresh: If True, bypasses the cache and acquires a new token.

        Returns:
            A valid access token string.

        Raises:
            RuntimeError: If token acquisition fails.
        """
        # Attempt silent acquisition first (works for both modes after initial auth).
        if not force_refresh:
            accounts = self._app.get_accounts() if self._test_mode else [None]
            account = accounts[0] if accounts else None

            if account or not self._test_mode:
                result = self._app.acquire_token_silent(self._scope, account=account)
                if result and "access_token" in result:
                    logger.info("Access token acquired from cache.")
                    return result["access_token"]

        # Cache miss or forced refresh: acquire a new token.
        if self._test_mode:
            logger.info("Acquiring token via device code flow.")
            result = self._acquire_token_device_code()
        else:
            logger.info("Acquiring new access token from Azure AD.")
            result = self._app.acquire_token_for_client(scopes=self._scope)

        if "access_token" in result:
            return result["access_token"]

        error = result.get("error_description", result.get("error", "Unknown error"))
        raise RuntimeError(f"Failed to acquire access token: {error}")
