"""Config flow for Magic Automation Manager."""

import logging

from homeassistant.config_entries import ConfigFlow
from homeassistant.data_entry_flow import AbortFlow

from .const import DOMAIN
from .log import log, new_id

_LOGGER = logging.getLogger(__name__)
_COMPONENT = "mam.config_flow"


class MagicAutomationManagerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle configuration of Magic Automation Manager."""

    VERSION = 1

    _transaction_id: str | None = None

    async def async_step_user(self, user_input=None):
        """Handle confirmation with one transaction ID for the flow attempt."""
        if self._transaction_id is None:
            self._transaction_id = new_id()
            log(
                _LOGGER,
                logging.DEBUG,
                self._transaction_id,
                _COMPONENT,
                "Configuration flow started",
            )

        transaction_id = self._transaction_id
        operation = "Configuration singleton check"
        try:
            # Reserve the singleton before exposing a form to another session.
            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()
            if user_input is None:
                operation = "Configuration form preparation"
                return self.async_show_form(step_id="user")

            operation = "Configuration entry creation"
            result = self.async_create_entry(
                title="Magic Automation Manager", data={}
            )
        except AbortFlow:
            log(
                _LOGGER,
                logging.INFO,
                transaction_id,
                _COMPONENT,
                "Configuration flow aborted (AbortFlow)",
            )
            raise
        except Exception as error:
            name = type(error).__name__
            if not (name.isascii() and name.isidentifier() and len(name) <= 80):
                name = "Exception"
            log(
                _LOGGER,
                logging.ERROR,
                transaction_id,
                _COMPONENT,
                f"{operation} failed ({name})",
            )
            raise

        log(
            _LOGGER,
            logging.INFO,
            transaction_id,
            _COMPONENT,
            "Configuration flow completed",
        )
        return result
