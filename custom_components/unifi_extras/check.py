"""Check that the console still answers the way the integration expects."""

from __future__ import annotations

from dataclasses import dataclass, field

from .api import UnifiClient, UnifiEndpointError, UnifiUnsupportedError
from .endpoints import ENDPOINTS, TESTED_VERSIONS, endpoint
from .shape import compare, shape


@dataclass(slots=True)
class ApiCheck:
    version: str
    broken: dict[str, list[str]] = field(default_factory=dict)
    # Nothing to judge by right now, such as an empty log. Not the same as fine.
    inconclusive: list[str] = field(default_factory=list)

    @property
    def tested(self) -> bool:
        return self.version in TESTED_VERSIONS

    @property
    def status(self) -> str:
        return "broken" if self.broken else "inconclusive" if self.inconclusive else "ok"


async def check_api(client: UnifiClient) -> ApiCheck:
    """Being unable to reach the console is an error, not a verdict."""
    await client.fetch("sysinfo")
    result = ApiCheck(client.version)
    for name in ENDPOINTS:
        try:
            window = ENDPOINTS[name][0].check_window_s
            now = shape(await client.fetch(name, window_s=window))
            drift = compare({}, now, endpoint(name, client.version).needs)
        except UnifiUnsupportedError as err:
            result.broken[name] = [str(err)]
        except UnifiEndpointError as err:
            if err.status == 429 or err.status >= 500:
                raise
            result.broken[name] = [f"HTTP {err.status}"]
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as err:
            result.broken[name] = [f"{type(err).__name__} while converting an older format"]
        else:
            if drift.broken:
                result.broken[name] = drift.broken
            elif drift.unknown:
                result.inconclusive.append(name)
    return result
