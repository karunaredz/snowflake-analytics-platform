# Zero-copy clone and Time Travel

*Written by `sfp` on 2026-12-22 10:53 UTC.*

A full copy of the mart schema was made for testing without copying any data: a clone shares storage with its source until either one changes. Mistakes in the clone were then undone with Time Travel and UNDROP.

| step | seconds | result |
| --- | --- | --- |
| clone the mart schema (zero-copy) | 3.67 |  |
| rows in the clone | 0.09 | 32593 |
| mistake: delete module AAA in the clone | 0.4 |  |
| rows after the mistake | 0.09 | 31845 |
| Time Travel: copy the table as it was before the delete | 0.61 |  |
| swap the restored copy into place | 0.1 |  |
| drop the damaged copy | 0.13 |  |
| rows after the restore | 0.06 | 32593 |
| mistake: drop a table | 0.12 |  |
| UNDROP the table | 0.06 |  |
| rows in the undropped table | 0.06 | 22 |
| remove the clone | 0.1 |  |
