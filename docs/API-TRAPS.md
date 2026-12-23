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
- Blender: `matrix_world` and `matrix_local` are old until `view_layer.update()`; reading them right after setting a place gives the last one.
- Blender 5: animation curves are in `bpy_extras.anim_utils.action_get_channelbag_for_slot(action, slot).fcurves`; geometry node inputs are
  `modifier.properties.inputs.<Socket_N>.value` (then `update_tag()`); the compositor is `scene.compositing_node_group`; set `image_settings.media_type` before `file_format`.
- Blender: the quick engine (EEVEE) cannot see the Bevel and Ambient Occlusion (inside) nodes: anything with edge masks needs Cycles or baking.
- Blender: 16-bit pictures load as linear light, 8-bit ones as shown; turn the first into sRGB before measuring.
- Blender: "Geometry to Instance" makes one instance per wire: join parts first. Selections on a big single face count for the whole face: mask the points afterwards.
- Blender: `libraries.load`: the list given to `data_to` is filled with the things themselves; pass a copy if the names are needed later. The open file cannot be loaded from.
- Blender: "Instance on Points" takes one wire: join the variants first, then `Pick Instance`. A linked object keeps its place in its own file: set the wrapper's `instance_offset`.
- Blender: linked copies (Alt+D) that carry modifiers are calculated once each; a collection shown many times is not.
- Blender: `scene.ray_cast` gets slow with thousands of copies; a small Workbench picture with transparent film is a faster mask. Primitives store their faces in random order: compare meshes without it.
- Blender: a photographed sky at 16K takes 2 GB on the graphics card. In a world, direction to picture is x = -cos, y = sin of the picture's angle.
- Blender: Grease Pencil line `radius` comes out about as wide as the whole line. Shader to RGB works only in EEVEE.
- Blender 5.3: a sky with `sun_disc` on now lights the scene too; switch it off when a Sun lamp is there. 5.3.0 can turn materials black when
  `use_persistent_data` is on (fixed in 5.3.1).
- Media Encoder skips an empty start of a timeline, which shifted preview markers; the plugin now names the range and restores in/out.
