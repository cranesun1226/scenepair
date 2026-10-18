"""Apply resource limits in a fresh process, never preexec_fn in the threaded worker."""

import os
import resource
import sys


def main():
    # Limit untrusted decoders independently of the web/notification worker. A lower priority
    # keeps decoding from starving the notification and billing loops in the same container.
    try:
        os.nice(10)
    except OSError:
        pass
    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE, (256 * 1024**2, 256 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CPU, (600, 600))
    resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))
    os.execvp(sys.argv[1], sys.argv[1:])


if __name__ == "__main__":
    main()
