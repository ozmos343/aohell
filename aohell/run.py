"""service entry with a memory ceiling.

the box has 1gb and neighbors. systemd MemoryMax caps the prod unit;
the preview unit is rendered from the deploy manifest, whose unit spec
has no memory fields, so the ceiling also lives here as RLIMIT_AS.
"""

import resource

from .service import main

if __name__ == "__main__":
    # 768mb address space: generous for stdlib python + threads,
    # small enough to never take the box down with it
    resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024,) * 2)
    main()
