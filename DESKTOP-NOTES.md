# Confirmed Desktop RS behavior

Environment for these observations was Windows PowerShell 5.1 and Desktop RS September 2026 build 2.158.1602.0, with a legacy OnPrem 2026.09 report.

| Symptom | Method and evidence | Result |
|---|---|---|
| A process bound to an exact PBIX failed the command-line check directly after launch. | Inspected the CIM executable path and command line. The command ended with a quoted path followed by whitespace. | Trimming trailing whitespace before the exact path check recovered the correct session. The model step additionally checked the title, child engine executable and loopback port. |
| The process existed while the report was still loading. | An immediate TOM attempt saw an untitled or unavailable window. A subsequent attempt on the same bound process found the expected title and completed. | The model command now waits for the target title before connecting. |
| File and Search appeared multiple times in the accessibility tree. | On the repeat run, a File tab index referred to a hidden tree and had no clickable geometry. The File tab in the visible screenshot was actionable. | Use the observed visible ribbon if indexed geometry is unavailable. |
| The Save As dialog showed the filename selected while accessibility focus reported Search Box. | Indexed filename assignment failed. Alt+N showed File name selected. Literal typing changed the observed edit box to the planned path. | Verify the visible selection and then type. The wrapper asserts the exact destination and checks for an existing file. Wait for stable size and timestamp plus exclusive readability before reopening. |
| A native re-save produced a new numeric z value for the duplicate card. | A field-by-field comparison found only the matching position z values in the card container and its nested layout changed from 29001 to 30000. Relative stack and the full verified layout remained equivalent. | Compare the ordering induced by z, and check other geometry and tab order separately. |
