# API traps in the creative apps, found live

Read the lines of an app before writing a script for it.

- DaVinci: even reading the render settings jumps to the Deliver page; remember the page before the first render call.
- DaVinci: many page and timeline changes in one script can freeze it. Few steps per script, then look.
- After Effects: rendering inside an undo group opens a warning box that blocks the app. `saveFrameToPng` in a 32 bit project is almost black.
- After Effects: `Position_0/1/2` read 0 while X, Y, Z are not separated; they are not in use then.
- DaVinci third-party effects: not on the Color page by script, but 651 OFX in Fusion (`AddTool("ofx.com.revisionfx.RSMB_Regular")`; names from `Fusion().GetRegSummary`).
- Premiere effects, third-party too: `qe.project.getVideoEffectByName`; some names start with a space (" BCC+...").
- Unreal: collision in an FBX with LODs is only found when named after the LOD group (`UCX_SM_x_LODs_00`). Triangle counts show the Nanite fallback, not LOD0.
- Unreal after a hard stop asks "Restore Packages" and answers nothing until that is closed.
- DaVinci 21, JavaScript: `GetMarkers` returns frames 1 too low; Add/Delete/Update use the true frame. Python is right.
- DaVinci: `AppendToTimeline` endFrame is not included. `SetCDL` needs all 5 keys. Rendering loads the job's settings
  into the Deliver page, so put the user's back after the render, not before.
- After Effects: `app.effects` rebuilds the whole list on every read; store it once (thousands of plugins here).
- Illustrator: `exportFile` to SVG makes the open document that SVG; use `exportForScreens`.
- Blender: after a script opens a file, look the window up again before `undo_push`.
- Media Encoder skips an empty start of a timeline, which shifted preview markers; the plugin now names the range and restores in/out.
