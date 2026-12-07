import asyncio

from backend.callcontrol.app import main
from backend.utils.logging import configure_logging

if __name__ == "__main__":
    configure_logging()
    asyncio.run(main())
