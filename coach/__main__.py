import sys

import uvicorn

from .api import create_app
from .config import LOOPBACK, Settings


def main() -> None:
    try:
        settings = Settings.load()
        app = create_app(settings)
    except (TypeError, ValueError, OSError) as error:
        sys.exit(f"Coach configuration error: {error}")
    uvicorn.run(app, host=LOOPBACK, port=settings.port, proxy_headers=False)


if __name__ == "__main__":
    main()
